"""工具层：让唤醒时的"我"知道自己有什么，但一次只给目录，详情按需打开。

为什么要这两步：
- 一次把所有工具的完整说明塞进提示词，几十个工具就是几千字，每趟醒来都付这个钱；
- 而且大部分趟次只用得上一个。

所以分两步：
  1. 材料里给一份**目录**：每层一句话（介绍可由管理员在能力登记表里覆盖）；
  2. 它挑中哪个，调 `life_tool_open`：
     · plugin  → 把那个插件下的工具真正挂进本轮 ToolSet，下一轮就能直接调；
     · toolkit → 给出入口脚本、相对路径、使用手册（README 或管理员填的路径）。

发现顺序：宿主注册表（最准）→ 插件内 tools/ → 管理员额外登记的外部工具包。
一律只读，不改任何插件的文件。
"""
from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from astrbot.core.agent.tool import FunctionTool

PLUGIN_RE = re.compile(r'astrbot_plugin_[A-Za-z0-9_]+')
# 宿主自带那组工具（astrbot_execute_shell / astrbot_execute_python / astrbot_file_read…）
# _owner_plugin 会把它归到 'astrbot'。它们是宿主级执行权限，不该出现在独处的工具层里。
HOST_BUILTIN_GROUP = 'astrbot'
# 2026-12-25：望山要求全开放——原来屏蔽的 dd_ws_* 和宿主工具组都放回来了。
# 这两个常量留着，以后想再收窄直接往里填。
SOLO_BLOCKED_PLUGINS = ()
SOLO_BLOCKED_PREFIX = ()


def _solo_blocked(tool):
    name = str(getattr(tool, 'name', '') or '')
    if any(name.startswith(p) for p in SOLO_BLOCKED_PREFIX):
        return True
    return _owner_plugin(tool) in SOLO_BLOCKED_PLUGINS
MANUAL_NAMES = ('SKILL.md', 'README.md', 'USAGE.md', 'manual.md', 'README.txt', 'readme.md', '使用说明.md', '_来源说明.md', 'MANUAL.md')
INDEX_PER_LAYER = 12
INDEX_INTRO = 60
MANUAL_CHARS = 1800

ENTRY_NAMES = ('search.py', 'cli.py', '__main__.py', 'main.py', 'run.py')


def _read_head(path, limit):
    """2026-12-15（5.3）：有界读取——最多读 limit 字节，不把整份文件读进内存。"""
    try:
        with open(path, 'rb') as fh:
            raw = fh.read(limit + 1)
    except OSError:
        return '', False
    truncated = len(raw) > limit
    raw = raw[:limit]
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        text = raw.decode('utf-8', errors='replace')
    return text, truncated


def _clean_md(value):
    """README 首行常是 `# 标题` / `> 面向：…` / `**加粗**`，清掉这些符号再当介绍。"""
    text = str(value or '').strip()
    for _ in range(2):
        text = text.lstrip('#> ').strip()
    text = text.replace('**', '').replace('`', '')
    return text


def _short(value, limit=INDEX_INTRO):
    text = ' '.join(_clean_md(value).split())
    return text if len(text) <= limit else text[:limit] + '…'


def _first_sentence(value, limit=INDEX_INTRO):
    text = _short(value, 400)
    for mark in ('。', '\n', '；'):
        if mark in text[:limit]:
            return text.split(mark)[0][:limit]
    return _short(text, limit)


def _owner_plugin(tool):
    hit=PLUGIN_RE.search(str(getattr(tool,'handler_module_path','') or ''))
    if hit:return hit.group(0)
    """认一个工具属于哪个插件：模块路径里那段 astrbot_plugin_xxx 最可靠。"""
    for holder in (tool, getattr(tool, 'handler', None), type(tool)):
        module = getattr(holder, '__module__', '') or ''
        hit = PLUGIN_RE.search(module)
        if hit:
            return hit.group(0)
    name = str(getattr(tool, 'name', '') or '')
    for part in name.split('_'):
        if part.startswith('astrbot'):
            return part
    return 'astrbot_plugin_life'


