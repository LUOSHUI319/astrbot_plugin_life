"""AI 修一下：检测红了之后，让它读现场、认根因、打补丁。

这个模块会**真的改磁盘上的文件**，所以护栏比功能重要：
  1. AI 只能改"我们递给它的那几份文件"——白名单就是 `bundle['files']` 里的路径，
     别的一律拒。它没法编一个新路径出来。
  2. 只收"精确查找替换"：`find` 必须在这份文件里**唯一出现**，否则这个补丁作废。
     不接"整份重写"，那种一改就是几十行，出事说不清。
  3. 改之前先备份到 plugin_data 下面，路径原样返回给用户。
  4. 一次最多 6 个补丁、每个最多 60 行，整体不超 120 行。
  5. `fixable=false` 是常态：没把握就不动，比改坏强。

判定"能不能修"和"怎么修"全交给模型，但**能不能落地由这里说了算**。
"""
from pathlib import Path
import json
import re
import time
import uuid

from .domain import LifeError
from .prober import plugin_load_error

MAX_FILES = 3
MAX_FILE_CHARS = 8000
MAX_TOTAL_CHARS = 24000
MAX_PATCHES = 6
MAX_PATCH_LINES = 60
MAX_TOTAL_LINES = 120

FIX_SYSTEM = (
    '你是一个专门修"能力接入失败"的工程师。下面给你一次失败的全部现场，'
    '还有几份**允许你改**的文件。\n'
    '【硬规则】\n'
    '- 只能改【可改文件】里列出的那几个路径，路径要原样照抄，不许自己编\n'
    '- 用"精确查找替换"打补丁：find 必须在那份文件里**唯一出现**，别贴一大段上下文\n'
    '- 不写新文件、不删文件、不动备份\n'
    '- base_url 只在明显缺 /v1 或者多了斜杠时才填，别乱换别人的端点\n'
    '- flow 只在"手写流程明显缺步骤"时才重写\n'
    '- **没把握就 fixable=false 并写 why。宁可不修，也别改坏。**\n'
    '【常见根因，供参考】\n'
    '- async generator 里不能 `return 值`，要 `yield ...; return`\n'
    '- 入口脚本硬编码了别人机器上的路径\n'
    '- 缺依赖 / 少一个 import\n'
    '- 需要的必填参数没给默认值，空参调用直接崩\n'
    '【输出】只输出一个 JSON 对象，不要代码块不要解释：\n'
    '{"fixable":true,"diagnosis":"一句话说清根因",'
    '"patches":[{"file":"绝对路径","find":"原文片段","replace":"替换成"}],'
    '"base_url":"","flow":"","reload_plugin":true}\n'
    '不改配置就留空字符串；不涉及重载就给 false。'
)


def _clip(value, limit):
    text = '' if value is None else str(value)
    return text if len(text) <= limit else text[:limit] + '…'


def _json_block(text):
    start = (text or '').find('{')
    while start != -1:
        depth = 0
        for index, char in enumerate(text[start:], start):
            if char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:index + 1])
                    except ValueError:
                        break
        start = text.find('{', start + 1)
    return None


def _trace_files(text, base):
    """从 traceback 里把"自己人"的文件抠出来。"""
    out = []
    for raw in re.findall(r'File "([^"]+)", line (\d+)', text or ''):
        path = Path(raw[0])
        try:
            path = path.resolve()
            path.relative_to(base)
        except (OSError, ValueError):
            continue
        if path.is_file() and path.suffix.lower() == '.py':
            out.append(path)
    return out


