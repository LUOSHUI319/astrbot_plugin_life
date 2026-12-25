"""能力指向：一个能力到底靠什么干活，登记在这儿。

三种模式——
  manual   手写流程。一段做法说明，没有可执行文件。它进的是提示词，不是命令行。
  plugin   本地插件。指向已装插件的目录，顺手把里面 @filter.llm_tool 声明的工具名
           抓出来，唤醒时并进可用工具集。这才是指向的价值。
  toolkit  路径工具包。指向一个目录，认里面的入口脚本，检测时真跑一次。

设计上和交接文档里的搜索层一致：**只登记，不复制**。
指向就是一条记录，撤销就是把那行删掉，插件目录一个字节都不动。

能指向哪儿是被框住的：
  plugin  → 只能在 AstrBot 的 data/plugins 树里（那是它自己的地盘）
  toolkit → 工具白名单 = 插件内 tools/（固定一个）+ 管理员自填两个根目录
"""
from pathlib import Path
import json
import re
import time
import urllib.parse
import uuid

from .domain import LifeError

MODES = ('manual', 'plugin', 'toolkit', 'api')
ENTRY_NAMES = ('search.py', 'cli.py', '__main__.py', 'main.py', 'run.py', 'tool.py')
MAX_FLOW = 8000
MAX_ROOTS = 2
ROOTS_KEY = 'capability_roots'
DEFAULT_ROOTS = ('E:\\AI工作区', '')
# 目前只认 openai 兼容协议：国产中转、Ollama、LM Studio、OpenRouter 全是这套
API_TYPES = ('openai',)

# @filter.llm_tool(name="x") / @llm_tool("x")
CALL = re.compile(r'llm_tool\s*\(')
NAME_EQ = re.compile(r"""name\s*=\s*["']([A-Za-z0-9_\-]{2,80})["']""")
NAME_POS = re.compile(r"""\s*["']([A-Za-z0-9_\-]{2,80})["']""")
DESC = re.compile(r"""desc\s*=\s*["']([^"']{0,160})["']""")


def _norm(raw):
    """把用户给的路径收敛成绝对路径。不要求存在（存在性另判）。"""
    text = str(raw or '').strip().strip('"')
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve(strict=False)
    except (OSError, RuntimeError):
        return Path(text).absolute()


def _inside(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _looks_local(url):
    """本机服务（Ollama / LM Studio）允许不带 key。"""
    try:
        host = urllib.parse.urlsplit(url).hostname or ''
    except ValueError:
        return False
    return host in ('127.0.0.1', 'localhost', '::1', '0.0.0.0')


def read_meta(folder):
    """插件的 metadata.yaml 里取个人话的名字。

    display_name 才是给人看的（"MiniMax 多模态工具"），目录名只是 astrbot_plugin_xxx。
    取不到就返回空，别硬编。
    """
    path = Path(folder) / 'metadata.yaml'
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return {}
    try:
        import yaml
        data = yaml.safe_load(text)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()
                    if isinstance(v, (str, int, float)) and str(v).strip()}
    except Exception:
        pass
    # 没有 yaml 就退一步：只认行首的 key: value，多行块状写法会读成空，不影响用
    found = {}
    for line in text.splitlines():
        if not line or line[0] in ' \t#-':
            continue
        key, _, value = line.partition(':')
        key, value = key.strip(), value.strip().strip('"\'')
        if key in ('display_name', 'short_desc', 'desc', 'name') and value:
            found[key] = value
    return found


def plugin_label(folder):
    """(给人看的名字, 一句说明)。读不到就回空串。"""
    meta = read_meta(folder)
    title = meta.get('display_name') or ''
    desc = meta.get('short_desc') or meta.get('desc') or ''
    return title.strip(), desc.strip()[:160]