def _allow_set(value):
    if not isinstance(value,str):return set()
    return {v.strip() for v in value.replace('，',',').replace('、',',').split(',') if v.strip()}


def enabled(core):
    return (getattr(core,'runtime',None) or {}).get('solo_tools') is True


def permitted(core,key):
    # 2026-12-15：名单留空 = 已接入的全部授权；填了才按名单收窄。
    if not enabled(core): return False
    allow = _allow_set(core.runtime.get('tool_allow'))
    if allow and key not in allow: return False
    if key=='t:search' and core.runtime.get('search') is not True: return False
    return True


def authorized(core,context,holder,tool,params):
    name=tool.name
    if _solo_blocked(tool):return False
    if name=='life_search':return enabled(core) and core.runtime.get('search') is True
    if name in ('life_tool_list','life_tool_open'):return enabled(core)
    if name=='life_api_call':key='a:'+str(params.get('capability') or '').strip()
    elif name=='life_package_run':key=str(params.get('key') or '')
    elif name in holder.get('mounted',{}):
        key=holder['mounted'][name]
        if not any(t is tool for t in _registered(context)):return False
    else:return holder.get('internal',{}).get(name) is tool
    return permitted(core,key) and holder.get('opened',{}).get(key)==getattr(core,'binding_rev',0)


def _registered(context):
    """宿主注册表里的全部 llm_tool。拿不到就返回空，唤醒照常进行。"""
    try:
        registry = context.provider_manager.llm_tools
        return [t for t in (getattr(registry,'func_list',[]) or []) if getattr(t,'active',True)]
    except Exception:
        return []


def _manual_in(folder):
    base = Path(folder)
    for name in MANUAL_NAMES:
        candidate = base / name
        if candidate.is_file():
            return candidate
    try:
        for candidate in sorted(base.glob('*.md'))[:1]:
            return candidate
    except OSError:
        pass
    return None


def _entry_in(folder):
    """只认约定入口名。不退回"目录里随便哪个 .py"——工作区里到处是脚本，
    那样会把聊天记录目录也当成工具包。"""
    base = Path(folder)
    for name in ENTRY_NAMES:
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def _overrides(core):
    """管理员在能力登记表里写的一句话介绍与手册位置，键是工具层 key。"""
    out = {}
    try:
        for action_id, row in (core.binder().all() or {}).items():
            out[str(action_id)] = {'mode': row.get('mode') or '', 'intro': row.get('label') or '',
                                   'manual': row.get('flow') or '', 'name': row.get('label') or '',
                                   'tools':json.loads(row.get('tools') or '[]'),'ref': row.get('ref') or '',
                                   'entry': row.get('entry') or ''}
    except Exception:
        return out
    return out


def discover(context,core):
    if not enabled(core):return []
    return [i for i in _discover(context,core) if permitted(core,i['key'])]