def gather(binder, context, binding, probe):
    """把"能不能修"需要的材料攒齐。返回的 files 同时是写入白名单。"""
    mode = binding['mode']
    base = Path(binding['ref']) if binding.get('ref') else None
    if mode == 'toolkit' and binding.get('entry'):
        base = Path(binding['entry']).parent
    evidence, wanted = [], []

    if probe:
        evidence.append(f"【上次检测】{probe.get('status')} · 退出码 {probe.get('exit_code')}")
        if probe.get('command'):
            evidence.append('【执行的命令】' + _clip(probe['command'], 300))
        if probe.get('stderr'):
            evidence.append('【stderr】\n' + _clip(probe['stderr'], 1500))
        if probe.get('stdout'):
            evidence.append('【stdout】\n' + _clip(probe['stdout'], 700))
        if probe.get('verdict'):
            evidence.append('【上次的判断】' + _clip(probe['verdict'], 300))
        if probe.get('advice'):
            evidence.append('【上次的建议】' + _clip(probe['advice'], 300))

    if mode in ('toolkit', 'plugin'):
        if base is None or not base.is_dir():
            raise LifeError('NO_REF', '指向的目录不在了，没法修')
        if binding.get('entry'):
            wanted.append(Path(binding['entry']))
        if mode == 'plugin':
            fail = plugin_load_error(context, base)
            if fail:
                evidence.append('【插件加载错误】' + fail['error'])
                if fail.get('trace'):
                    evidence.append('【加载栈】\n' + _clip(fail['trace'], 1200))
                    wanted.extend(_trace_files(fail['trace'], base.resolve()))
            wanted.append(base / 'main.py')
        else:
            wanted.extend(_trace_files((probe or {}).get('stderr', ''), base.resolve()))
    elif mode == 'manual':
        evidence.append('【现在的手写流程】\n' + (binding.get('flow') or '（空）'))
    elif mode == 'api':
        cfg = binder.api_config(binding['action_id']) or {}
        evidence.append('【API 配置】来源=%s 地址=%s 模型=%s 有key=%s'
                        % (cfg.get('source'), cfg.get('base_url') or '-',
                           cfg.get('model') or '-', bool(cfg.get('api_key'))))
        if cfg.get('base_url') and not str(cfg['base_url']).rstrip('/').endswith('/v1'):
            evidence.append('【注意】地址没以 /v1 结尾，openai 兼容端点常常就差这一截')

    files, total = [], 0
    seen = set()
    for path in wanted:
        try:
            resolved = Path(path).resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen or not resolved.is_file():
            continue
        if base is not None:
            try:
                resolved.relative_to(base.resolve())
            except ValueError:
                continue
        seen.add(key)
        try:
            text = resolved.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if total + len(text) > MAX_TOTAL_CHARS:
            break
        total += len(text)
        files.append({'path': key, 'text': _clip(text, MAX_FILE_CHARS)})
        if len(files) >= MAX_FILES:
            break

    allowed = [item['path'] for item in files]
    return {'mode': mode, 'allowed': allowed, 'files': files,
            'evidence': '\n'.join(evidence) or '（没有现场记录）',
            'entry': binding.get('entry') or '', 'ref': binding.get('ref') or ''}


def _render(bundle):
    blocks = [f'【接入方式】{bundle["mode"]}',
              f'【指向】{bundle.get("entry") or bundle.get("ref") or "-"}',
              '', '【现场】', bundle['evidence'], '', '【可改文件】']
    if not bundle['files']:
        blocks.append('（这次没有可以改的文件——只能改配置，或者根本修不了）')
    for index, item in enumerate(bundle['files'], 1):
        blocks.append(f'--- #{index} {item["path"]} ---')
        blocks.append(item['text'])
        blocks.append('--- 结束 ---')
    return '\n'.join(blocks)


async def propose(prober, bundle):
    raw = await prober.ask(_render(bundle), FIX_SYSTEM)
    parsed = _json_block(raw)
    if not isinstance(parsed, dict):
        raise LifeError('BAD_FIX', '模型没给出能用的修复方案，再试一次', 502)
    return parsed


