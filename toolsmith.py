"""工具锻造：让模型写一个新的命令行小工具出来。

两条入口共用这一套：
  · 管理页「新建工具」——人写一句需求，模型出代码，**人看过才落盘**
  · `life_make_tool`——唤醒时它自己缺什么就造什么，没人看着，所以闸更严

闸分三档，按"有没有人看着"递进：
  check()     谁都过：能编译、有 __main__、不超长、没几个明显危险调用
  check(autonomous=True)  自造时才过：import 必须在白名单里，危险调用直接拒
  write()     落盘只允许落在 <插件>/tools/ 底下，目录名固定 gen_<能力id>

为什么不干脆让它写哪儿都行：工具是**会被执行**的代码。落盘位置收在插件自己的
tools/ 里，好处是删掉这个目录就等于撤销、`scan_tools()` 还能认出来，
坏处是它不能往别处乱拉文件——这个取舍是对的。
"""
from pathlib import Path
import ast
import json
import re
import shutil
import time

from .domain import LifeError

MAX_CODE = 20000
MAX_LINES = 260

# 自造模式下只许这些（标准库、够用、不含直接的系统调用）
SAFE_IMPORTS = {
    'argparse', 'json', 'os', 're', 'sys', 'time', 'datetime', 'pathlib', 'textwrap',
    'math', 'random', 'hashlib', 'base64', 'urllib', 'http', 'html', 'csv', 'collections',
    'itertools', 'functools', 'typing', 'dataclasses', 'string', 'unicodedata', 'statistics',
    'difflib', 'uuid', 'tempfile', 'shutil', 'glob', 'io', 'socket', 'ssl', 'gzip', 'zipfile',
}

# 看一眼就要提醒的调用（管理页只提示，自造模式直接拒）
RISKY_CALLS = {
    'os.system': '直接调系统命令',
    'os.remove': '删文件',
    'os.rmdir': '删目录',
    'os.removedirs': '删目录',
    'shutil.rmtree': '递归删目录',
    'eval': '动态执行字符串',
    'exec': '动态执行字符串',
    'compile': '动态编译',
    '__import__': '动态导入',
}

TOOL_SYSTEM = (
    '你在给一个 AI 写一个新的**命令行小工具**，它会被人和 agent 用 shell 调起来。\n'
    '【硬要求】\n'
    '- 单文件 Python，**只用标准库**，别引入要 pip 装的东西\n'
    '- 必须有 argparse，必须支持 `--help`，必须 `if __name__ == "__main__":`\n'
    '- 结果 print 到 stdout（人能读），出错 print 到 stderr 并用非 0 退出码\n'
    '- 参数尽量少、默认值给全；网络请求必须带 timeout\n'
    '- **不要删东西，不要往工具目录之外写文件**\n'
    '- 一个文件别超过 200 行，别炫技\n'
    '【输出】只输出一个 JSON 对象，不要代码块不要解释：\n'
    '{"slug":"小写英文短横线","why":"一句话说清它怎么用、跑什么命令",'
    '"code":"完整 python 源码字符串","readme":"三五行说明"}'
)

AUTONOMOUS_EXTRA = (
    '\n【这次没人看着你写】所以额外限制：\n'
    '- import 只能用标准库里这几类：' + ', '.join(sorted(SAFE_IMPORTS)) + '\n'
    '- 不许用 ' + ', '.join(sorted(RISKY_CALLS)) + '\n'
    '- 做不了就老实说不做，别硬凑一个半成品\n'
)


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


def _dotted(node):
    """把 os.path.join 这种属性链还原成点号名字。"""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return '.'.join(reversed(parts))
    return ''


