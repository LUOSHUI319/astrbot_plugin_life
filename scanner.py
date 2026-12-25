"""AI 扫一遍：把一整棵目录树里的工具认出来，对到能力上，直接接进去。

三步，各自独立，好排查：
  collect()  本地扫——只挑"像工具"的（有入口脚本 / 是 AstrBot 插件），递归到指定深度
  match()    一次模型调用——把候选对到能力清单上，带置信度和理由
  apply()    按认领结果直接登记，走的是同一套 binder.save，白名单照旧

为什么不让模型自己逛文件系统：它没有目录列表，只能瞎猜。先本地扫出来、
压成一张表再给它，又快又省 token，而且它想编也编不出不存在的路径。
"""
from pathlib import Path
import json
import re

from .domain import LifeError
from .bindings import detect_entry, read_meta, scan_plugin_tools, tool_score

# 这些目录里基本不会有"能直接用的工具"，进去纯烧时间
SKIP_DIRS = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', 'env', 'dist',
             'build', 'builds', '.idea', '.vscode', 'site-packages', 'tests', 'test',
             'docs', 'doc', '.tox', '.mypy_cache', '.pytest_cache', 'egg-info',
             'node_modules_backup', 'examples', 'example', 'samples'}

DEFAULT_DEPTH = 2
MAX_DEPTH = 4
MAX_CANDIDATES = 40
MAX_VISIT = 300

MATCH_SYSTEM = (
    '你在给一个 AI 的「生活插件」做能力接入。下面给两份东西：\n'
    '1. 能力清单（编号=中文名）——这是它想做的事\n'
    '2. 在一个目录里扫出来的候选（Python 脚本包，或者已装的 AstrBot 插件）\n'
    '请判断每个候选是干什么的，能对上哪个能力。规则：\n'
    '- **宁可漏，不许猜**。对不上任何能力就别分配\n'
    '- 一个能力最多分一个候选；几个候选抢同一个时，挑最像"主入口"的那个\n'
    '- confidence：high=名字/说明能确定；medium=像但不确定；low=纯猜\n'
    '- 插件（kind=plugin）若列出多个工具，在 tools 里写跟这个能力最相关的 1–3 个工具名\n'
    '- n 必须原样用给的编号，不许自己编\n'
    '只输出 JSON 数组，不要代码块，不要解释：\n'
    '[{"n":3,"capability":"draw","confidence":"high","why":"一句话理由","tools":[]}]'
)

PICK_SYSTEM = (
    '你在给一个 AI 的「生活插件」挑工具。现在只要满足**一个**能力：\n'
    '【能力】{capability}\n\n'
    '下面是在目录里扫出来的候选。请挑出最能干这件事的那一个。\n'
    '宁可说没有，也别硬凑——挑错了它以后会一直调一个没用的东西。\n'
    '插件若列出多个工具，在 tools 里写最相关的 1–3 个工具名。\n'
    '只输出 JSON 对象：\n'
    '{"n":3,"confidence":"high","why":"一句话理由","tools":[]}\n'
    '如果都不合适：{"n":0,"confidence":"low","why":"为什么都不行","tools":[]}'
)


def _clip(value, limit):
    text = '' if value is None else str(value)
    return text if len(text) <= limit else text[:limit] + '…'


def _json_list(text):
    """模型爱在数组前后说闲话，把第一个完整数组抠出来。"""
    start = text.find('[')
    while start != -1:
        depth = 0
        for index, char in enumerate(text[start:], start):
            if char == '[':
                depth += 1
            elif char == ']':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:index + 1])
                    except ValueError:
                        break
        start = text.find('[', start + 1)
    return []


def _hint(folder, entry):
    """一句话说明：先看 README，再看入口脚本的 docstring/首行注释。"""
    base = Path(folder)
    for name in ('README.md', 'readme.md', 'Readme.md', 'README.txt', '使用说明.md'):
        candidate = base / name
        if candidate.is_file():
            try:
                return _clip(candidate.read_text(encoding='utf-8', errors='replace').strip(), 260)
            except OSError:
                break
    if entry and Path(entry).is_file():
        try:
            source = Path(entry).read_text(encoding='utf-8', errors='replace')
        except OSError:
            return ''
        for pattern in (r'"""(.*?)"""', r"'''(.*?)'''"):
            match = re.search(pattern, source, re.S)
            if match:
                return _clip(match.group(1).strip(), 220)
        head = source.strip().splitlines()
        return _clip(head[0].strip(), 160) if head else ''
    return ''


def describe(binder, folder):
    """把一个目录描述成候选；不像工具就返回 None。"""
    base = Path(folder)
    meta = read_meta(base)
    entry = detect_entry(base)
    score, marks = tool_score(base)
    is_plugin = (base / 'metadata.yaml').is_file() and (base / 'main.py').is_file()

    if is_plugin:
        tools = [item['name'] for item in scan_plugin_tools(base)][:12]
        return {'path': str(base), 'name': base.name, 'kind': 'plugin',
                'title': meta.get('display_name') or '', 'entry': entry,
                'tools': tools, 'score': score, 'marks': marks,
                'hint': _hint(base, entry) or _clip(
                    meta.get('short_desc') or meta.get('desc') or '', 220)}
    if score >= 4 and entry:
        return {'path': str(base), 'name': base.name, 'kind': 'toolkit',
                'title': '', 'entry': entry, 'tools': [], 'score': score,
                'marks': marks, 'hint': _hint(base, entry)}
    return None