def detect_entry(folder):
    """从目录里认入口脚本。按常见名先来，再退到第一个 .py。"""
    base = Path(folder)
    for name in ENTRY_NAMES:
        candidate = base / name
        if candidate.is_file():
            return str(candidate)
    try:
        pys = [p for p in sorted(base.glob('*.py')) if not p.name.startswith('_')]
        if pys:
            return str(pys[0])
        others = []
        for pattern in ('*.bat', '*.cmd', '*.exe', '*.js'):
            others.extend(sorted(base.glob(pattern)))
        if others:
            return str(others[0])
    except OSError:
        pass
    return ''


def scan_plugin_tools(folder):
    """扫插件目录里的 llm_tool 声明，返回 [{name, desc, file}]。"""
    base = Path(folder)
    found, seen = [], set()
    try:
        files = [p for p in base.rglob('*.py') if '__pycache__' not in p.parts]
    except OSError:
        return found
    for path in files[:80]:
        try:
            source = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for match in CALL.finditer(source):
            window = source[match.end():match.end() + 600]
            named = NAME_EQ.search(window) or NAME_POS.match(window)
            if not named:
                continue
            name = named.group(1)
            if name in seen:
                continue
            seen.add(name)
            desc = DESC.search(window)
            found.append({'name': name, 'desc': desc.group(1) if desc else '',
                          'file': path.name})
    return found[:80]


def decorate(rows, bindings, probes, builtin):
    """把 catalog 的每行算成四态。binding 优先，内置扫描兜底。

    bound   有指向且最近一次检测 ok，或者 tools/ 里有内置包
    pending 有指向，还没检测过
    broken  有指向，最近一次检测有问题
    unbound 没指向，也没内置包（含"配了但检测无内容"）
    """
    labels = {'ok': 'bound', 'broken': 'broken', 'empty': 'unbound'}
    for item in rows:
        key = item.get('id')
        binding = bindings.get(key)
        probe = probes.get(key)
        item['binding'] = _public_binding(binding)
        item['probe'] = _public_probe(probe)
        item['probe_status'] = ''
        item['pointer'] = ''

        if binding:
            mode = binding['mode']
            # 手写流程没有文件，就不硬造一个"指向"
            item['pointer'] = binding['entry'] or binding['ref'] or ''
            # 指向改过之后，老检测结果就不作数了
            fresh = probe and probe['created_at'] >= binding['updated_at']
            if fresh:
                item['state'] = labels.get(probe['status'], 'unbound')
                item['probe_status'] = probe['status']
                item['detail'] = _detail(binding, probe)
            else:
                item['state'] = 'pending'
                item['detail'] = f'{_mode_name(mode)} · 已指向，待检测'
        elif key in builtin or ('gen_' + str(key)) in builtin:
            # 2026-12-15：plugin 自带包目录名是 gen_comment / gen_video，catalog 的 id 是
            # comment / video，以前直接查 builtin[key] 匹配不上，没有手工绑定时会误报 unbound。
            hit = builtin.get(key) or builtin.get('gen_' + str(key))
            item['state'] = 'bound'
            item['detail'] = f'{hit[0]} · {hit[1]}'
        else:
            item['state'] = 'unbound'
    return rows


def _mode_name(mode):
    return {'manual': '手写流程', 'plugin': '本地插件', 'toolkit': '路径工具包',
            'api': 'API 注入'}.get(mode, mode)


def tool_score(folder):
    """像不像一个能用的工具。分数只用来排序和建议，不当硬门槛以外的东西。"""
    base = Path(folder)
    score, marks = 0, []
    if detect_entry(base):
        score += 4
        marks.append('有入口')
    for name in ('README.md', 'readme.md', 'Readme.md', 'README.txt'):
        if (base / name).is_file():
            score += 2
            marks.append('README')
            break
    for name in ('requirements.txt', 'pyproject.toml', 'setup.py', 'package.json', 'package.yaml'):
        if (base / name).is_file():
            score += 2
            marks.append(name)
            break
    try:
        if any(base.glob('*.py')):
            score += 1
            marks.append('.py')
    except OSError:
        pass
    return score, marks