def validate(bundle, proposal):
    """把模型的方案过一遍闸。过不了的补丁直接丢，不留半截。"""
    allowed = set(bundle['allowed'])
    contents = {item['path']: item['text'] for item in bundle['files']}
    patches, dropped = [], []
    total_lines = 0

    for raw in (proposal.get('patches') or [])[:MAX_PATCHES * 2]:
        if not isinstance(raw, dict):
            continue
        path = str(raw.get('file') or '').strip()
        find = raw.get('find')
        replace = raw.get('replace')
        if isinstance(find, bool) or isinstance(replace, bool):
            dropped.append('补丁里有布尔值，跳过')
            continue
        find = '' if find is None else str(find)
        replace = '' if replace is None else str(replace)
        if path not in allowed:
            dropped.append(f'不许改这个文件：{_clip(path, 120)}')
            continue
        if not find.strip():
            dropped.append('find 是空的')
            continue
        if find == replace:
            dropped.append('find 和 replace 一样，没意义')
            continue
        text = contents.get(path, '')
        if text.count(find) != 1:
            dropped.append(f'「{_clip(find, 40)}」在这份文件里出现 {text.count(find)} 次，'
                           '不唯一，不敢替换')
            continue
        lines = replace.count('\n') + 1
        if lines > MAX_PATCH_LINES or total_lines + lines > MAX_TOTAL_LINES:
            dropped.append('这个补丁太大')
            continue
        total_lines += lines
        patches.append({'file': path, 'find': find, 'replace': replace,
                        'before': _preview(find), 'after': _preview(replace)})
        if len(patches) >= MAX_PATCHES:
            break

    base_url = str(proposal.get('base_url') or '').strip()[:800]
    flow = str(proposal.get('flow') or '').strip()[:8000]
    if base_url and not base_url.lower().startswith(('http://', 'https://')):
        dropped.append('base_url 不是 http(s) 地址，忽略')
        base_url = ''
    if flow and bundle['mode'] != 'manual':
        flow = ''
    return {'patches': patches, 'dropped': dropped,
            'base_url': base_url if bundle['mode'] == 'api' else '',
            'flow': flow, 'reload_plugin': bool(proposal.get('reload_plugin')),
            'fixable': bool(proposal.get('fixable', True)) and bool(
                patches or base_url or flow or proposal.get('reload_plugin')),
            'diagnosis': _clip(proposal.get('diagnosis'), 400),
            'why': _clip(proposal.get('why'), 400)}


def _preview(text):
    lines = str(text).splitlines() or ['']
    head = '\n'.join(lines[:12])
    return head if len(lines) <= 12 else head + '\n…'


def apply_patches(bundle, plan, backup_dir):
    """真写盘。每个文件改前先备份；任何一步对不上就整体不动那个补丁。"""
    if not plan['patches']:
        return {'applied': [], 'backup': [], 'error': ''}
    root = Path(backup_dir)
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    applied, backups = [], []
    touched = {}

    for patch in plan['patches']:
        path = Path(patch['file'])
        try:
            current = path.read_text(encoding='utf-8', errors='replace')
        except OSError as exc:
            return {'applied': applied, 'backup': backups,
                    'error': f'读不到 {path.name}：{exc}'}
        # 现场可能已经变了，再确认一次唯一性
        if current.count(patch['find']) != 1:
            return {'applied': applied, 'backup': backups,
                    'error': f'{path.name} 里那段代码已经变了，重新扫一次再修'}
        if str(path) not in touched:
            target = root / f'{stamp}__{uuid.uuid4().hex[:6]}__{path.name}'
            try:
                target.write_text(current, encoding='utf-8')
            except OSError as exc:
                return {'applied': applied, 'backup': backups,
                        'error': f'备份失败，没敢改：{exc}'}
            backups.append(str(target))
            touched[str(path)] = current
        updated = current.replace(patch['find'], patch['replace'], 1)
        try:
            path.write_text(updated, encoding='utf-8')
        except OSError as exc:
            return {'applied': applied, 'backup': backups,
                    'error': f'写不进去 {path.name}：{exc}'}
        applied.append({'file': str(path), 'lines': patch['replace'].count('\n') + 1})

    return {'applied': applied, 'backup': backups, 'error': ''}