def _discover(context, core):
    """列出工具层。返回 [{key, layer, name, intro, ref, manual, tools, auto}]。"""
    items, seen = [], set()
    over = _overrides(core)
    for action,row in over.items():
        layer=row['mode']
        if layer not in ('manual','api','plugin'):continue
        key={'api':'a:','manual':'m:','plugin':'p:'}[layer]+action
        items.append(dict(key=key,layer=layer,name=row['name'] or action,
            intro=_short(row['intro'] or row['manual'] or action),ref=Path(row['ref']).name if layer=='plugin' else action,
            manual=row['manual'],tools=row['tools'],auto=False))
        seen.add(key)

    # ---- 1) 插件层：宿主注册表按插件分组 --------------------------------
    covered={}
    for item in items:
        if item['layer']=='plugin':
            covered.setdefault(item['ref'],[]).append(item['tools'])
    groups = {}
    for tool in _registered(context):
        plugin = _owner_plugin(tool)
        if plugin == 'astrbot_plugin_life':
            # 自己的 life_* 已经直接挂在手上了，别在目录里再列一遍自己。
            # 2026-12-25：宿主那组（shell/python/file_read…）也列进来了——望山要全开放。
            continue
        if _solo_blocked(tool):
            continue
        if any(not subset or tool.name in subset for subset in covered.get(plugin,())):
            continue
        groups.setdefault(plugin, []).append(tool)
    for plugin, tools in sorted(groups.items()):
        key = 'p:' + plugin.replace('astrbot_plugin_', '', 1)
        if key in seen:key='p:remaining:'+plugin
        if key in seen:continue
        seen.add(key)
        custom = over.get(key) or over.get(plugin) or {}
        names = [str(getattr(t, 'name', '') or '') for t in tools if getattr(t, 'name', None)]
        tool_docs = {str(getattr(t, 'name', '') or ''): _short(getattr(t, 'description', '') or '', 70)
                     for t in tools if getattr(t, 'name', None)}
        intro = custom.get('intro') or _first_sentence(getattr(tools[0], 'description', ''))
        items.append({'key': key, 'layer': 'plugin', 'name': custom.get('name') or ('宿主自带工具' if plugin == HOST_BUILTIN_GROUP else plugin),
                      'intro': _short(intro), 'ref': plugin, 'manual': custom.get('manual') or '',
                      'tools': names, 'tool_docs': tool_docs, 'auto': True})

    # ---- 2) 工具包层：插件自带 tools/ --------------------------------
    try:
        from .core import scan_tools as _scan_builtin
        builtin = _scan_builtin()
    except Exception:
        builtin = {}
    for name, (label, entry) in sorted(builtin.items()):
        if name in over:continue
        key = 't:' + name
        if key in seen:
            continue
        seen.add(key)
        custom = over.get(key) or over.get(name) or {}
        folder = Path(entry).parent
        manual = custom.get('manual') or ''
        found = _manual_in(folder)
        intro = custom.get('intro') or ''
        if not intro and found is not None:
            text_head, _ = _read_head(found, 4096)
            intro = _first_sentence(text_head, 90) if text_head else ''
        items.append({'key': key, 'layer': 'toolkit', 'name': custom.get('name') or name,
                      'intro': _short(intro or label), 'ref': str(folder),
                      'manual': manual or (str(found) if found else ''),
                      'entry': entry, 'tools': [], 'auto': True})

    # ---- 3) 外部工具包：只认管理员显式登记的 ----------------------------
    # 不再遍历 extra_roots 的子目录：那棵树是工作区，几十个目录里一半带脚本，
    # 全扫进来会变成几十页噪声，反而看不出哪个真能用。
    # 登记走面板的能力表（mode=toolkit，label=一句话介绍，flow=手册/说明位置）。
    for action_id, row in sorted(over.items()):
        if row.get('mode') != 'toolkit':
            continue
        key = 't:' + action_id
        if key in seen:
            continue
        ref = row.get('ref') or ''
        folder = Path(ref) if ref else None
        if folder is None or not folder.is_dir():
            continue
        seen.add(key)
        manual = row.get('manual') or ''
        if not (manual and Path(manual).is_file()):
            found = _manual_in(folder)
            manual = str(found) if found is not None else manual
        reg_entry = str(row.get('entry') or '')
        if reg_entry and not Path(reg_entry).is_file():
            reg_entry = ''
        items.append({'key': key, 'layer': 'toolkit',
                      'name': row.get('name') or folder.name,
                      'intro': _short(row.get('intro') or '外部工具包'),
                      'ref': str(folder), 'manual': manual, 'entry': reg_entry,
                      'tools': [], 'auto': False})
    return items


