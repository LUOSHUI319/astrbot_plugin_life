"""Local life state. No content inference, network access, or tool implementations."""
from dataclasses import asdict
from pathlib import Path
from datetime import datetime, timedelta, time as daytime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import hashlib
import json
import re
import time
import uuid

from . import attention
from .domain import ADMIN, BOT, SYSTEM, Autonomy, LifeError, NAMES, canonical, local_day, text, valid_day


# 能力是否接入，靠扫目录判断，不写死。
# tools/<能力id>/ 下有入口文件就算接上（tools/search → catalog 里的 search）。
# 数据库里 state 有 CHECK 约束只管写入，读出来再改写不受限，所以不动表结构。
TOOLS_DIR = Path(__file__).resolve().parent / 'tools'
ENTRY_NAMES = ('search.py', 'cli.py', '__main__.py', 'main.py')

# 内置的 15 个能力。seed() 用 INSERT OR IGNORE 保证它们在，
# 所以它们删不掉——删了下次启动也会被补回来。自建的能力才可以删。
BUILTIN_ACTIONS = ('search', 'video', 'short', 'draw', 'sing', 'game', 'comment',
                   'think', 'listen', 'speech', 'vision', 'mcp', 'browser', 'media', 'package')


def scan_tools():
    """扫一遍 tools/，返回 {能力id: (来源标签, 入口文件)}。扫不到就是没接入。"""
    found = {}
    if not TOOLS_DIR.is_dir():
        return found
    for entry in sorted(TOOLS_DIR.iterdir()):
        if not entry.is_dir() or entry.name.startswith(('.', '_')):
            continue
        for name in ENTRY_NAMES:
            candidate = entry / name
            if candidate.is_file():
                found[entry.name] = ('内置工具包', str(candidate))
                break
    return found


_MEDIA_MARK = re.compile(r'\{\{\s*\d+(?:\s*[,，]\s*\d+)*\s*\}\}')


def plain_text(value):
    """手札正文里的 {{n}} 是给页面摆附件用的标记，同步给别人（从绫）时摘掉。"""
    return _MEDIA_MARK.sub('', str(value or '')).strip()


def uid():
    return uuid.uuid4().hex


def digest(value):
    try:
        return hashlib.sha256(canonical(value).encode()).hexdigest()
    except (TypeError, ValueError):
        raise LifeError('INVALID_JSON', '内容必须是有限数值、文本或有效 JSON 结构')