def public_fix(row):
    """一条修复记录给前端看的样子。"""
    def load(key, fallback):
        try:
            value = json.loads(row.get(key) or fallback)
        except (TypeError, ValueError):
            return [] if fallback == '[]' else ''
        return value
    return {'id': row['id'], 'action_id': row['action_id'], 'mode': row['mode'],
            'ref': row['ref'], 'diagnosis': row['diagnosis'],
            'patches': load('patches', '[]'), 'dropped': load('dropped', '[]'),
            'files': load('files', '[]'), 'backups': load('backups', '[]'),
            'reload': row['reload'], 'status': row['status'],
            'created_at': row['created_at']}


def public_api(row):
    """API 配置给前端看的样子。key 永远不出门，只给前缀和长度提示。"""
    if not row:
        return None
    key = row.get('api_key') or ''
    if len(key) >= 12:
        hint = key[:4] + '…' + key[-4:]
    else:
        hint = '已保存' if key else ''
    return {'source': row['source'], 'provider_id': row['provider_id'],
            'base_url': row['base_url'], 'model': row['model'],
            'api_type': row['api_type'], 'has_key': bool(key), 'key_hint': hint}


def _detail(binding, probe):
    """只说"哪种接法 + 检测结论"。路径交给 pointer，别在卡片上说两遍。"""
    head = _mode_name(binding['mode'])
    status = {
        'ok': '检测通过',
        'broken': '检测未通过',
        'empty': '检测无产出',
    }.get((probe or {}).get('status'), '')
    return ' · '.join(part for part in (head, status) if part)


def _public_binding(binding):
    if not binding:
        return None
    try:
        tools = json.loads(binding.get('tools') or '[]')
    except (TypeError, ValueError):
        tools = []
    return {'mode': binding['mode'], 'mode_name': _mode_name(binding['mode']),
            'ref': binding['ref'], 'entry': binding['entry'],
            'label': binding['label'], 'flow': binding['flow'],
            'tools': tools if isinstance(tools, list) else [],
            'updated_at': binding['updated_at']}


def _public_probe(probe):
    if not probe:
        return None
    return {'status': probe['status'], 'command': probe['command'],
            'exit_code': probe['exit_code'], 'elapsed_ms': probe['elapsed_ms'],
            'verdict': probe['verdict'], 'advice': probe['advice'],
            'provider': probe['provider'], 'created_at': probe['created_at'],
            'strategy': probe.get('strategy') or '',
            'stdout': (probe['stdout'] or '')[:600],
            'stderr': (probe['stderr'] or '')[:600]}