def check(code, autonomous=False):
    """闸一：能不能编译、有没有 main、导了什么、碰了什么。"""
    text = str(code or '')
    if not text.strip():
        return {'ok': False, 'error': '代码是空的'}
    if len(text) > MAX_CODE:
        return {'ok': False, 'error': f'代码太长（{len(text)} 字，上限 {MAX_CODE}）'}
    lines = text.count('\n') + 1
    if lines > MAX_LINES:
        return {'ok': False, 'error': f'代码太长（{lines} 行，上限 {MAX_LINES}）'}

    try:
        compile(text, '<generated tool>', 'exec')
    except SyntaxError as exc:
        return {'ok': False, 'error': f'语法错：第 {exc.lineno} 行 {exc.msg}'}
    except Exception as exc:
        return {'ok': False, 'error': f'编译不了：{exc!r}'[:200]}

    tree = ast.parse(text)
    imports, risky = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                imports.add(node.module.split('.')[0])
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name in RISKY_CALLS:
                risky.append(f'{name}（{RISKY_CALLS[name]}）')

    has_main = '__main__' in text
    if not has_main:
        return {'ok': False, 'error': '没有 `if __name__ == "__main__":`，跑不起来'}
    if 'argparse' not in imports:
        return {'ok': False, 'error': '没用 argparse——--help 就没有了，检测会判不可用'}

    outside = sorted(imports - SAFE_IMPORTS)
    if autonomous:
        if outside:
            return {'ok': False,
                    'error': '自造模式下不许用这些 import：' + ', '.join(outside)}
        if risky:
            return {'ok': False, 'error': '自造模式下不许出现：' + '；'.join(risky)}

    return {'ok': True, 'error': '', 'imports': sorted(imports), 'outside': outside,
            'risky': risky, 'lines': lines, 'chars': len(text),
            'has_help': 'add_argument' in text}


async def propose(prober, goal, capability, autonomous=False):
    """让模型写。返回 {'slug','code','readme','why'}。"""
    goal = str(goal or '').strip()
    if not goal:
        raise LifeError('EMPTY_GOAL', '先说清这个工具要干什么')
    prompt = (f'【这个工具是给哪个能力用的】{capability}\n'
              f'【要它干什么】{goal[:1200]}')
    system = TOOL_SYSTEM + (AUTONOMOUS_EXTRA if autonomous else '')
    raw = await prober.ask(prompt, system)
    parsed = _json_block(raw)
    if not isinstance(parsed, dict):
        raise LifeError('BAD_TOOL', '模型没给出能用的工具，再试一次', 502)
    code = str(parsed.get('code') or '')
    if code.startswith('```'):
        code = re.sub(r'^```[a-zA-Z]*\n?', '', code)
        code = re.sub(r'\n?```$', '', code)
    slug = re.sub(r'[^a-z0-9\-]', '', str(parsed.get('slug') or '').lower())[:40]
    return {'slug': slug or 'tool', 'code': code,
            'readme': str(parsed.get('readme') or '')[:2000],
            'why': str(parsed.get('why') or '')[:400]}


def write(tools_dir, action_id, slug, code, readme, keep_prev=True):
    """闸三：只往 <插件>/tools/gen_<能力id>/ 里写，别处一律拒。"""
    base = Path(tools_dir).resolve()
    action = re.sub(r'[^a-z0-9_]', '', str(action_id or '').lower())[:40]
    if not action:
        raise LifeError('BAD_ACTION', '缺少能力编号')
    folder = (base / f'gen_{action}').resolve()
    try:
        folder.relative_to(base)
    except ValueError:
        raise LifeError('OUT_OF_SCOPE', '工具只能落在插件自己的 tools/ 里')

    folder.mkdir(parents=True, exist_ok=True)
    entry = folder / 'cli.py'
    previous = ''
    if entry.is_file() and keep_prev:
        try:
            previous = entry.read_text(encoding='utf-8', errors='replace')
        except OSError:
            previous = ''
    if previous:
        stamp = time.strftime('%Y%m%d_%H%M%S')
        try:
            (folder / f'cli.py.prev_{stamp}').write_text(previous, encoding='utf-8')
        except OSError:
            pass

    entry.write_text(code if code.endswith('\n') else code + '\n', encoding='utf-8')
    header = f'# {slug}\n\n'
    if readme.strip():
        header += readme.strip() + '\n'
    header += ('\n> 这个工具是 AI 写的。用 `python cli.py --help` 看用法；'
               '删掉这个目录就等于撤销。\n')
    (folder / 'README.md').write_text(header, encoding='utf-8')
    return {'folder': str(folder), 'entry': str(entry),
            'readme': str(folder / 'README.md'),
            'had_previous': bool(previous)}