def render_index(items, budget=4000):
    """目录文本。只给"是什么"，不给"怎么用"——怎么用等它挑完再问。

    2026-12-15（5.3）：不再截成 12 项 / 4 个工具。整份目录尽量给全，
    实在超长就截断并说明还剩多少、用 life_tool_list 查（支持关键词和翻页）。
    """
    if not items:
        return ''
    lines = ['【已注册的工具 · 目录】',
             '这里只列名字和一句话。想用哪个，先调 life_tool_open(key="目录编号") 读它的具体用法，再动手。']
    blocks = (('plugin', '· 插件（打开后它的工具直接可调）'),
              ('toolkit', '· 工具包（打开后看手册和可用入口）'),
              ('manual', '· 手写流程'), ('api', '· API 能力'))
    total = len(items); shown = 0; stopped = False
    for layer, title in blocks:
        rows = [item for item in items if item['layer'] == layer]
        if not rows:
            continue
        lines.append(title)
        for item in rows:
            if sum(len(x) + 1 for x in lines) > budget:
                stopped = True; break
            lines.append(f'  - {item["key"]}｜{item["name"]}：{item["intro"]}')
            docs = item.get('tool_docs') or {}
            for name in item['tools']:
                note = docs.get(name) or ''
                lines.append(f'      · {name}：{note}' if note else f'      · {name}')
            shown += 1
        if stopped:
            break
    if stopped:
        lines.append(f'…目录较长，只列了前 {shown} / {total} 项。用 life_tool_list 看全部（可带 query 关键词、offset 翻页）。')
    lines.append('没有合适的就别硬凑——这不是任务清单，是手边有什么。')
    return '\n'.join(lines)


def render_full(items, layer='all', query='', offset=0, limit=40):
    rows = [item for item in items if layer in ('all', item['layer'])]
    q = str(query or '').strip().lower()
    if q:
        def hay(it):
            return ' '.join([str(it.get('key') or ''), str(it.get('name') or ''), str(it.get('intro') or ''),
                             str(it.get('manual') or '')] + [str(x) for x in (it.get('tools') or [])]).lower()
        rows = [it for it in rows if q in hay(it)]
    total = len(rows)
    try:
        offset = max(0, int(offset or 0)); limit = max(1, min(200, int(limit or 40)))
    except (TypeError, ValueError):
        offset, limit = 0, 40
    page = rows[offset:offset + limit]
    if not page:
        return f'没有找到。共 {total} 项。' if q else '工具层是空的。'
    lines = []
    for item in page:
        head = f'{item["key"]}｜{item["name"]}（{item["layer"]}）：{item["intro"]}'
        if item['tools']:
            head += '｜工具：' + '、'.join(item['tools'])
        if item.get('tool_docs'):
            pass
        if item['manual'] and item['layer'] == 'toolkit':
            head += '｜手册：' + item['manual']
        lines.append(head)
    if offset or total > offset + len(page):
        lines.append(f'（第 {offset + 1}–{offset + len(page)} 项，共 {total} 项；用 offset 翻页）')
    return '\n'.join(lines)


def _mount(context, item, holder):
    """把插件层这一项下面的工具真正挂进本轮 ToolSet。返回挂上的名字。"""
    if holder is None:
        return []
    tools = holder.get('tools')
    loaded = holder.setdefault('loaded', set())
    if tools is None:
        return []
    names = []
    ref = item['ref']
    for tool in _registered(context):
        if ref == 'astrbot_plugin_life':
            continue
        # 2026-12-25：宿主组（ref='astrbot'）不是 astrbot_plugin_xxx 形式，单独放行
        if ref != HOST_BUILTIN_GROUP and not PLUGIN_RE.fullmatch(ref):
            continue
        if _owner_plugin(tool) != ref:
            continue
        name = str(getattr(tool, 'name', '') or '')
        if item['tools'] and name not in item['tools']:continue
        if not name:
            continue
        try:
            if name.startswith('life_') or (name not in loaded and tools.get_tool(name) is not None):continue
            if name not in loaded:
                tools.add_tool(tool)
                loaded.add(name)
                holder.setdefault('mounted',{})[name]=item['key']
            names.append(name)
        except Exception:
            continue
    return names