class Binder:
    """绑定表的读写 + 路径白名单。core 只拿它算状态，prober 拿它取现场。"""

    def __init__(self, store, plugin_dir=None, clock=None):
        self.store = store
        self.plugin_dir = Path(plugin_dir or Path(__file__).resolve().parent).resolve()
        self.tools_dir = self.plugin_dir / 'tools'
        self.plugins_root = self.plugin_dir.parent
        self.clock = clock or (lambda: int(time.time() * 1000))

    # ---- 白名单 ----------------------------------------------------------
    def extra_roots(self):
        with self.store.read() as db:
            row = db.execute('SELECT value FROM metadata WHERE key=?', (ROOTS_KEY,)).fetchone()
        if not row:
            return list(DEFAULT_ROOTS)
        try:
            raw = json.loads(row['value'])
        except (TypeError, ValueError):
            return list(DEFAULT_ROOTS)
        items = [str(x) for x in raw if isinstance(x, str) and x.strip()] if isinstance(raw, list) else []
        return (items + ['', ''])[:MAX_ROOTS]

    def set_extra_roots(self, roots):
        clean = []
        for raw in list(roots or [])[:MAX_ROOTS]:
            path = _norm(raw)
            if path is None:
                clean.append('')
                continue
            if not path.is_dir():
                raise LifeError('BAD_ROOT', f'不是存在的文件夹：{raw}')
            clean.append(str(path))
        clean = (clean + ['', ''])[:MAX_ROOTS]
        with self.store.transaction() as db:
            db.execute("INSERT INTO metadata(key,value) VALUES(?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (ROOTS_KEY, json.dumps(clean, ensure_ascii=False)))
        return clean

    def roots(self):
        """工具的允许范围：插件自带 tools/ 固定，另两个由管理员自填。"""
        out = [str(self.tools_dir)]
        out.extend(str(_norm(r)) for r in self.extra_roots() if r)
        return out

    def plugin_roots(self):
        return [str(self.plugins_root)]

    # ---- 读 --------------------------------------------------------------
    def all(self):
        with self.store.read() as db:
            return {row['action_id']: dict(row)
                    for row in db.execute('SELECT * FROM capability_binding')}

    def get(self, action_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM capability_binding WHERE action_id=?',
                             (str(action_id),)).fetchone()
        return dict(row) if row else None

    def latest_probe(self, action_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM capability_probe WHERE action_id=? '
                             'ORDER BY created_at DESC LIMIT 1', (str(action_id),)).fetchone()
        return dict(row) if row else None

    def probes(self, action_id, limit=8):
        with self.store.read() as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM capability_probe WHERE action_id=? ORDER BY created_at DESC LIMIT ?',
                (str(action_id), int(limit)))]

    # ---- 写 --------------------------------------------------------------
    def save(self, action_id, mode, ref='', flow='', label='', tools=None, api=None):
        action_id = str(action_id or '').strip()
        if not action_id:
            raise LifeError('BAD_ACTION', '缺少能力编号')
        if mode not in MODES:
            raise LifeError('BAD_MODE',
                            '接入方式只能是手写流程 / 本地插件 / 路径工具包 / API 注入')

        api_row = None
        if mode == 'manual':
            body = str(flow or '').strip()
            if not body:
                raise LifeError('EMPTY_FLOW',
                                '手写流程不能是空的——写清第一步做什么、命令在哪、怎么算成功')
            if len(body) > MAX_FLOW:
                raise LifeError('FLOW_TOO_LONG', f'手写流程最多 {MAX_FLOW} 字')
            target, entry, picked = '', '', []
            label = (str(label or '').strip() or '手写流程')[:120]
        elif mode == 'api':
            api_row, target, entry, picked, label = self._resolve_api(action_id, api, label)
        else:
            target = self.check_ref(mode, ref)
            path = Path(target)
            # 工具包不一定有入口脚本：没有就让 AI 自己去目录里找，别拦在这一步
            entry = detect_entry(path) if mode == 'toolkit' else ''
            picked = [str(x)[:120] for x in (tools or []) if str(x).strip()][:60]
            label = (str(label or '').strip() or path.name)[:120]

        stamp = self.clock()
        with self.store.transaction() as db:
            db.execute(
                'INSERT INTO capability_binding(action_id,mode,ref,entry,label,flow,tools,updated_at) '
                'VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(action_id) DO UPDATE SET '
                'mode=excluded.mode,ref=excluded.ref,entry=excluded.entry,label=excluded.label,'
                'flow=excluded.flow,tools=excluded.tools,updated_at=excluded.updated_at',
                (action_id, mode, target, entry, label, str(flow or '').strip(),
                 json.dumps(picked, ensure_ascii=False), stamp))
            if api_row is None:
                db.execute('DELETE FROM capability_api WHERE action_id=?', (action_id,))
            else:
                db.execute(
                    'INSERT INTO capability_api(action_id,source,provider_id,base_url,api_key,'
                    'model,api_type,extra,updated_at) VALUES(?,?,?,?,?,?,?,?,?) '
                    'ON CONFLICT(action_id) DO UPDATE SET source=excluded.source,'
                    'provider_id=excluded.provider_id,base_url=excluded.base_url,'
                    'api_key=excluded.api_key,model=excluded.model,api_type=excluded.api_type,'
                    'extra=excluded.extra,updated_at=excluded.updated_at',
                    (action_id, api_row['source'], api_row['provider_id'], api_row['base_url'],
                     api_row['api_key'], api_row['model'], api_row['api_type'],
                     json.dumps(api_row.get('extra') or {}, ensure_ascii=False), stamp))
            # 审计只记形式，绝不记 key
            db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) '
                       "VALUES('capability.bind',?,'admin',?,?)",
                       (action_id, json.dumps({'mode': mode, 'ref': target, 'entry': entry,
                                               'api': (api_row or {}).get('source', '')},
                                              ensure_ascii=False), stamp))
        return self.get(action_id)

    def _resolve_api(self, action_id, api, label):
        api = dict(api or {})
        source = str(api.get('source') or 'astrbot').strip()
        if source not in ('astrbot', 'custom'):
            raise LifeError('BAD_API_SOURCE', 'API 来源只能是「AstrBot 已配置」或「自己填」')
        model = str(api.get('model') or '').strip()[:120]

        if source == 'astrbot':
            provider_id = str(api.get('provider_id') or '').strip()
            if not provider_id:
                raise LifeError('NO_PROVIDER_ID', '要先选一个 AstrBot 里已经配好的提供商')
            title = (str(label or '').strip()
                     or str(api.get('provider_label') or '').strip()
                     or model or provider_id)
            row = {'source': source, 'provider_id': provider_id, 'base_url': '',
                   'api_key': '', 'model': model, 'api_type': 'openai', 'extra': {}}
            return row, f'provider:{provider_id}', '', [], title[:120]

        base_url = str(api.get('base_url') or '').strip().rstrip('/')
        if not base_url.lower().startswith(('http://', 'https://')):
            raise LifeError('BAD_URL', '地址要以 http:// 或 https:// 开头')
        api_type = str(api.get('api_type') or 'openai').strip().lower()
        if api_type not in API_TYPES:
            raise LifeError('BAD_API_TYPE', '目前只支持 openai 兼容协议（/v1/chat/completions）')
        api_key = str(api.get('api_key') or '').strip()
        if not api_key:
            # 编辑时留空＝不改 key，别把已存的那把冲掉
            old = self.api_config(action_id)
            api_key = (old or {}).get('api_key', '')
        if not api_key and not _looks_local(base_url):
            raise LifeError('NO_KEY', '这个地址多半要 key；要是本机服务（Ollama 之类）key 可以留空')
        title = str(label or '').strip() or model or base_url
        row = {'source': source, 'provider_id': '', 'base_url': base_url,
               'api_key': api_key, 'model': model, 'api_type': api_type, 'extra': {}}
        return row, base_url, '', [], title[:120]

    def api_config(self, action_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM capability_api WHERE action_id=?',
                             (str(action_id),)).fetchone()
        return dict(row) if row else None

    def update_api_config(self, action_id, **fields):
        """只改明确允许的那几项。key 不在这儿改（走 save 那条路，留空＝不变）。"""
        allowed = {'base_url', 'model', 'api_type', 'provider_id'}
        updates = {key: value for key, value in fields.items()
                   if key in allowed and value is not None}
        if not updates:
            return self.api_config(action_id)
        columns = ', '.join(f'{key}=?' for key in updates)
        with self.store.transaction() as db:
            db.execute(f'UPDATE capability_api SET {columns}, updated_at=? WHERE action_id=?',
                       (*updates.values(), self.clock(), str(action_id)))
        return self.api_config(action_id)

    def api_map(self):
        with self.store.read() as db:
            return {row['action_id']: dict(row) for row in db.execute('SELECT * FROM capability_api')}

    def clear(self, action_id):
        with self.store.transaction() as db:
            row = db.execute('SELECT 1 FROM capability_binding WHERE action_id=?',
                             (str(action_id),)).fetchone()
            if not row:
                raise LifeError('NO_BINDING', '这个能力还没有指向')
            db.execute('DELETE FROM capability_binding WHERE action_id=?', (str(action_id),))
            db.execute('DELETE FROM capability_api WHERE action_id=?', (str(action_id),))
            db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) '
                       "VALUES('capability.unbind',?,'admin','{}',?)",
                       (str(action_id), self.clock()))
        return {'cleared': str(action_id)}

    # ---- 指错了怎么办：往子目录里找，或者往上找 ---------------------------
    def suggest_dir(self, folder):
        """大目录里躺着小工具时，替用户认出来。只推"有入口"的。"""
        base = _norm(folder)
        if base is None or not base.is_dir():
            return []
        out = []
        for child in self._subdirs(base):
            score, marks = tool_score(child['path'])
            if score < 4:  # 没有入口的不推，推了也是让他白跑一趟
                continue
            out.append({'path': child['path'], 'name': child['name'],
                        'title': child.get('title') or '', 'score': score,
                        'marks': marks, 'level': 'child'})
        out.sort(key=lambda item: (-item['score'], item['name']))
        return out[:6]

    def suggest_up(self, folder, levels=3):
        """指着的这层是坏的，往上翻：父目录自己、或者父目录下的兄弟目录。"""
        target = _norm(folder)
        if target is None:
            raise LifeError('NO_REF', '缺少目录')
        allowed = [Path(r).resolve() for r in self.roots() + self.plugin_roots()]
        root_keys = {str(p) for p in allowed}
        out, current = [], target
        for _ in range(max(1, min(int(levels or 3), 5))):
            parent = current.parent
            if parent == current:
                break
            current = parent
            if not any(_inside(current, root) for root in allowed):
                break
            score, marks = tool_score(current)
            # 白名单根目录本身太宽，指过去等于没指
            if score >= 4 and str(current) not in root_keys:
                out.append({'path': str(current), 'name': current.name, 'title': '',
                            'score': score, 'marks': marks, 'level': 'self'})
            for item in self.suggest_dir(current):
                if item['path'] != str(target):
                    out.append(item)
            if len(out) >= 8:
                break
        return out[:8]

    # ---- AI 修复的账本 ---------------------------------------------------
    def save_fix(self, action_id, mode, ref, diagnosis, plan, applied, result):
        """一条修复记录。改了什么、改前改后、备份在哪，全存下来。"""
        stamp = self.clock()
        fid = uuid.uuid4().hex
        patches = [{'file': p['file'], 'before': p.get('before', ''),
                    'after': p.get('after', '')} for p in (plan.get('patches') or [])]
        files = [item.get('file') for item in (applied or []) if item.get('file')]
        with self.store.transaction() as db:
            db.execute(
                'INSERT INTO capability_fix(id,action_id,mode,ref,diagnosis,patches,dropped,'
                'files,backups,reload,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (fid, str(action_id), str(mode or ''), str(ref or '')[:500],
                 str(diagnosis or '')[:800],
                 json.dumps(patches, ensure_ascii=False),
                 json.dumps([str(x)[:200] for x in (plan.get('dropped') or [])], ensure_ascii=False),
                 json.dumps(files, ensure_ascii=False),
                 json.dumps([str(x)[:500] for x in (result.get('backup') or [])], ensure_ascii=False),
                 str(result.get('reload') or '')[:200], str(result.get('status') or 'applied'),
                 stamp))
            db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) '
                       "VALUES('capability.fix',?,'admin',?,?)",
                       (str(action_id), json.dumps({'files': files, 'status': result.get('status')},
                                                   ensure_ascii=False), stamp))
        return self.fix(fid)

    def fix(self, fix_id):
        with self.store.read() as db:
            row = db.execute('SELECT * FROM capability_fix WHERE id=?', (str(fix_id),)).fetchone()
        return public_fix(dict(row)) if row else None

    def fixes(self, action_id, limit=20):
        with self.store.read() as db:
            return [public_fix(dict(row)) for row in db.execute(
                'SELECT * FROM capability_fix WHERE action_id=? ORDER BY created_at DESC LIMIT ?',
                (str(action_id), int(limit)))]

    def all_fixes(self, limit=50):
        with self.store.read() as db:
            return [public_fix(dict(row)) for row in db.execute(
                'SELECT * FROM capability_fix ORDER BY created_at DESC LIMIT ?', (int(limit),))]

    def save_probe(self, action_id, result):
        stamp = self.clock()
        pid = uuid.uuid4().hex
        with self.store.transaction() as db:
            db.execute(
                'INSERT INTO capability_probe(id,action_id,mode,ref,status,command,exit_code,'
                'elapsed_ms,stdout,stderr,verdict,advice,provider,strategy,created_at) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (pid, str(action_id), str(result.get('mode', '')),
                 str(result.get('ref', ''))[:500], str(result.get('status', 'broken')),
                 str(result.get('command', ''))[:500], result.get('exit_code'),
                 int(result.get('elapsed_ms') or 0),
                 str(result.get('stdout', ''))[:4000], str(result.get('stderr', ''))[:4000],
                 str(result.get('verdict', ''))[:600], str(result.get('advice', ''))[:800],
                 str(result.get('provider', ''))[:120],
                 str(result.get('strategy', ''))[:20], stamp))
        return self.latest_probe(action_id)

    # ---- 路径校验与浏览 ---------------------------------------------------
    def check_ref(self, mode, ref):
        path = _norm(ref)
        if path is None:
            raise LifeError('NO_REF', '要先选一个文件夹')
        if not path.is_dir():
            raise LifeError('NO_REF', f'文件夹不存在：{ref}')
        roots = self.plugin_roots() if mode == 'plugin' else self.roots()
        allowed = [Path(r).resolve() for r in roots]
        if not any(_inside(path, root) for root in allowed):
            raise LifeError('REF_DENIED',
                            '这个位置不在允许范围：' + ' ｜ '.join(str(r) for r in allowed))
        return str(path)

    def check_root(self, ref):
        """扫描入口用：不挑模式，白名单里任意一个根下面都行。"""
        path = _norm(ref)
        if path is None:
            raise LifeError('NO_REF', '要先选一个目录')
        if not path.is_dir():
            raise LifeError('NO_REF', f'目录不存在：{ref}')
        allowed = [Path(r).resolve() for r in self.roots() + self.plugin_roots()]
        if not any(_inside(path, root) for root in allowed):
            raise LifeError('REF_DENIED', '这个位置不在允许范围：' + ' ｜ '.join(str(r) for r in allowed))
        return str(path)

    def list_dir(self, mode, ref=''):
        """列子目录，供页面下钻选择。只列白名单内的东西。"""
        if mode == 'plugin':
            roots = [Path(r) for r in self.plugin_roots()]
        else:
            roots = [Path(r) for r in self.roots()]
        roots = [r for r in roots if r.is_dir()]

        if not roots:
            return {'path': '', 'parent': '', 'roots': [], 'dirs': []}

        target = _norm(ref)
        if target is None:
            dirs = []
            for root in roots:
                for item in self._subdirs(root):
                    if all(x['path'] != item['path'] for x in dirs):
                        dirs.append(item)
            return {'path': '', 'parent': '', 'roots': [str(r) for r in roots], 'dirs': dirs}

        if not any(_inside(target, root) for root in roots):
            raise LifeError('REF_DENIED', '这个位置不在允许范围')
        if not target.is_dir():
            raise LifeError('NO_DIR', '文件夹不存在')

        parent = '' if any(_inside_path_eq(target, root) for root in roots) else str(target.parent)
        title, desc = plugin_label(target)
        return {'path': str(target), 'parent': parent,
                'title': title, 'desc': desc,
                'roots': [str(r) for r in roots],
                'entry': detect_entry(target),
                'tools': scan_plugin_tools(target) if mode == 'plugin' else [],
                'dirs': self._subdirs(target)}

    def _subdirs(self, folder):
        out = []
        try:
            children = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return out
        for child in children:
            if child.name.startswith(('.', '_', '-')):
                continue
            if not child.is_dir():
                continue
            is_plugin = (child / 'metadata.yaml').is_file() or (child / 'main.py').is_file()
            title, desc = plugin_label(child) if is_plugin else ('', '')
            out.append({'path': str(child), 'name': child.name,
                        'title': title, 'desc': desc,
                        'has_entry': bool(detect_entry(child)),
                        'is_plugin': is_plugin})
        return out[:300]


def _inside_path_eq(path, root):
    return path == root


# 对外序列化用这两个，api 层直接拿，别去碰带下划线的私名
public_binding = _public_binding
public_probe = _public_probe