def collect(binder, root, depth=DEFAULT_DEPTH, limit=MAX_CANDIDATES):
    """广度优先扫一棵树。只往"看着像东西"的方向走，别把整块盘翻一遍。"""
    base = Path(binder.check_root(root))
    depth = max(1, min(int(depth or DEFAULT_DEPTH), MAX_DEPTH))
    out, queue, visited = [], [(base, 0)], 0
    while queue and len(out) < limit and visited < MAX_VISIT:
        folder, level = queue.pop(0)
        if folder != base:
            visited += 1
            item = describe(binder, folder)
            if item:
                out.append(item)
        if level >= depth:
            continue
        for row in binder._subdirs(folder):
            if row['name'].lower() in SKIP_DIRS:
                continue
            queue.append((Path(row['path']), level + 1))
    return out


def _table(candidates):
    lines = []
    for index, item in enumerate(candidates, 1):
        title = item.get('title') or item.get('name')
        lines.append(f"#{index} [{item['kind']}] {title}")
        lines.append(f"    路径: {item['path']}")
        if item.get('tools'):
            lines.append('    工具: ' + ', '.join(item['tools']))
        marks = ' · '.join(item.get('marks') or [])
        if marks:
            lines.append('    特征: ' + marks)
        hint = (item.get('hint') or '').replace('\n', ' ')
        if hint:
            lines.append('    说明: ' + hint)
    return '\n'.join(lines)


CONFIDENCE_RANK = {'high': 3, 'medium': 2, 'low': 1}


async def match_all(prober, candidates, capabilities):
    """一批候选 → 一张认领表。一个能力只留最优的那个。"""
    if not candidates:
        return []
    caps = ', '.join(f"{c['id']}={c['name']}" for c in capabilities)
    prompt = f'【能力清单】\n{caps}\n\n【目录里扫到的候选】\n{_table(candidates)}'
    raw = await prober.ask(prompt, MATCH_SYSTEM)
    parsed = _json_list(raw)
    best = {}
    for row in parsed:
        if not isinstance(row, dict):
            continue
        try:
            index = int(row.get('n') or 0)
        except (TypeError, ValueError):
            continue
        if not 1 <= index <= len(candidates):
            continue
        capability = str(row.get('capability') or '').strip()
        if capability not in {c['id'] for c in capabilities}:
            continue
        confidence = str(row.get('confidence') or 'low').strip().lower()
        if confidence not in CONFIDENCE_RANK:
            confidence = 'low'
        candidate = candidates[index - 1]
        entry = {'action_id': capability,
                 'path': candidate['path'],
                 'name': candidate.get('title') or candidate['name'],
                 'kind': candidate['kind'],
                 'mode': 'plugin' if candidate['kind'] == 'plugin' else 'toolkit',
                 'tools': [str(t)[:120] for t in (row.get('tools') or [])
                           if str(t).strip()][:3] or candidate.get('tools', [])[:3],
                 'confidence': confidence,
                 'why': _clip(row.get('why'), 200)}
        previous = best.get(capability)
        if previous is None or (
                CONFIDENCE_RANK[confidence], candidate.get('score') or 0) > (
                CONFIDENCE_RANK[previous['confidence']], 0):
            best[capability] = entry
    return sorted(best.values(), key=lambda item: -CONFIDENCE_RANK[item['confidence']])


async def pick_one(prober, capability, candidates, label=None):
    """只挑一个能力要用的工具。

    capability 必须是 catalog 的 id（search 这种），label 才是给人看的中文名；
    提示词里用 label，返回的 action_id 用 capability。
    """
    if not candidates:
        return None
    prompt = f'【候选】\n{_table(candidates)}'
    raw = await prober.ask(prompt, PICK_SYSTEM.replace('{capability}', str(label or capability)))
    from .prober import _json_block
    parsed = _json_block(raw)
    if not isinstance(parsed, dict):
        return None
    try:
        index = int(parsed.get('n') or 0)
    except (TypeError, ValueError):
        return None
    if not 1 <= index <= len(candidates):
        return None
    candidate = candidates[index - 1]
    return {'action_id': capability,
            'path': candidate['path'],
            'name': candidate.get('title') or candidate['name'],
            'kind': candidate['kind'],
            'mode': 'plugin' if candidate['kind'] == 'plugin' else 'toolkit',
            'tools': [str(t)[:120] for t in (parsed.get('tools') or [])
                      if str(t).strip()][:3] or candidate.get('tools', [])[:3],
            'confidence': str(parsed.get('confidence') or 'low').strip().lower()[:10],
            'why': _clip(parsed.get('why'), 200)}