class LifeCore:
    def __init__(self, store, clock=None):
        self.store = store
        self.clock = clock or (lambda: int(time.time() * 1000))
        # 正在检测的能力（页面轮询 state 时拿这个显示进度），以及绑定版本号
        self.stages = {}
        self.stage_errors = {}
        self.binding_rev = 0
        self.seed()

    def seed(self):
        # 搜索 = 搜 + 读，一个动作。原来分成"读文章""搜索"两项，是重复的。
        actions = [('search', '搜索', 0, 1, 600), ('video', '看视频', 0, 2, 900),
                   ('short', '刷短视频', 0, 1, 300),
                   ('draw', '画画', 0, 3, 900), ('sing', '唱歌', 0, 3, 600),
                   ('game', '玩游戏', 0, 2, 600), ('comment', '发评论', 2, 1, 120),
                   ('think', '模型思考', 0, 0, 60), ('listen', '听音乐', 0, 1, 300),
                   ('speech', '语音合成', 0, 1, 60), ('vision', '视觉理解', 0, 1, 60),
                   ('mcp', 'MCP 服务', 2, 1, 60), ('browser', '浏览器操作', 2, 1, 60),
                   ('media', '媒体处理', 1, 1, 120), ('package', '配套包能力', 2, 1, 60)]
        themes = [('badminton', '羽毛球'), ('go', '围棋'), ('finance', '财报'),
                  ('exhibition', '展讯'), ('pets', '萌宠'), ('novel', '小说'),
                  ('music', '音乐'), ('city', '城市散步'), ('cooking', '料理'),
                  ('science', '科普'), ('painting', '绘画'), ('space', '宇宙')]
        with self.store.transaction() as db:
            db.execute('INSERT OR IGNORE INTO profile(id,life_id,tier) VALUES(1,?,0)', (uid(),))
            db.executemany('INSERT OR IGNORE INTO catalog(id,name,tool_ref,risk,points,seconds) VALUES(?,?,?,?,?,?)',
                           [(i, n, '工具层＋' + n, r, p, s) for i, n, r, p, s in actions])
            db.executemany('INSERT OR IGNORE INTO topics(id,name) VALUES(?,?)', themes)
            db.executemany('INSERT OR IGNORE INTO topic_actions VALUES(?,?)',
                           [(i, a) for i, _ in themes for a in ('search', 'video', 'short')])
            # 合并迁移：老库里"读文章"并进"搜索"，历史活动跟着改，不留半截
            if db.execute("SELECT 1 FROM catalog WHERE id='read'").fetchone():
                db.execute('INSERT OR IGNORE INTO topic_actions(topic_id,action_id) '
                           "SELECT topic_id,'search' FROM topic_actions WHERE action_id='read'")
                db.execute("DELETE FROM topic_actions WHERE action_id='read'")
                if db.execute("SELECT 1 FROM catalog WHERE id='search'").fetchone():
                    db.execute("UPDATE activities SET action_id='search' WHERE action_id='read'")
                    db.execute("DELETE FROM catalog WHERE id='read'")
            # 合并后单次动作更长了，预留时间跟着抬
            db.execute("UPDATE catalog SET seconds=600 WHERE id='search' AND seconds<600")

    def _decorate_catalog(self, rows, db=None):
        """标出每个能力现在是四态里的哪一种，以及它指向哪儿。

        判断顺序：手动登记的指向 > 内置 tools/ 扫描。
        指向改过之后，比它旧的检测结果不作数（会退回"已指向·待检测"）。
        """
        from .bindings import decorate, public_api
        bindings, probes, apis = {}, {}, {}
        if db is not None:
            bindings = {row['action_id']: dict(row)
                        for row in db.execute('SELECT * FROM capability_binding')}
            for row in db.execute('SELECT * FROM capability_probe ORDER BY created_at DESC'):
                probes.setdefault(row['action_id'], dict(row))
            apis = {row['action_id']: dict(row)
                    for row in db.execute('SELECT * FROM capability_api')}
        decorate(rows, bindings, probes, scan_tools())
        stages = getattr(self, 'stages', None) or {}
        errors = getattr(self, 'stage_errors', None) or {}
        for item in rows:
            item['builtin'] = item.get('id') in BUILTIN_ACTIONS
            item['probing'] = stages.get(item.get('id'), '')
            item['probe_error'] = errors.get(item.get('id'), '')
            api = apis.get(item.get('id'))
            if api and item.get('binding'):
                item['binding']['api'] = public_api(api)
        return rows

    def action_name(self, action_id):
        with self.store.read() as db:
            row = db.execute('SELECT name FROM catalog WHERE id=?', (str(action_id),)).fetchone()
        return row['name'] if row else str(action_id)

    def binder(self):
        """绑定表 + 路径白名单的唯一入口。检测和接口都从这儿拿。"""
        if getattr(self, '_binder', None) is None:
            from .bindings import Binder
            self._binder = Binder(self.store)
        return self._binder

    def touch_bindings(self):
        """指向一改，缓存和工具集都得重来。"""
        self.binding_rev = getattr(self, 'binding_rev', 0) + 1
        self._binder = None
        return self.binding_rev

    @staticmethod
    def _profile(db):
        profile=dict(db.execute('SELECT * FROM profile WHERE id=1').fetchone())
        row=db.execute("SELECT value FROM metadata WHERE key='solo_guidance'").fetchone()
        profile['solo_guidance']=row[0] if row and row[0] in ('A','B','C') else 'C'
        # 档位机制已移除（2026-12）：运行期固定按最高自治跑。
        # profile.tier 这一列保留，只为兼容旧库和迁移脚本；读出来立刻覆盖，
        # 于是所有 `p['tier'] < N` 的判断自动全部通过，不必逐处删。
        # 真正管住它的仍然是额度、安静时段、风险边界那几道闸。
        profile['tier'] = 5
        return profile

    def profile(self):
        with self.store.read() as db:
            p = self._profile(db)
        p['autonomy'] = asdict(Autonomy.for_tier(p['tier']))
        p['tier_name'] = '完全模式'
        p['wake_spec'] = json.loads(p['wake_spec'])
        return p

    def _audit(self, db, event, entity, actor, payload):
        db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) VALUES(?,?,?,?,?)',
                   (event, entity, actor.role, canonical(payload), self.clock()))

    def _op(self, db, op_id, body, action):
        text(op_id, '操作编号', 100)
        h = digest(body)
        previous = db.execute('SELECT * FROM operations WHERE id=?', (op_id,)).fetchone()
        if previous:
            if previous['hash'] != h:
                raise LifeError('IDEMPOTENCY_CONFLICT', '同一操作编号不能用于不同内容', 409)
            return json.loads(previous['result'])
        result = action()
        db.execute('INSERT INTO operations VALUES(?,?,?)', (op_id, h, canonical(result)))
        return result

    def configure(self, actor, patch, expected_revision, op_id, *, preview=False):
        if actor != ADMIN:
            raise LifeError('FORBIDDEN', '只有管理员可以修改运行配置', 403)
        allowed = {'tier', 'enabled', 'timezone', 'form', 'quiet_start', 'quiet_end',
                   'max_cost', 'max_seconds', 'max_calls', 'max_wakes', 'wake_mode', 'wake_spec',
                   'awake_minutes', 'min_online_minutes','solo_guidance','runtime'}
        if not isinstance(patch, dict) or not patch or set(patch) - allowed:
            raise LifeError('INVALID_CONFIG', '未知或空配置')
        if getattr(self, 'dev_paused', False) and patch.get('enabled'):
            raise LifeError('DEV_PAUSED', '隔离开发版未开放此操作', 403)
        with self.store.transaction() as db:
            def apply():
                current = self._profile(db)
                if current['revision'] != expected_revision:
                    raise LifeError('REVISION_CONFLICT', '配置已变化，请刷新', 409)
                p = {**current, **patch}
                if p['awake_minutes']==0:
                    p['min_online_minutes']=0
                Autonomy.for_tier(p['tier'])
                if type(p['enabled']) not in (int, bool) or p['enabled'] not in (0, 1):
                    raise LifeError('INVALID_CONFIG', '启用状态无效')
                for key in ('max_cost', 'max_seconds', 'max_calls', 'max_wakes'):
                    if type(p[key]) is not int or not 0 <= p[key] <= 1000000:
                        raise LifeError('INVALID_CONFIG', '预算必须是非负整数，最大 1000000')
                # 醒着待多久：0 表示老样子，办完就收；上限 4 小时，再多就不像"待一会儿"了
                if type(p['awake_minutes']) is not int or not 0 <= p['awake_minutes'] <= 240:
                    raise LifeError('INVALID_CONFIG', '在线时长需为 0–240 分钟')
                if type(p['min_online_minutes']) is not int or not 0 <= p['min_online_minutes'] <= 240:
                    raise LifeError('INVALID_CONFIG', '最短在线需为 0–240 分钟')
                if p['min_online_minutes'] > p['awake_minutes']:
                    raise LifeError('INVALID_CONFIG', '最短在线不能超过在线时长')
                try:
                    ZoneInfo(p['timezone'])
                    for k in ('quiet_start', 'quiet_end'):
                        if daytime.fromisoformat(p[k]).strftime('%H:%M') != p[k]: raise ValueError()
                except (ZoneInfoNotFoundError, ValueError, TypeError):
                    raise LifeError('INVALID_CONFIG', '时区或安静时段格式无效')
                if p['form'] not in ('phone', 'cpu_pc', 'gpu_pc'):
                    raise LifeError('INVALID_CONFIG', '运行形态无效')
                if 'wake_spec' in patch and not isinstance(patch['wake_spec'], dict):
                    raise LifeError('INVALID_CONFIG', '唤醒参数必须是 JSON 对象')
                spec = p['wake_spec'] if isinstance(p['wake_spec'], dict) else json.loads(p['wake_spec'])
                mode = p['wake_mode']
                if mode == 'fixed':
                    values = spec.get('times')
                    try:
                        if not isinstance(values, list) or not 1 <= len(values) <= 12: raise ValueError()
                        for v in values:
                            if daytime.fromisoformat(v).strftime('%H:%M') != v: raise ValueError()
                    except (ValueError, TypeError):
                        raise LifeError('INVALID_CONFIG', '固定唤醒需 1–12 个 HH:MM 时间')
                elif mode == 'interval':
                    if type(spec.get('minutes')) is not int or not 1 <= spec['minutes'] <= 1440:
                        raise LifeError('INVALID_CONFIG', '间隔需 1–1440 分钟')
                elif mode == 'random':
                    if type(spec.get('count')) is not int or not 1 <= spec['count'] <= 144 or type(spec.get('gap',5)) is not int:
                        raise LifeError('INVALID_CONFIG', '随机次数应为 1–144，间隔为整数')
                elif mode!='off':
                    raise LifeError('INVALID_CONFIG', '唤醒方式无效')
                from .planning import plan
                if preview or (set(patch)&{'wake_spec','wake_mode','quiet_start','quiet_end','timezone'}):
                    forecast=plan(dict(p,wake_spec=spec),self.clock())
                    if preview:return {'windows':forecast,'timezone':p['timezone']}
                changes = dict(patch)
                if 'runtime' in changes:
                    overrides=changes.pop('runtime')
                    if not isinstance(overrides,dict) or set(overrides)-{'heartbeat','heartbeat_interval','owner_umo','use_congling','solo_tools','solo_search','solo_tool_allow','solo_prompt','solo_activity_hints','solo_show_activity_hints','fs_block_c','fs_allow','fs_deny','fs_rules'}:
                        raise LifeError('INVALID_CONFIG','运行参数无效')
                    names = overrides.get('solo_tool_allow','')
                    if not isinstance(names,str) or len(names)>1024 or any(ord(x)<32 for x in names):
                        raise LifeError('INVALID_CONFIG','工具编号请填单行文本，最多 1024 字符')
                    for name in ('heartbeat','use_congling','solo_tools','solo_search','solo_show_activity_hints','fs_block_c'):
                        if name in overrides and type(overrides[name])!=bool:raise LifeError('INVALID_CONFIG','开关无效')
                    # 2026-12-25：独处的文件访问规则。名单是管理员手写的文本（换行或逗号分隔）。
                    for name, cap in (('fs_allow', 4000), ('fs_deny', 4000), ('fs_rules', 2000)):
                        if name in overrides:
                            value = overrides[name]
                            if not isinstance(value, str) or len(value) > cap:
                                raise LifeError('INVALID_CONFIG', '文件规则需要是文本，最多 %d 字' % cap)
                    for name, cap in (('solo_prompt', 4000), ('solo_activity_hints', 4000)):
                        if name in overrides:
                            value = overrides[name]
                            if not isinstance(value, str) or len(value) > cap:
                                raise LifeError('INVALID_CONFIG', '提示词需要是文本，最多 %d 字' % cap)
                    interval=overrides.get('heartbeat_interval',60)
                    if type(interval)!=int or not 5<=interval<=86400:raise LifeError('INVALID_CONFIG','心跳间隔应为 5–86400 秒')
                    if 'owner_umo' in overrides and overrides['owner_umo'] not in [a['umo'] for a in getattr(self,'runtime',{}).get('admins',[])]:
                        raise LifeError('INVALID_CONFIG','请选择有效管理员会话')
                    existing=db.execute("SELECT value FROM metadata WHERE key='runtime_overrides'").fetchone()
                    merged={**(json.loads(existing[0]) if existing else {}),**overrides}
                    db.execute("INSERT OR REPLACE INTO metadata VALUES('runtime_overrides',?)",(canonical(merged),))
                    self._audit(db,'runtime.changed','1',actor,overrides)
                if not p['awake_minutes']:changes['min_online_minutes']=0
                changes.pop('tier',None)
                if 'wake_spec' in changes: changes['wake_spec'] = canonical(spec)
                if 'solo_guidance' in changes:
                    if changes['solo_guidance'] not in ('A','B','C'):
                        raise LifeError('INVALID_CONFIG','独处引导只能选择 A、B 或 C')
                    db.execute("INSERT INTO metadata(key,value) VALUES('solo_guidance',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(changes['solo_guidance'],))
                if not p['enabled']:
                    db.execute("DELETE FROM metadata WHERE key='solo_rest_until'")
                fields=[k for k in changes if k!='solo_guidance']
                assignments=[k+'=?' for k in fields]+['revision=revision+1']
                db.execute('UPDATE profile SET '+','.join(assignments)+' WHERE id=1',tuple(changes[k] for k in fields))
                # Changes to timing or permissions invalidate pending jobs, never active facts.
                if set(patch) & {'wake_mode', 'wake_spec', 'timezone', 'quiet_start', 'quiet_end', 'enabled'}:
                    db.execute("UPDATE wakes SET status='cancelled' WHERE status='pending' AND source='base'")
                if current['timezone'] != p['timezone']:
                    # Explicit reminders retain the instant, plans retain their wall time.
                    for w in db.execute("SELECT due_at FROM wakes WHERE status='pending' AND source='bot'").fetchall():
                        old_day=local_day(w[0],current['timezone']); new_day=local_day(w[0],p['timezone'])
                        if old_day!=new_day:
                            db.execute('UPDATE budgets SET extra_wakes=max(0,extra_wakes-1) WHERE day=?',(old_day,))
                            db.execute('INSERT OR IGNORE INTO budgets(day) VALUES(?)',(new_day,))
                            db.execute('UPDATE budgets SET extra_wakes=extra_wakes+1 WHERE day=?',(new_day,))
                    for slot in db.execute('SELECT record_id,day FROM plan_slots WHERE due_at>?',(self.clock(),)).fetchall():
                        body=self._record(db,slot[0])['payload']
                        due=int(datetime.fromisoformat(body['day']+'T'+body['at']).replace(tzinfo=ZoneInfo(p['timezone'])).timestamp()*1000)
                        if due<=self.clock():raise LifeError('TIMEZONE_CONFLICT','变更时区会错过未来日程，请先改期')
                        db.execute('UPDATE plan_slots SET due_at=? WHERE record_id=?',(due,slot[0]))
                self._audit(db, 'profile.changed', '1', actor, changes)
                return {'revision': current['revision'] + 1}
            return apply() if preview else self._op(db, op_id, ['config', patch, expected_revision], apply)

    @staticmethod
    def _record(db, record_id):
        row = db.execute('SELECT r.*,v.payload,v.author FROM records r JOIN revisions v ON '
                         'v.record_id=r.id AND v.version=r.revision WHERE r.id=?', (record_id,)).fetchone()
        if not row: raise LifeError('NOT_FOUND', '条目不存在', 404)
        result = dict(row)
        result['payload'] = json.loads(result['payload'])
        return result

    @staticmethod
    def _records(db, kind=None, archived=False):
        # written_at = 这一版是什么时候写下的（手札卡片上要标到分钟）。
        # r.created_at 只是首次创建的时间，改过之后就不准了。
        rows = db.execute('SELECT r.*,v.payload,v.author,v.created_at AS written_at FROM records r JOIN revisions v ON '
                          'v.record_id=r.id AND v.version=r.revision WHERE (? IS NULL OR r.kind=?) '
                          'AND (? OR r.archived=0) ORDER BY r.created_at,r.id', (kind, kind, int(archived))).fetchall()
        return [{**dict(r), 'payload': json.loads(r['payload'])} for r in rows]

    def records(self, kind=None, archived=False):
        with self.store.read() as db:
            return self._records(db, kind, archived)

    def history(self, record_id):
        with self.store.read() as db:
            self._record(db, record_id)
            return [{**dict(r), 'payload': json.loads(r['payload'])} for r in db.execute(
                'SELECT * FROM revisions WHERE record_id=? ORDER BY version', (record_id,))]

    def _authorize(self, db, actor, kind):
        if actor not in (ADMIN, BOT, SYSTEM): raise LifeError('FORBIDDEN', '身份无效', 403)
        p = self._profile(db)
        # interest / 临时人格这两块 2026-12-12 砍了：0 条生产数据，留着只是负债
        minimum = {'schedule': 2, 'rule': 3, 'journal': 1}
        if kind not in minimum: raise LifeError('INVALID_RECORD', '条目类型无效')
        if actor == BOT and p['tier'] < minimum[kind]:
            raise LifeError('TIER_DENIED', '当前档位未交出这项决定权', 403)
        if actor == SYSTEM and ((kind == 'schedule' and p['tier'] >= 2)
                                or (kind == 'rule' and p['tier'] >= 3)):
            raise LifeError('NO_PLUGIN_THINKING', '此项决定已交给 Bot，插件不能代办', 403)
        return p

    def _validate(self, db, actor, kind, payload, old=None):
        p = self._authorize(db, actor, kind)
        if not isinstance(payload, dict): raise LifeError('INVALID_RECORD', '条目内容必须是对象')
        fields = {
            'schedule': {'day', 'at', 'tool', 'how', 'title', 'topic_id', 'action_id', 'status', 'note', 'minutes', 'soft_reason', 'done_note', 'done_at', 'outcome_refs'},
            'rule': {'title', 'max_points', 'max_minutes', 'max_tasks', 'note'},
            'journal': {'day', 'level', 'activity_id', 'text', 'unfinished', 'checkpoint', 'selected', 'source',
                        'importance', 'tool', 'topic', 'media'}}
        if set(payload) - fields[kind]: raise LifeError('INVALID_RECORD', '含有不支持的字段')
        body = dict(payload)
        for key in ('note', 'soft_reason', 'unfinished', 'tool', 'how', 'done_note'):
            if key in body and (not isinstance(body[key], str) or len(body[key]) > 4000):
                raise LifeError('INVALID_TEXT', '说明不能超过 4000 字')
        if kind != 'journal': body['title'] = text(body.get('title'), '标题', 180)
        if kind == 'schedule':
            text(body.get('topic_id'), '主题编号', 100)
            if not db.execute('SELECT 1 FROM topics WHERE id=?', (body.get('topic_id'),)).fetchone():
                raise LifeError('INVALID_TOPIC', '主题不存在')
        if kind == 'schedule':
            valid_day(body.get('day'))
            # 预计几点做（可选）。有它，调度器会在那个点把 Bot 叫醒。
            at = body.get('at')
            if at:
                try:
                    body['at'] = datetime.strptime(str(at).strip(), '%H:%M').strftime('%H:%M')
                except (TypeError, ValueError):
                    raise LifeError('INVALID_RECORD', '预计时间要写成 HH:MM，比如 21:40')
            else:
                body.pop('at', None)
            # 打算用什么工具、具体怎么做。写下来，下一次醒来照着干。
            for key in ('tool', 'how'):
                value = str(body.get(key) or '').strip()
                if value: body[key] = value
                else: body.pop(key, None)
            text(body.get('action_id'), '动作编号', 100)
            action = db.execute('SELECT * FROM catalog WHERE id=?', (body.get('action_id'),)).fetchone()
            if not action:
                # 老库里可能还挂着指向已删动作的日程（read 并进 search 那回）。
                # 只要动作本身没被改，就让它继续待着、能改说明和打算；
                # 真去换动作的时候才算错。
                if not old or body.get('action_id') != (old.get('payload') or {}).get('action_id'):
                    raise LifeError('INVALID_ACTION', '动作不存在')
                action = {'id': body['action_id'], 'name': body['action_id'],
                          'risk': 0, 'points': 0, 'seconds': 600}
            if type(body.get('minutes')) is not int or not 1 <= body['minutes'] <= 1440:
                raise LifeError('INVALID_RECORD', '预计时间需 1–1440 分钟')
            if body.get('status') not in ('planned', 'deferred', 'cancelled', 'done'):
                raise LifeError('INVALID_TRANSITION', '日程只能是 planned / deferred / cancelled / done')
            if body['status'] == 'done':
                # 标完成得有个交代：干了什么。空口说"做完了"不算数，
                # 但也不要求机器可核的凭据——它自己做的事自己记，
                # 硬要它伪造 evidence 反而更假（2026-12-11 望山提的）。
                body['done_note'] = text(body.get('done_note'), '做完的交代', 2000)
                if type(body.get('done_at')) is not int or body['done_at'] <= 0:
                    body['done_at'] = self.clock()
            else:
                body.pop('done_note', None)
                body.pop('done_at', None)
                body.pop('outcome_refs', None)
            if action['risk'] > 0 and actor != ADMIN:
                if p['tier'] < 5 or not body.get('soft_reason'):
                    raise LifeError('SOFT_BOUNDARY', '该计划需要管理员明确写入，或神豪档给出边界判断', 403)
            if old and db.execute('SELECT 1 FROM activities WHERE schedule_id=?', (old['id'],)).fetchone():
                frozen = ('topic_id', 'action_id', 'day')
                if any(body.get(k) != old['payload'].get(k) for k in frozen):
                    raise LifeError('IMMUTABLE_FACT', '已经关联事项的日程不能改写主题、动作或日期', 409)
            # 额度只在"新排进来"那一刻算。已经在计划里的条目改标题、改说明，
            # 不该再被当天的总额度拦一次——否则只要超了一条，之后连错别字都改不动
            # （2026-12-11 踩到：超了 3 件之后，四条日程全都编辑不了）。
            fresh_plan = not old or (old.get('payload') or {}).get('status') != 'planned'
            if body['status'] == 'planned' and (fresh_plan or any(body.get(k) != old['payload'].get(k) for k in ('day','minutes','action_id'))):
                rules = self._records(db, 'rule')
                rule = rules[-1]['payload'] if rules else {'max_tasks': 3, 'max_minutes': 30, 'max_points': 6}
                # T3+ with no own rules: hard budget only; preset soft totals have exited.
                if p['tier'] >= 3 and not rules: rule = {'max_tasks': 100, 'max_minutes': 1440, 'max_points': 1000}
                plans = [r for r in self._records(db, 'schedule') if (not old or r['id'] != old['id'])
                         and r['payload']['day'] == body['day'] and r['payload']['status'] == 'planned']
                # 老库里可能还留着指向已删动作的日程（比如 read 并进 search 之后），
                # 这里不能假设 fetchone() 一定有值——否则今天有一条坏引用，
                # 更新别的任何一条日程都会 None[0] 炸掉（2026-12-11 踩到）。
                def _points(row):
                    hit = db.execute('SELECT points FROM catalog WHERE id=?',
                                     ((row.get('payload') or {}).get('action_id'),)).fetchone()
                    return hit[0] if hit else 0
                points = action['points'] + sum(_points(r) for r in plans)
                if len(plans) + 1 > rule['max_tasks'] or sum(r['payload']['minutes'] for r in plans) + body['minutes'] > rule['max_minutes'] or points > rule['max_points']:
                    raise LifeError('PLAN_LIMIT', '超出当前日程规则；可暂缓已有安排或在有权限时修改规则')
        elif kind == 'rule':
            for key, maximum in (('max_tasks', 100), ('max_minutes', 1440), ('max_points', 1000)):
                if type(body.get(key)) is not int or not 0 <= body[key] <= maximum:
                    raise LifeError('INVALID_RULE', f'{key} 范围为 0–{maximum}')
        else:
            valid_day(body.get('day'))
            body['text'] = text(body.get('text'), '手札', 8000)
            if body.get('level') not in ('day', 'event', 'note'):
                raise LifeError('INVALID_RECORD', '手札级别无效')
            # 2026-12-14：手札要同步进「从绫开始」，标签用生活自己的工具/主题，
            # 重要程度不套从绫那套自动打分，改由写这条手札的 Bot 自己定级（1–5）。
            if 'importance' in body and body['importance'] is not None:
                if type(body['importance']) is not int or not 1 <= body['importance'] <= 5:
                    raise LifeError('INVALID_RECORD', '重要程度需为 1–5 的整数')
            if 'tool' in body:
                value = str(body.get('tool') or '').strip()[:200]
                if value: body['tool'] = value
                else: body.pop('tool', None)
            if 'topic' in body:
                value = str(body.get('topic') or '').strip()
                if value:
                    if not db.execute('SELECT 1 FROM topics WHERE id=?', (value,)).fetchone():
                        raise LifeError('INVALID_TOPIC', '主题不存在')
                    body['topic'] = value
                else: body.pop('topic', None)
            # 2026-12-23：手札可以带配图 / 视频 / 链接。文件本身在 journal_media 里落盘收好，
            # 这里只管形状——路径必须是收进来的 media/journal/<hash>.<ext>（文件在插件数据目录），链接必须是 http(s)。
            if 'media' in body:
                from .journal_media import check_stored
                media = check_stored(body.get('media'))
                if media: body['media'] = media
                else: body.pop('media', None)
            # Personal notes may be written at every tier; they are never presented as execution evidence.
            body['source'] = 'system_fact' if actor == SYSTEM else ('bot_note' if actor == BOT else 'admin_note')
            if type(body.get('selected', False)) is not bool: raise LifeError('INVALID_RECORD', '精选标记无效')
            if not isinstance(body.get('checkpoint', {}), dict) or len(canonical(body.get('checkpoint', {}))) > 2000:
                raise LifeError('INVALID_RECORD', '断点格式无效')
            if body['level'] == 'event':
                text(body.get('activity_id'), '事项编号', 100)
                activity = db.execute('SELECT * FROM activities WHERE id=?', (body.get('activity_id'),)).fetchone()
                if not activity or activity['local_date'] != body['day']:
                    raise LifeError('INVALID_ACTIVITY', '小手札需要关联同一天的真实事项')
                if body.get('checkpoint', {}) != json.loads(activity['checkpoint']):
                    raise LifeError('IMMUTABLE_FACT', '断点来自执行登记，不能由手札改写')
            elif body.get('activity_id'):
                raise LifeError('INVALID_ACTIVITY', '大手札和随记不能绑定事项')
            if old and any(body.get(k) != old['payload'].get(k) for k in ('day', 'level', 'activity_id')):
                raise LifeError('IMMUTABLE_FACT', '手札的日期与事项关联不能更改')
        return body

    def put(self, actor, kind, payload, op_id, record_id=None, expected_revision=0):
        with self.store.transaction() as db:
            def apply():
                old = self._record(db, record_id) if record_id else None
                if old and (old['kind'] != kind or old['archived']):
                    raise LifeError('INVALID_RECORD', '类型不匹配或条目已归档', 409)
                if (old['revision'] if old else 0) != expected_revision:
                    raise LifeError('REVISION_CONFLICT', '内容已更新，请刷新后修改', 409)
                body = self._validate(db, actor, kind, payload, old)
                key = None
                if kind == 'rule': key = 'current'
                elif kind == 'journal' and body['level'] != 'note':
                    key = 'day:' + body['day'] if body['level'] == 'day' else 'event:' + body['activity_id']
                if old and key != old['natural_key']: raise LifeError('IMMUTABLE_KEY', '请新建条目而非更换主题', 409)
                if not old and key and db.execute('SELECT 1 FROM records WHERE kind=? AND natural_key=?', (kind, key)).fetchone():
                    raise LifeError('ALREADY_EXISTS', '逻辑条目已存在，请修改或恢复原条目', 409)
                rid, version = (old['id'], old['revision'] + 1) if old else (uid(), 1)
                if old: db.execute('DELETE FROM diary_grants WHERE record_id=?',(rid,))
                if old: db.execute('UPDATE records SET revision=? WHERE id=?', (version, rid))
                else: db.execute('INSERT INTO records VALUES(?,?,?,1,0,?)', (rid, kind, key, self.clock()))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?,?)', (rid, version, actor.role, canonical(body), self.clock()))
                if kind=='journal' and not old:
                    name=getattr(self,'diary_persona',lambda:None)()
                    if name:db.execute('INSERT INTO journal_owner VALUES(?,?)',(rid,name))
                self._audit(db, kind + '.written', rid, actor, {'version': version})
                result = self._record(db, rid)
                if kind == 'schedule':
                    attention.update_slot(db, result, actor, self._profile(db), self.clock())
                return result
            return self._op(db, op_id, [actor.role, kind, payload, record_id, expected_revision], apply)

    def archive(self, actor, record_id, expected_revision, archived, op_id):
        if type(archived) is not bool: raise LifeError('INVALID_RECORD', '归档标记无效')
        with self.store.transaction() as db:
            def apply():
                old = self._record(db, record_id)
                self._authorize(db, actor, old['kind'])
                if old['revision'] != expected_revision: raise LifeError('REVISION_CONFLICT', '版本冲突', 409)
                db.execute('DELETE FROM diary_grants WHERE record_id=?',(record_id,))
                db.execute('UPDATE records SET archived=?,revision=revision+1 WHERE id=?', (int(archived), record_id))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?,?)',
                           (record_id, old['revision'] + 1, actor.role, canonical(old['payload']), self.clock()))
                self._audit(db, 'archive' if archived else 'restore', record_id, actor, {})
                result = self._record(db, record_id)
                if old['kind'] == 'schedule':
                    attention.update_slot(db, result, actor, self._profile(db), self.clock())
                return result
            return self._op(db, op_id, [actor.role, record_id, expected_revision, archived], apply)

    def draft_history(self,title):
        with self.store.read() as db:
            return [dict(r) for r in db.execute('SELECT version,body,written_at FROM drafts WHERE title=? ORDER BY version DESC LIMIT 100',(title,))]

    @staticmethod
    def _grant_prefix(pid):
        return hashlib.sha256(pid.encode('utf8')).hexdigest() + ':'

    def grant_diary(self, actor, record_id, expected_revision, enabled, op_id):
        if actor!=ADMIN: raise LifeError('FORBIDDEN','只有管理员可更改授权',403)
        pid = self.diary_persona() if enabled and hasattr(self, 'diary_persona') else None
        if enabled and hasattr(self, 'diary_persona') and not pid:
            raise LifeError('NO_PERSONA', '请先核实独处人格')
        prefix = self._grant_prefix(pid) if pid else ''
        with self.store.transaction() as db:
            def apply():
                row=self._record(db,record_id)
                if row['revision']!=expected_revision: raise LifeError('REVISION_CONFLICT','手札已更新',409)
                if row['kind']!='journal' or row['archived'] or row['payload'].get('source')!='bot_note':
                    raise LifeError('INVALID_RECORD','仅可授权未归档的本人手札')
                if enabled:
                    if pid and not db.execute('SELECT 1 FROM journal_owner WHERE record_id=? AND persona=?',(record_id,pid)).fetchone():
                        raise LifeError('OWNER_MISMATCH','请先核对手札的归属人格')
                    old = db.execute('SELECT grant_id FROM diary_grants WHERE record_id=?',(record_id,)).fetchone()
                    if old and not old[0].startswith(prefix):
                        raise LifeError('STALE_GRANT', '请先撤销原人格授权')
                    db.execute('INSERT OR IGNORE INTO diary_grants VALUES(?,?,?)',(record_id,expected_revision,prefix+uid()))
                else:
                    db.execute('DELETE FROM diary_grants WHERE record_id=?',(record_id,))
                self._audit(db,'diary.grant',record_id,actor,{'enabled':enabled})
                return {'enabled':enabled}
            return self._op(db,op_id,['diary.grant',record_id,expected_revision,enabled]+([prefix] if prefix else []),apply)

    def export_notes(self, since_ms=0, limit=500, include_system=False,persona=None):
        """手札的全量 / 增量只读导出（给「从绫开始」同步生活记忆用）。

        2026-12-14 望山定的：生活插件不做检索，整份同步进从绫，检索归从绫。
        返回 items（写过的、改过的）+ valid_refs（当前仍未归档的 record_id）。
        ref 用 record_id，改一次手札只涨 revision，不会变成两条。
        include_system=False 时跳过 author='system' 那几条机械事实（"当天没有登记xxx"）——
        那是系统记录，不是她写的记忆。
        """
        args = [int(since_ms or 0), int(limit)]
        sql = ("SELECT r.id, r.revision, v.author, v.created_at, v.payload "
               "FROM records r JOIN revisions v ON v.record_id=r.id AND v.version=r.revision "
               "WHERE r.kind='journal' AND r.archived=0 AND v.created_at>? ")
        if not include_system:
            sql += "AND v.author<>'system' "
        if persona:
            sql += 'AND r.id IN (SELECT record_id FROM journal_owner WHERE persona=?) '
            args.insert(1,persona)
        sql += "ORDER BY v.created_at ASC, r.id ASC LIMIT ?"
        with self.store.read() as db:
            rows = db.execute(sql, args)
            names = {x[0]: x[1] for x in db.execute('SELECT id,name FROM topics')}
            items = []
            for r in rows:
                try: body = json.loads(r['payload'])
                except Exception: continue
                items.append({
                    'ref': r['id'], 'record_id': r['id'], 'revision': r['revision'],
                    'day': body.get('day', ''), 'level': body.get('level', 'note'),
                    'text': plain_text(body.get('text', '')), 'unfinished': body.get('unfinished', ''),
                    'written_at': r['created_at'], 'author': r['author'],
                    'importance': body.get('importance'),
                    'tool': body.get('tool', ''), 'topic': body.get('topic', ''),
                    'topic_name': names.get(body.get('topic', ''), ''),
                })
            valid = [x[0] for x in db.execute(
                "SELECT r.id FROM records r JOIN revisions v ON v.record_id=r.id AND v.version=r.revision "
                "WHERE r.kind='journal' AND r.archived=0 AND v.author<>'system' AND (? IS NULL OR r.id IN (SELECT record_id FROM journal_owner WHERE persona=?)) ORDER BY r.created_at ASC",(persona,persona))]
        return {'items': items, 'valid_refs': valid, 'now': self.clock()}

    def own_legacy(self,name):
        if not name:return 0
        with self.store.transaction() as db:
            count=db.execute("INSERT OR IGNORE INTO journal_owner SELECT id,? FROM records WHERE kind='journal'",(name,)).rowcount
            if count:self._audit(db,'journal.assigned',name,ADMIN,{'count':count})
            return count

    def export_page(self,name,after=0,limit=500):
        # Revision rows are append-only. A deletion/restore is another revision.
        with self.store.read() as db:
            life=self._profile(db)['life_id']
            seq=db.execute('SELECT coalesce(max(id),0) FROM audit').fetchone()[0]
            generation=db.execute("SELECT coalesce(max(id),0) FROM audit WHERE event IN ('journal.assigned','topic.rename','topic.delete')").fetchone()[0]
            root=""" FROM records r JOIN journal_owner o ON o.record_id=r.id
                      JOIN revisions v ON v.record_id=r.id AND v.version=r.revision
                      JOIN revisions a ON a.record_id=r.id AND a.version=1
                      WHERE o.persona=? AND r.kind='journal' AND r.archived=0 AND a.author!='system' """
            valid=[row[0] for row in db.execute('SELECT r.id'+root,(name,))]
            archived=[row[0] for row in db.execute('SELECT r.id'+root.replace('r.archived=0','r.archived=1'),(name,))]
            topics=dict(db.execute('SELECT id,name FROM topics'))
            rows=db.execute('SELECT v.rowid,r.id,r.revision,v.payload,v.created_at,a.author,r.created_at,v.author'+root+
                'AND v.rowid>? ORDER BY v.rowid LIMIT ?',(name,after,limit+1)).fetchall()
            items=[]
            for cursor,rid,rev,payload,stamp,author,created,editor in rows[:limit]:
                p=json.loads(payload)
                p['text']=plain_text(p.get('text'))
                items.append(dict(ref=rid,record_id=rid,revision=rev,author=author,edited_by=editor,
                    written_at=stamp,occurred_at=created,topic_name=topics.get(p.get('topic'),''),
                    **{k:p.get(k) for k in ('text','day','level','importance','unfinished','topic','tool')}))
            return dict(ok=True,v=2,persona=name,life_id=life,seq=seq,generation=generation,items=items,valid_refs=valid,archived_refs=archived,
                        more=len(rows)>limit,cursor=rows[len(items)-1][0] if items else after)

    def shared_notes(self, start_ms, end_ms, check=None, persona=None):
        with self.store.read() as db:
            query = (" FROM diary_grants g JOIN records r ON r.id=g.record_id AND r.revision=g.version "
                     "JOIN revisions v ON v.record_id=r.id AND v.version=g.version WHERE r.archived=0 "
                     "AND r.kind='journal' AND v.author='bot' ")
            args = []
            if persona:
                query += 'AND g.grant_id GLOB ? '
                args.append(self._grant_prefix(persona) + '*')
            if persona or check is None:
                query += 'AND v.created_at>=? AND v.created_at<? '
                args.extend([start_ms, end_ms])
            if check is not None:
                valid = {r[0] for r in db.execute('SELECT g.grant_id' + query, args)}
                return bool(check and all(x in valid for x in check))
            return [{'ref':r[0],'text':json.loads(r[1])['text'][:100]} for r in db.execute(
                'SELECT g.grant_id,v.payload' + query + 'ORDER BY v.created_at DESC,g.grant_id LIMIT 3', args)]

    def focus(self, actor, **params):
        return attention.change(self, actor, **params)

    def context(self):
        p = self.profile()
        now = self.clock()
        today = local_day(now, p['timezone'])
        with self.store.read() as db:
            records = sorted(self._records(db), key=lambda r:r['written_at'], reverse=True)
            focus = attention.states(db, now)
            seen = {r[0]:r[1] for r in db.execute(
                'SELECT s.record_id,count(*) FROM focus_shown s LEFT JOIN focus_state f ON f.record_id=s.record_id '
                'JOIN records r ON r.id=s.record_id JOIN revisions v ON v.record_id=r.id AND v.version=r.revision '
                'WHERE s.shown_at>=max(?,coalesce(f.changed_at,0),v.created_at) GROUP BY s.record_id', (now-attention.DAY,))}
            completed = [r for r in self._records(db, 'schedule', archived=True)
                         if r['payload'].get('status') == 'done' and r['payload'].get('done_at',0)>=now-3*attention.DAY]
        return {'today':today,'now':now,'profile':p,'focus':focus,'seen':seen,
                'completed':sorted(completed,key=lambda r:r['payload']['done_at'],reverse=True)[:3],
                'rules':[r for r in records if r['kind']=='rule'],
                'recent':[r for r in records if r['kind'] in ('journal','schedule') and r['payload']['day']<=today],
                'future':[r for r in records if r['kind']=='schedule' and r['payload']['day']>today]}

    def add_topic(self, actor, name, op_id):
        name = text(name, '主题', 80)
        with self.store.transaction() as db:
            def apply():
                p = self._profile(db)
                if actor not in (ADMIN, BOT) or (actor == BOT and p['tier'] < 2):
                    raise LifeError('TIER_DENIED', '当前档位不能自行扩展主题', 403)
                old = db.execute('SELECT * FROM topics WHERE name=?', (name,)).fetchone()
                if old: return dict(old)
                tid = uid()
                db.execute('INSERT INTO topics(id,name) VALUES(?,?)', (tid, name))
                self._audit(db, 'topic.created', tid, actor, {'name': name})
                return dict(db.execute('SELECT * FROM topics WHERE id=?', (tid,)).fetchone())
            return self._op(db, op_id, ['topic', actor.role, name], apply)

    def rename_topic(self, actor, topic_id, name, op_id):
        """改主题名。名字在 topics 里是唯一的，重名直接拒。"""
        if actor != ADMIN:
            raise LifeError('FORBIDDEN', '只有管理员可以改主题', 403)
        tid = str(topic_id or '').strip()
        fresh = text(name, '主题名', 40)
        with self.store.transaction() as db:
            def apply():
                row = db.execute('SELECT * FROM topics WHERE id=?', (tid,)).fetchone()
                if not row:
                    raise LifeError('NO_TOPIC', '没有这个主题')
                if fresh == row['name']:
                    return {'id': tid, 'name': fresh, 'unchanged': True}
                dup = db.execute('SELECT id FROM topics WHERE name=? AND id<>?',
                                 (fresh, tid)).fetchone()
                if dup:
                    raise LifeError('TOPIC_EXISTS', f'已经有一个叫「{fresh}」的主题了')
                db.execute('UPDATE topics SET name=? WHERE id=?', (fresh, tid))
                self._audit(db, 'topic.rename', tid, actor, {'from': row['name'], 'to': fresh})
                return {'id': tid, 'name': fresh}
            return self._op(db, op_id, ['topic.rename', tid, fresh], apply)

    def delete_topic(self, actor, topic_id, op_id):
        """删主题。还被日程或活动用着就不给删——那会把记录指向一个不存在的东西。"""
        if actor != ADMIN:
            raise LifeError('FORBIDDEN', '只有管理员可以删主题', 403)
        tid = str(topic_id or '').strip()
        with self.store.transaction() as db:
            def apply():
                row = db.execute('SELECT * FROM topics WHERE id=?', (tid,)).fetchone()
                if not row:
                    raise LifeError('NO_TOPIC', '没有这个主题')
                plans = db.execute(
                    "SELECT COUNT(*) FROM records r "
                    "JOIN revisions v ON v.record_id=r.id AND v.version=r.revision "
                    "WHERE r.kind='schedule' AND r.archived=0 "
                    "AND json_extract(v.payload,'$.topic_id')=?", (tid,)).fetchone()[0]
                if plans:
                    raise LifeError('TOPIC_IN_USE', f'还有 {plans} 条日程在用「{row["name"]}」，先改掉它们')
                acts = db.execute('SELECT COUNT(*) FROM activities WHERE topic_id=?',
                                  (tid,)).fetchone()[0]
                if acts:
                    raise LifeError('TOPIC_IN_USE', f'还有 {acts} 条活动记录在用「{row["name"]}」')
                db.execute('DELETE FROM topic_actions WHERE topic_id=?', (tid,))
                db.execute('DELETE FROM topics WHERE id=?', (tid,))
                self._audit(db, 'topic.delete', tid, actor, {'name': row['name']})
                return {'deleted': tid, 'name': row['name']}
            return self._op(db, op_id, ['topic.delete', tid], apply)

    def interests(self):
        with self.store.read() as db:
            return [dict(json.loads(r[0]),title=r[1]) for r in db.execute("SELECT m.value,t.name FROM metadata m JOIN topics t ON m.key='interest:'||t.id ORDER BY json_extract(m.value,'$.updated') DESC")]

    def overrides(self):
        with self.store.read() as db:
            row=db.execute("SELECT value FROM metadata WHERE key='runtime_overrides'").fetchone()
            return json.loads(row[0]) if row else {}


    def see_collection(self, id_):
        """翻开一本书：把这本书的「看过时间」往前推，架上的小提示就消了。"""
        with self.store.transaction() as db:
            row = db.execute('SELECT id FROM collections WHERE id=?', (str(id_ or ''),)).fetchone()
            if not row:
                raise LifeError('NOT_FOUND', '书架上没有这本书', 404)
            db.execute('UPDATE collections SET seen_at=? WHERE id=?', (int(self.clock()), str(id_)))
        return {'ok': True}

    def wake_log(self, limit=30, offset=0, source=''):
        """唤醒日志：每一次醒来的缘由、状态，和那一刻的思考全文（面板「唤醒日志」页用）。"""
        try: limit = int(limit)
        except Exception: limit = 30
        try: offset = int(offset)
        except Exception: offset = 0
        limit = max(1, min(limit, 100)); offset = max(0, offset)
        source = str(source or '').strip()
        # 日志只收真的跑过的：到点跑完的、跑失败的。还没到点的排程和拍不算。
        where, args = " WHERE status IN ('done','failed')", []
        if source:
            where += ' AND source=?'; args = [source]
        with self.store.read() as db:
            total = db.execute('SELECT count(*) FROM wakes' + where, args).fetchone()[0]
            wakes = [dict(r) for r in db.execute(
                'SELECT id,source,due_at,window_end,status,reason,created_at FROM wakes' + where +
                ' ORDER BY due_at DESC, rowid DESC LIMIT ? OFFSET ?', args + [limit, offset])]
            items = []
            for w in wakes:
                s = db.execute('SELECT id,status,created_at FROM sessions WHERE wake_id=? '
                               'ORDER BY created_at DESC LIMIT 1', (w['id'],)).fetchone()
                thought = {}
                if s:
                    m = db.execute("SELECT payload FROM messages WHERE session_id=? AND kind='thought' "
                                   "ORDER BY id DESC LIMIT 1", (s['id'],)).fetchone()
                    if m:
                        try: thought = json.loads(m['payload'])
                        except Exception: thought = {}
                trace = [{'tool': x.get('tool') or '', 'status': x.get('status') or '',
                          'ms': x.get('elapsed_ms') or 0, 'chars': x.get('output_chars') or 0}
                         for x in (thought.get('trace') or []) if isinstance(x, dict)]
                items.append({
                    'id': w['id'], 'source': w['source'], 'due_at': w['due_at'],
                    'window_end': w['window_end'], 'status': w['status'], 'reason': w['reason'],
                    'created_at': w['created_at'],
                    'session_id': s['id'] if s else '', 'session_status': s['status'] if s else '',
                    'thought': str(thought.get('text') or ''), 'steps': thought.get('steps') or 0,
                    'elapsed_ms': thought.get('elapsed_ms') or 0, 'reads': thought.get('reads') or 0,
                    'chars': thought.get('chars') or 0, 'provider': str(thought.get('provider') or ''),
                    'trace': trace, 'has_thought': bool(thought.get('text')),
                })
        return {'total': total, 'items': items}

    def snapshot(self):
        with self.store.read() as db:
            p = self._profile(db)
            day = local_day(self.clock(), p['timezone'])
            data = {'diary_grants':[r[0] for r in db.execute('SELECT record_id FROM diary_grants')],
                    'persona':getattr(self,'diary_persona',lambda:None)(),
                    'unassigned':db.execute("SELECT count(*) FROM records r WHERE kind='journal' AND NOT EXISTS(SELECT 1 FROM journal_owner WHERE record_id=r.id)").fetchone()[0],
                    'today_count':db.execute("SELECT count(*) FROM sessions WHERE created_at>=?",(int(datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(p['timezone'])).timestamp()*1000),)).fetchone()[0],
                    'runtime':getattr(self,'runtime',{'mode':'preview'}),
                    'drafts':[dict(r) for r in db.execute(
                        'SELECT title,version,written_at,collection,length(body) AS chars,'
                        '(SELECT count(*) FROM drafts x WHERE x.title=d.title) AS versions,'
                        'substr(body,1,180) AS preview FROM drafts d '
                        'WHERE version=(SELECT max(version) FROM drafts WHERE title=d.title) '
                        'ORDER BY written_at DESC LIMIT 240')],
                    'collections':[dict(r) for r in db.execute(
                        'SELECT id,title,brief,created_at,updated_at,seen_at,cover,cover_mode,cover_at '
                        'FROM collections ORDER BY updated_at DESC LIMIT 120')],
                    'guestbook':[dict(r) for r in db.execute(
                        'SELECT id,body,created_at,shown_at,reply,replied_at,read_at FROM guestbook '
                        'ORDER BY created_at DESC LIMIT 200')],
                    'focus': attention.states(db,self.clock()),
                    'next_wake': next((dict(w) for w in db.execute("SELECT source,due_at,reason FROM wakes WHERE status='pending' AND window_end>? ORDER BY due_at LIMIT 1", (self.clock(),))),None),
                    'records': self._records(db, archived=True),
                    'catalog': self._decorate_catalog([dict(r) for r in db.execute('SELECT * FROM catalog')], db),
                    'topics': [dict(r) for r in db.execute('SELECT * FROM topics')],
                    'wakes': [dict(r) for r in db.execute('SELECT * FROM wakes ORDER BY due_at DESC LIMIT 60')],
                    'activities': [dict(r) for r in db.execute('SELECT * FROM activities ORDER BY created_at DESC LIMIT 100')],
                    'outbox': [dict(r) for r in db.execute('SELECT id,day,revision,status,attempts,error FROM outbox ORDER BY day DESC LIMIT 30')],
                    'sessions': [{**dict(r), 'frame': json.loads(r['frame'])} for r in db.execute('SELECT * FROM sessions ORDER BY created_at DESC LIMIT 10')],
                    'budget': dict(db.execute('SELECT * FROM budgets WHERE day=?', (day,)).fetchone() or {}),
                    'today': day, 'now': self.clock()}
        data['profile'] = self.profile()
        data['interests']=self.interests()
        return data