def _detail_plugin(context, item, holder):
    mounted = _mount(context, item, holder)
    lines = [f'已打开：{item["name"]}（插件）']
    if item['intro']:
        lines.append('它是干什么的：' + item['intro'])
    if not mounted:
        lines.append('这个插件当前没有注册任何可调用工具，或它的实例已经卸载。')
        return '\n'.join(lines)
    lines.append('这一轮你现在就能直接调用下面这些（参数照定义给，不用再问）：')
    for tool in _registered(context):
        name = str(getattr(tool, 'name', '') or '')
        if name not in mounted:
            continue
        desc = _short(getattr(tool, 'description', ''), 220)
        params = getattr(tool, 'parameters', None) or {}
        props = params.get('properties') if isinstance(params, dict) else None
        required = params.get('required') if isinstance(params, dict) else None
        argline = ''
        if isinstance(props, dict) and props:
            parts = []
            for key, spec in list(props.items())[:10]:
                spec = spec if isinstance(spec, dict) else {}
                note = _short(spec.get('description') or spec.get('type') or '', 50)
                star = '*' if isinstance(required, list) and key in required else ''
                parts.append(f'{key}{star}' + (f'（{note}）' if note else ''))
            argline = '｜参数：' + '；'.join(parts)
        lines.append(f'- {name}：{desc}{argline}')
    lines.append('用完了还想用别的东西，就再 open 一个——同一轮里可以打开多个。')
    return '\n'.join(lines)


def _detail_toolkit(item):
    folder = Path(item['ref'])
    entry = Path(item['entry']) if item.get('entry') else _entry_in(folder)
    lines = [f'已打开：{item["name"]}（工具包）']
    if item['intro']:
        lines.append('它是干什么的：' + item['intro'])
    lines.append('入口：' + (str(entry) if entry else '（没认出入口脚本）'))
    lines.append('目录：' + str(folder))
    if item['ref']:
        try:
            names = [p.name for p in sorted(folder.iterdir(), key=lambda p: p.name.lower())][:15]
            lines.append('里面有：' + '、'.join(names))
        except OSError:
            pass
    manual = item['manual']
    body = ''
    if manual:
        path = Path(manual)
        if path.is_file():
            head, more = _read_head(path, MANUAL_CHARS * 4)
            body = head[:MANUAL_CHARS]
            if more or len(head) > MANUAL_CHARS:
                body += '\n…（说明较长，只给了开头；后面还有）'
        if not body:
            body = str(manual)[:MANUAL_CHARS]
    if body:
        lines.append('手册：')
        lines.append(body)
    else:
        lines.append('没有找到手册。要确认它的用法，最省事的是让入口脚本打一次 --help。')
    if entry:
        lines.append('这是命令行工具，不是我能直接调的函数：要跑它得有执行命令行的手段。'
                     '手上没有那样的手段，就把路径留着、先做别的，别自己编造它的输出。')
    else:
        lines.append('没有认出标准入口脚本。你可以先看看上面列出的文件、说明文档，'
                     '自己判断该怎么用；确认不了就别硬跑，也别编造它的输出。')
    return '\n'.join(lines)


def open_item(context, core, key, holder=None):
    """打开一项。返回 (给模型看的文本, 本轮挂上的工具名)。"""
    raw = str(key or '').strip()
    if not raw:
        return '要给一个 key（目录里每行开头的 p:xxx 或 t:xxx）。', []
    revision=getattr(core,'binding_rev',0)
    items = discover(context, core)
    hit = next((item for item in items if item['key'] == raw), None)
    if hit is None or not permitted(core,raw):return '请使用已授权的完整目录编号。',[]
    if holder is not None:holder.setdefault('opened',{})[raw]=revision
    if hit['layer'] == 'plugin':
        return _detail_plugin(context, hit, holder), list(
            (holder or {}).get('loaded') or [])
    if hit['layer']=='manual':return '手写流程（供选择）：'+hit['manual'][:3800],[]
    if hit['layer']=='api':
        from .api_tool import ApiCallTool
        if not holder or holder.get('tools') is None:return '当前场次未连接 API 工具',[]
        holder['tools'].add_tool(ApiCallTool(core=core,host=context))
        return f"请调用 life_api_call，capability={hit['ref']}，prompt 填本次请求。",['life_api_call']
    entry=hit.get('entry') or _entry_in(hit['ref'])
    if entry and holder and holder.get('tools') is not None:
        runner=holder.setdefault('package',PackageTool())
        runner.entries[hit['key']]=entry
        holder['tools'].add_tool(runner)
        return f"已打开 {hit['key']}。用 life_package_run(key, args) 调用，args 为字符串数组。\n"+_detail_toolkit(hit).rsplit('这是命令行工具',1)[0],['life_package_run']
    return _detail_toolkit(hit), []


@dataclass
class PackageTool(FunctionTool):
    name:str='life_package_run'
    description:str='调用本场已打开的 Python 工具包。按手册逐项填写参数，查看帮助可用 ["--help"]。'
    parameters:dict=field(default_factory=lambda:{'type':'object','properties':{'key':{'type':'string'},'args':{'type':'array','items':{'type':'string'}}},'required':['key','args']})
    entries:dict=field(default_factory=dict)

    async def call(self,context,**kw):
        import asyncio,sys
        entry=self.entries.get(kw.get('key'));args=kw.get('args')
        if not entry or not isinstance(args,list) or not all(isinstance(x,str) for x in args):return '请先打开工具包并按手册填写参数。'
        proc=await asyncio.create_subprocess_exec(sys.executable,'-X','utf8',str(entry),*args,cwd=str(entry.parent),
            stdin=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        try:
            output,_=await proc.communicate()
        finally:
            if proc.returncode is None:
                proc.kill();await proc.wait()
        return f'退出码 {proc.returncode}：'+output.decode('utf8','replace')[:3900]


# ---------------------------------------------------------------- 工具面
@dataclass
class ToolListTool(FunctionTool):
    name: str = 'life_tool_list'
    description: str = ('看工具层的完整目录（插件类 = 可直接调用；工具包类 = 按入口路径与手册用）。'
                        '平时用不上——材料里已经给了摘要；只有摘要被截断、或想确认到底还有什么时候才开。')
    parameters: dict = field(default_factory=lambda: {'type': 'object', 'properties': {
        'layer': {'type': 'string', 'enum': ['all', 'plugin', 'toolkit','manual','api'],
                  'description': '只列某一层，默认 all'},
        'query': {'type': 'string', 'description': '按关键词或工具名找，可不填'},
        'offset': {'type': 'integer', 'description': '从第几项开始（翻页用），默认 0'},
        'limit': {'type': 'integer', 'description': '一页最多几项，默认 40，最多 200'}},
        'required': []})
    core: Any = None
    astrbot: Any = None

    async def call(self, context, **kw):
        import asyncio
        try:
            items = await asyncio.to_thread(discover, self.astrbot, self.core)
        except Exception as exc:
            return f'读工具层失败：{type(exc).__name__}'
        return render_full(items, str(kw.get('layer') or 'all'), str(kw.get('query') or ''),
                           kw.get('offset') or 0, kw.get('limit') or 40)


@dataclass
class ToolOpenTool(FunctionTool):
    name: str = 'life_tool_open'
    description: str = ('打开工具层里的一项，取它到底怎么用。插件类：把它下面的工具挂进你这一轮能调用的列表，'
                        '下一轮就能直接调；工具包类：给你入口脚本路径和使用手册。'
                        '要用某个东西之前，先开它——不要凭名字猜参数。')
    parameters: dict = field(default_factory=lambda: {'type': 'object', 'properties': {
        'key': {'type': 'string', 'description': '目录里每行开头的 p:xxx 或 t:xxx'}},
        'required': ['key']})
    core: Any = None
    astrbot: Any = None
    holder: Any = None

    async def call(self, context, **kw):
        import asyncio
        try:
            text, _ = await asyncio.to_thread(open_item, self.astrbot, self.core,
                                              kw.get('key'), self.holder)
            return text
        except Exception as exc:
            return f'打开失败：{type(exc).__name__}: {exc}'


def build_tools(core, astrbot, holder):
    """挂给唤醒用的那两个工具。holder 是 run() 里那个可变 dict，用来动态加工具。"""
    return [ToolListTool(core=core, astrbot=astrbot),
            ToolOpenTool(core=core, astrbot=astrbot, holder=holder)]
