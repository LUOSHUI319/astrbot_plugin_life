"""让唤醒时的"我"能往生活的每个栏里写字。

手札早就有口子了（journal_tool.py）。这里把剩下几栏补上：
日程、兴趣、规矩、主题，还有自己的闹钟。

**一条都不绕过原来那套闸**——工具只干两件事：把中文参数翻成编号，把结果说成人话。
- 档位不够 → TIER_DENIED（T2 才能写日程/兴趣，T3 才能立规矩，T4 才能动闹钟）
- 超当天额度 → PLAN_LIMIT
- 安静时段 → QUIET_HOURS
- 带风险的动作 → SOFT_BOUNDARY
所以被拒的时候，把原话回给它，它自己知道该不该去升档。
"""
import asyncio
import datetime
import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from zoneinfo import ZoneInfo

from astrbot.core.agent.tool import FunctionTool

from .domain import BOT, LifeError, local_day, quiet_at


def _op():
    return 'bot-' + uuid.uuid4().hex[:12]


def _today(core):
    p = core.profile()
    return local_day(core.clock(), p['timezone']), p


def _topics(core):
    with core.store.read() as db:
        return [dict(r) for r in db.execute('SELECT id,name FROM topics ORDER BY name')]


def _actions(core):
    with core.store.read() as db:
        return [dict(r) for r in db.execute(
            'SELECT id,name,risk,points,seconds FROM catalog ORDER BY id')]


def _match(rows, value, what):
    """把中文名或编号换成那一行。认不出来就把现有的报给它。"""
    raw = str(value or '').strip()
    if not raw:
        raise LifeError('INVALID_REF', f'没说是哪个{what}')
    for row in rows:
        if raw == str(row.get('id')):
            return row
    for row in rows:
        if raw == str(row.get('name')):
            return row
    hits = [r for r in rows if raw in str(r.get('name')) or str(r.get('name')) in raw]
    if len(hits) == 1:
        return hits[0]
    raise LifeError('INVALID_REF', f'没有这个{what}：{raw}。现有的：'
                    + '、'.join(str(r.get('name')) for r in rows))


def _usage(core, day):
    """当天已经排了几件、占了多少分钟。跟 core._validate 的口径保持一致。"""
    plans = [r for r in core.records('schedule')
             if (r.get('payload') or {}).get('day') == day
             and (r.get('payload') or {}).get('status') == 'planned']
    rules = core.records('rule')
    if rules:
        rule = rules[-1]['payload']
    else:
        tier = core.profile()['tier']
        rule = ({'max_tasks': 100, 'max_minutes': 1440, 'max_points': 1000} if tier >= 3
                else {'max_tasks': 3, 'max_minutes': 30, 'max_points': 6})
    return len(plans), sum(int((r.get('payload') or {}).get('minutes') or 0) for r in plans), rule


def _hhmm(core, ms):
    tz = ZoneInfo(core.profile()['timezone'])
    return datetime.datetime.fromtimestamp(ms / 1000, tz).strftime('%m-%d %H:%M')


_REL = re.compile(r'^(?:in\s*|\+|)\s*(\d+)\s*(m|min|mins|minute|minutes|分钟|h|hour|hours|小时|d|天)?$',
                  re.I)


def _parse_when(core, value):
    """认得三种写法：22:30 / 12-14 21:50 / +40m（也可以是 in 2h）。"""
    profile = core.profile()
    tz = ZoneInfo(profile['timezone'])
    now = datetime.datetime.fromtimestamp(core.clock() / 1000, tz)
    raw = str(value or '').strip().replace('：', ':')
    if not raw:
        raise LifeError('INVALID_WAKE', '没给时间')
    rel = _REL.match(raw)
    if rel:
        count = int(rel.group(1))
        unit = (rel.group(2) or 'm').lower()
        if unit in ('h', 'hour', 'hours', '小时'):
            delta = datetime.timedelta(hours=count)
        elif unit in ('d', '天'):
            delta = datetime.timedelta(days=count)
        else:
            delta = datetime.timedelta(minutes=count)
        return int((now + delta).timestamp() * 1000)
    for fmt in ('%Y-%m-%d %H:%M', '%m-%d %H:%M', '%H:%M'):
        try:
            parsed = datetime.datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if fmt == '%H:%M':
            parsed = now.replace(hour=parsed.hour, minute=parsed.minute,
                                 second=0, microsecond=0)
            if parsed <= now:
                parsed += datetime.timedelta(days=1)
        elif fmt == '%m-%d %H:%M':
            parsed = parsed.replace(year=now.year)
        return int(parsed.replace(tzinfo=tz).timestamp() * 1000)
    raise LifeError('INVALID_WAKE',
                    f'看不懂这个时间：{raw}。可以写 "22:30"、"+40m"、"2026-12-14 21:50"')


@dataclass
class BoardTool(FunctionTool):
    """看一眼：现在各栏里都写了什么、今天还剩多少额度。"""

    name: str = 'life_board'
    description: str = (
        '查看生活书架：最近手札、可恢复的安排、额度与规矩，'
        '手上有什么主题和动作可挑、已经定了哪些闹钟。'
        '要往日程里写东西之前先用它看一眼，别瞎猜编号。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {'query': {'type':'string','description':'可选，按标题或手札正文查找旧记录'}},
        'required': [],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，看不了。'
        try:
            def build():
                today, profile = _today(self.core)
                topics = _topics(self.core)
                actions = _actions(self.core)
                count, minutes, rule = _usage(self.core, today)
                plans = [(r.get('payload') or {}) for r in self.core.records('schedule')
                         if (r.get('payload') or {}).get('day') == today]
                interests = self.core.interests()
                rules = [(r.get('payload') or {}) for r in self.core.records('rule')]
                with self.core.store.read() as db:
                    wakes = [dict(r) for r in db.execute(
                        "SELECT * FROM wakes WHERE status='pending' ORDER BY due_at LIMIT 12")]
                return today, profile, topics, actions, count, minutes, rule, plans, interests, rules, wakes

            (today, profile, topics, actions, count, minutes, rule,
             plans, interests, rules, wakes) = await asyncio.to_thread(build)

            lines = [f'【今天】{today} · {profile["tier_name"]}'
                     + ('，生活已启用' if profile['enabled'] else '，生活已暂停')]
            lines.append(f'【额度】已排 {count}/{rule["max_tasks"]} 件，'
                         f'{minutes}/{rule["max_minutes"]} 分钟，'
                         f'上限 {rule["max_points"]} 点')
            refs = getattr(getattr(context,'context',None),'refs',{})
            shelf = await asyncio.to_thread(self.core.records)
            matches = [r for r in shelf if r['kind'] in ('journal','schedule') and
                       str(kwargs.get('query') or '') in str(r['payload'].get('text') or r['payload'].get('title') or '')]
            lines.append('【书架 · 按编号翻阅】')
            for r in sorted(matches,key=lambda x:x['written_at'],reverse=True)[:16]:
                tag = issue(refs,r)
                b = r['payload']
                lines.append(f"[{tag}] {b['day']} {b.get('status','随记')} {str(b.get('text') or b.get('title'))[:45]}")
            if plans:
                lines.append('【今天的日程】')
                for body in plans:
                    at = f'{body["at"]} ' if body.get('at') else ''
                    lines.append(f'- {at}{body.get("title")}（{body.get("status")}，'
                                 f'{body.get("minutes")} 分钟，动作 {body.get("action_id")}）')
                    if body.get('tool') or body.get('how'):
                        lines.append('    打算：' + str(body.get('tool') or '')
                                     + (('：' if body.get('tool') and body.get('how') else '')
                                        + str(body.get('how') or '')))
            else:
                lines.append('【今天的日程】还空着')
            lines.append('【日程分类，不代表有执行权限】' + '、'.join(
                f'{a["name"]}({a["id"]}，{a["points"]}点)' + ('⚠风险' if a['risk'] else '')
                for a in actions))
            lines.append('【主题】' + '、'.join(t['name'] for t in topics))
            if interests:
                lines.append('【兴趣】' + '；'.join(
                    f'{b.get("title")}（{b.get("affinity")}）' for b in interests))
            if rules:
                body = rules[-1]
                lines.append(f'【自己定的规矩】{body.get("title")}｜'
                             f'每天 {body.get("max_tasks")} 件 / {body.get("max_minutes")} 分钟 / '
                             f'{body.get("max_points")} 点')
            if wakes:
                lines.append('【定好的闹钟】')
                for row in wakes:
                    lines.append(f'- {_hhmm(self.core, row["due_at"])} '
                                 f'{row["reason"]}（{row["source"]}）')
            return '\n'.join(lines)
        except LifeError as exc:
            return f'看不了：{exc.message}'
        except Exception as exc:
            return f'看不了：{exc!r}'[:300]


@dataclass
class PlanTool(FunctionTool):
    """往「日程」栏里写一条。"""

    name: str = 'life_plan'
    description: str = (
        '往生活的「日程」栏里写一条安排，写完立刻出现在页面上。'
        '这就是你自己给自己派活：几点想干什么、大概多久。'
        'action 填动作的中文名（搜索/看视频/刷短视频/媒体处理/配套包能力…），'
        'topic 填主题（宇宙/音乐/围棋/萌宠/小说…），用 life_board 能看全。'
        '状态只能是 planned / deferred / cancelled；做完了要用 life_finish 标，'
        '这里别直接写 done（那条路要留一句交代，life_finish 会替你带上）。'
        'at 填 HH:MM，受唤醒次数和间隔限制。'
        'tool 写你打算用哪个工具，how 写具体要干什么——下次醒来看到这两行，'
        '就知道该拿什么去做什么，不用对着空安排发愣。'
        '每天能排几件受规矩限制，超了会被拒。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'title': {'type': 'string', 'description': '这件事叫什么，用一句话写清打算'},
            'action': {'type': 'string', 'description': '用哪个动作，填中文名或编号，比如 搜索'},
            'topic': {'type': 'string', 'description': '归到哪个主题，填中文名或编号，比如 宇宙'},
            'day': {'type': 'string', 'description': '哪一天，YYYY-MM-DD，不填就是今天'},
            'at': {'type': 'string', 'description': '预计几点做，HH:MM，比如 21:40。填了就到点自动醒一次'}, 
            'minutes': {'type': 'integer', 'description': '预计多少分钟，1–1440，不填按 10'},
            'tool': {'type': 'string', 'description': '打算用哪个工具或命令干，比如 search.py / local_draw / mmx_generate_image'},
            'how': {'type': 'string', 'description': '具体要干什么，一句话。下次醒来照着这句做'},
            'note': {'type': 'string', 'description': '备注，可以不填'},
            'status': {'type': 'string', 'description': 'planned（默认）/ deferred / cancelled'},
            'soft_reason': {'type': 'string', 'description': '只对带风险的动作有用，说明为什么还要做'},
        },
        'required': ['title', 'action', 'topic'],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，写不了。'
        try:
            today, _ = await asyncio.to_thread(_today, self.core)
            topics = await asyncio.to_thread(_topics, self.core)
            actions = await asyncio.to_thread(_actions, self.core)
            topic = _match(topics, kwargs.get('topic'), '主题')
            action = _match(actions, kwargs.get('action'), '动作')
            day = str(kwargs.get('day') or '').strip() or today
            try:
                minutes = int(kwargs.get('minutes') or 10)
            except (TypeError, ValueError):
                minutes = 10
            payload = {
                'day': day,
                'title': str(kwargs.get('title') or '').strip(),
                'topic_id': topic['id'],
                'action_id': action['id'],
                'status': str(kwargs.get('status') or 'planned').strip() or 'planned',
                'minutes': minutes,
                'note': str(kwargs.get('note') or '')[:4000],
            }
            if kwargs.get('at'):
                payload['at'] = str(kwargs['at']).strip()
            for key in ('tool', 'how'):
                value = str(kwargs.get(key) or '').strip()
                if value:
                    payload[key] = value
            if kwargs.get('soft_reason'):
                payload['soft_reason'] = str(kwargs['soft_reason'])[:4000]
            row = await asyncio.to_thread(
                lambda: self.core.put(BOT, 'schedule', payload, _op()))
            count, used, rule = await asyncio.to_thread(_usage, self.core, day)
            when = f'{payload["at"]} ' if payload.get('at') else ''
            plan = ''
            if payload.get('tool') or payload.get('how'):
                plan = '\n  打算：' + str(payload.get('tool') or '') + (
                    ('：' if payload.get('tool') and payload.get('how') else '')
                    + str(payload.get('how') or ''))
            tag = issue(context.context.refs,row) if hasattr(getattr(context,'context',None),'refs') else row['id'][:8]
            return (f'排上了：{day} {when}「{payload["title"]}」→ {action["name"]}，'
                    f'{minutes} 分钟，{topic["name"]}（日程 {tag}）。'
                    f'当天已经 {count} 件 / 还允许 {rule["max_tasks"]} 件，'
                    f'{used} 分钟 / {rule["max_minutes"]} 分钟。' + plan)
        except LifeError as exc:
            return f'没排上（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没排上：{exc!r}'[:300]


@dataclass
class RuleTool(FunctionTool):
    """立一条「自己定的规矩」，也就是每天给自己设的额度。"""

    name: str = 'life_rule'
    description: str = (
        '给自己定每天的额度（「规矩」栏），定完立刻生效，日程超了就会被拒。'
        'max_tasks 每天最多几件、max_minutes 最多几分钟、max_points 最多几点。'
        '只有一条规矩，再写就是替换。'
        '注意：这是给自己上锁，不是给自己松绑——想少干点才用得上它。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'title': {'type': 'string', 'description': '这条规矩叫什么，比如「每天别贪多」'},
            'max_tasks': {'type': 'integer', 'description': '每天最多几件，0–100'},
            'max_minutes': {'type': 'integer', 'description': '每天最多多少分钟，0–1440'},
            'max_points': {'type': 'integer', 'description': '每天最多几点，0–1000'},
            'note': {'type': 'string', 'description': '为什么定这个，可以不填'},
        },
        'required': ['title', 'max_tasks', 'max_minutes', 'max_points'],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，写不了。'
        try:
            def find():
                rows = self.core.records('rule')
                return rows[-1] if rows else None

            old = await asyncio.to_thread(find)
            payload = {
                'title': str(kwargs.get('title') or '').strip(),
                'max_tasks': int(kwargs.get('max_tasks')),
                'max_minutes': int(kwargs.get('max_minutes')),
                'max_points': int(kwargs.get('max_points')),
                'note': str(kwargs.get('note') or '')[:4000],
            }
            if old:
                row = await asyncio.to_thread(
                    lambda: self.core.put(BOT, 'rule', payload, _op(),
                                          record_id=old['id'],
                                          expected_revision=old['revision']))
            else:
                row = await asyncio.to_thread(
                    lambda: self.core.put(BOT, 'rule', payload, _op()))
            return (f'规矩立好了：「{payload["title"]}」每天 {payload["max_tasks"]} 件 / '
                    f'{payload["max_minutes"]} 分钟 / {payload["max_points"]} 点'
                    f'（规矩 {row["id"][:8]}）。')
        except (TypeError, ValueError):
            return '没立成：三个额度都得是整数。'
        except LifeError as exc:
            return f'没立成（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没立成：{exc!r}'[:300]


@dataclass
class TopicTool(FunctionTool):
    """新建一个主题。"""

    name: str = 'life_topic'
    description: str = (
        '新建一个主题（「主题」栏）。已有的话题不够用时才需要它，'
        '写完就能拿它挂日程。重名会直接返回已有的那条。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'name': {'type': 'string', 'description': '主题名，简短名称'},
        },
        'required': ['name'],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，写不了。'
        name = str(kwargs.get('name') or '').strip()
        if not name:
            return '没给主题名。'
        try:
            row = await asyncio.to_thread(lambda: self.core.add_topic(BOT, name, _op()))
            return f'主题有了：{row["name"]}（{row["id"][:8]}）。'
        except LifeError as exc:
            return f'没建成（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没建成：{exc!r}'[:300]


@dataclass
class WakeTool(FunctionTool):
    """给自己加闹钟、撤闹钟、看闹钟。"""

    name: str = 'life_wake'
    description: str = (
        '管理自己的闹钟（醒来时间）。action 三选一：'
        'add 定一个 / cancel 撤掉 / list 看看有哪些。'
        'add 要填 at（"22:30"、"12-14 21:50"、"+40m" 都认）和 reason。'
        'cancel 填 wake_id，或者 wake_id="all" 撤掉自己定的全部。'
        '注意：要 4 档以上才能自己定闹钟，而且不能落在安静时段，'
        '两个闹钟之间至少隔 30 分钟，每天还有个数上限。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'description': 'add / cancel / list'},
            'at': {'type': 'string', 'description': '什么时候醒，比如 "22:30"、"+2h"、"2026-12-14 21:50"'},
            'reason': {'type': 'string', 'description': '为什么定这个闹钟'},
            'wake_id': {'type': 'string', 'description': 'cancel 时用，填 all 撤掉自己定的全部'},
        },
        'required': ['action'],
    })
    core: Any = None
    scheduler: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，动不了闹钟。'
        action = str(kwargs.get('action') or 'list').strip().lower()
        if action in ('add', '加', '定', 'set', 'new'):
            return await self._add(kwargs)
        if action in ('cancel', '撤', '删', 'del', 'delete', 'remove'):
            return await self._cancel(kwargs)
        return await self._list()

    async def _add(self, kwargs):
        if self.scheduler is None:
            return '闹钟那条路还没接上，定不了。'
        reason = str(kwargs.get('reason') or '').strip()
        if not reason:
            return '得说清为什么定这个闹钟。'
        try:
            due = _parse_when(self.core, kwargs.get('at'))
            row = await asyncio.to_thread(
                lambda: self.scheduler.add(BOT, due, reason[:500], _op()))
            return (f'定好了：{_hhmm(self.core, due)} 醒一次——{reason}'
                    f'（闹钟 {row["id"][:8]}）。')
        except LifeError as exc:
            return f'没定成（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没定成：{exc!r}'[:300]

    async def _cancel(self, kwargs):
        if self.scheduler is None:
            return '闹钟那条路还没接上，撤不了。'
        target = str(kwargs.get('wake_id') or '').strip()

        def pending():
            with self.core.store.read() as db:
                return [dict(r) for r in db.execute(
                    "SELECT * FROM wakes WHERE status='pending' AND source='bot' "
                    "ORDER BY due_at")]

        try:
            rows = await asyncio.to_thread(pending)
            if not rows:
                return '手上没有自己定的闹钟。'
            if target in ('', 'all', '*', '全部'):
                done = 0
                for row in rows:
                    try:
                        await asyncio.to_thread(
                            lambda rid=row['id']: self.scheduler.cancel(BOT, rid))
                        done += 1
                    except LifeError:
                        continue
                return f'撤掉了自己定的 {done} 个闹钟。'
            hit = [r for r in rows if r['id'].startswith(target)]
            if not hit:
                return f'没找到这个闹钟：{target}。现有的：' + '；'.join(
                    f'{r["id"][:8]} {_hhmm(self.core, r["due_at"])} {r["reason"][:20]}'
                    for r in rows)
            if len(hit) > 1:
                return '这个编号对上好几个闹钟，写长一点。'
            row = hit[0]
            await asyncio.to_thread(lambda: self.scheduler.cancel(BOT, row['id']))
            return f'撤掉了：{_hhmm(self.core, row["due_at"])} {row["reason"][:30]}'
        except LifeError as exc:
            return f'没撤成（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没撤成：{exc!r}'[:300]

    async def _list(self):
        try:
            def rows():
                with self.core.store.read() as db:
                    return [dict(r) for r in db.execute(
                        "SELECT * FROM wakes WHERE status='pending' ORDER BY due_at LIMIT 20")]

            items = await asyncio.to_thread(rows)
            if not items:
                return '现在一个待办的闹钟都没有。'
            lines = ['待办的闹钟：']
            for row in items:
                lines.append(f'- {_hhmm(self.core, row["due_at"])} {row["reason"]}'
                             f'（{row["source"]}，{row["id"][:8]}）')
            return '\n'.join(lines)
        except Exception as exc:
            return f'看不了：{exc!r}'[:300]


@dataclass
class FinishTool(FunctionTool):
    """一件日程真做完了，标掉它。"""

    name: str = 'life_finish'
    description: str = (
        '一件日程真做完了，就用它标掉——写清你到底干了什么。'
        '标完这条会从待办里收进「已归档」，日程列表上不再挂着。'
        '优先使用本次看板的编号；也可给出唯一标题。'
        '注意：没真做就别标。宁可让它挂着，也别为了好看把没干的标成完成。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'title': {'type': 'string', 'description': '哪一件，比如「围棋入门的下法」'},
            'record_id': {'type': 'string', 'description': '给本次书架展示的完整编号'},
            'note': {'type': 'string', 'description': '干了什么、拿到什么，一两句'},
            'outcome_ref': {'type': 'string', 'description': '可选：这次独处里成功保存的成果编号（保存作品时返回的那 8 位）。可不填。'},
            'journal': {'type':'string','description':'可选。想保留的第一人称随记，与完成同轮写入。'},
            'unfinished': {'type':'string','description':'留给下一次的念头'},
            'importance': {'type':'integer','minimum':1,'maximum':5},
        },
        'required': ['note'],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，标不了。'
        note = str(kwargs.get('note') or '').strip()
        if not note:
            return '得写清干了什么才标完成——空口说做完了不算。'
        try:
            def find():
                rows = [r for r in self.core.records('schedule')
                        if (r.get('payload') or {}).get('status') == 'planned']
                rid = str(kwargs.get('record_id') or '').strip()
                if rid:
                    key = resolve(context,rid)
                    return next((r for r in rows if (r['id'],r['revision'])==key),None)
                want = str(kwargs.get('title') or '').strip()
                if not want:
                    return None
                exact = [r for r in rows if (r['payload'].get('title') or '') == want]
                if len(exact) == 1:
                    return exact[0]
                fuzzy = [r for r in rows
                         if want in (r['payload'].get('title') or '')
                         or (r['payload'].get('title') or '') in want]
                return fuzzy[0] if len(fuzzy) == 1 else None

            target = await asyncio.to_thread(find)
            if target is None:
                return '没找到对得上的待办日程。先用 life_board 看一眼有哪些还在挂着。'
            outcome_id = None
            ref = str(kwargs.get('outcome_ref') or '').strip().lower()
            if ref:
                inner = getattr(context, 'context', None)
                wid = str(getattr(inner, 'wake_id', '') or '')
                def find_out():
                    with self.core.store.read() as db:
                        return db.execute(
                            "SELECT id FROM outcomes WHERE lower(id) LIKE ? AND status='succeeded' "
                            "AND wake_id=? LIMIT 1", (ref + '%', wid)).fetchone()
                try:
                    hit = await asyncio.to_thread(find_out)
                except Exception:
                    hit = None
                if not hit:
                    return f'没找到这个成果编号：{ref}（或者不是这次独处保存成功的）。可以不填 outcome_ref，或者用对编号。'
                outcome_id = hit[0]
            payload = dict(target['payload'], status='done', done_note=note)
            if outcome_id:
                payload['outcome_refs'] = [outcome_id]
            def commit():
                with self.core.store.atomic():
                    row=self.core.put(BOT,'schedule',payload,_op(),target['id'],target['revision'])
                    self.core.archive(BOT,row['id'],row['revision'],True,_op())
                    if kwargs.get('journal'):
                        today=local_day(self.core.clock(),self.core.profile()['timezone'])
                        self.core.put(BOT,'journal',dict(day=today,level='note',text=kwargs['journal'],
                            unfinished=kwargs.get('unfinished',''),importance=kwargs.get('importance'),topic=payload['topic_id'],
                            tool=payload.get('tool',''),checkpoint={'schedule_id':row['id'],'wake_id':getattr(getattr(context,'context',None),'wake_id','')}),
                            f"finish:{row['id']}:{row['revision']}")
            await asyncio.to_thread(commit)
            tail='，已归档'+('并写下手札' if kwargs.get('journal') else '')
            return f'标完了：「{payload.get("title")}」算做完了{tail}。'
        except LifeError as exc:
            return f'没标成（{exc.code}）：{exc.message}'
        except Exception as exc:
            return f'没标成：{exc!r}'[:300]


@dataclass
class ReadTool(FunctionTool):
    """材料里只给了索引，想看全文就翻这一条。"""

    name: str = 'life_read'
    description: str = (
        '用本次索引或 life_board 出示的完整编号翻生活手札或日程，不读取外部日记。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'record_id': {'type': 'string', 'description': '索引里方括号中的编号'},
        },
        'required': ['record_id'],
    })
    core: Any = None

    async def call(self, context, **kwargs) -> str:
        if self.core is None:
            return '生活核心没接上，翻不了。'
        rid = str(kwargs.get('record_id') or '').strip().strip('[]#')
        if not rid:
            return '得给个编号。'

        key = resolve(context,rid)
        if not key: return 'denied: 请用本次书架编号'
        def find():
            with self.core.store.read() as db:
                return self.core._record(db,key[0])
        try: row = await asyncio.to_thread(find)
        except LifeError: return 'missing: 记录不存在'
        if row['revision'] != key[1] or (row['archived'] and row['payload'].get('status')!='done'):
            return 'stale: 记录已变化'
        body = row.get('payload') or {}
        kind = row.get('kind')
        if kind == 'journal':
            head = f"手札 · {body.get('day')}"
            text = str(body.get('text') or '')
            if body.get('unfinished'):
                text += f"\n（还没做完的：{body['unfinished']}）"
            media = body.get('media') or []
            if media:
                # 2026-12-25：翻旧手札时把附件和排版一并交代清楚——
                # 她看不见页面，只能靠这句话知道自己的图排在哪儿。
                from .journal_media import describe, review
                text += f"\n（附件 {len(media)} 个：{describe(media)}）"
                layout = review(str(body.get('text') or ''), len(media))
                if layout:
                    text += '\n' + layout
        elif kind == 'schedule':
            head = f"日程 · {body.get('day')} {body.get('at') or ''}"
            text = str(body.get('title') or '') + ' · ' + str(body.get('status'))
            if body.get('done_note'): text += ' · ' + str(body['done_note'])
            if body.get('how'):
                text += f"\n要做：{body['how']}"
            if body.get('tool'):
                text += f"\n打算用：{body['tool']}"
            if body.get('note'):
                text += f"\n备注：{body['note']}"
        else:
            head = str(kind)
            text = str(body.get('text') or body.get('title') or '')
        out = f"ok: {head}\n{text}"[:3000]
        try:
            note = await asyncio.to_thread(self._note_read, row, context)
            if note: out += '\n' + note
        except Exception:
            pass
        return out

    def _note_read(self, row, context):
        """2026-12-15（5.3）：同一版本读了又读，就给一句提示（不禁止再读）。"""
        inner = getattr(context, 'context', None)
        sid = str(getattr(inner, 'session_id', '') or '')
        rid, rev = row['id'], int(row.get('revision') or 0)
        now = self.core.clock()
        with self.core.store.transaction() as db:
            same = db.execute('SELECT count(*) FROM read_log WHERE record_id=? AND revision=? AND session_id=?',
                              (rid, rev, sid)).fetchone()[0]
            day = db.execute('SELECT count(*) FROM read_log WHERE record_id=? AND revision=? AND at>=?',
                             (rid, rev, now - 86400000)).fetchone()[0]
            db.execute('INSERT INTO read_log(record_id,revision,session_id,at) VALUES(?,?,?,?)',
                       (rid, rev, sid, now))
        n_same, n_day = same + 1, day + 1
        if n_same >= 3:
            return f'【阅读提示】本次独处已经读过这条 {n_same} 次，内容没有更新。如无必要，可参考前面看过的内容，或者做点别的。'
        if n_day >= 5:
            return f'【阅读提示】这一版 24 小时内已经读过 {n_day} 次，内容没有更新。'
        if n_same == 2:
            return '【阅读提示】本次独处已经读过这条 1 次。'
        return ''


def issue(refs,row):
    for tag, key in refs.items():
        if key == (row['id'],row['revision']): return tag
    tag = ('P' if row['kind']=='schedule' else 'J') + str(len(refs)+1)
    refs[tag] = (row['id'],row['revision'])
    return tag


def resolve(context,tag):
    return getattr(getattr(context,'context',None),'refs',{}).get(str(tag).strip('[]# '))


@dataclass
class FocusTool(FunctionTool):
    name: str = 'life_focus'
    description: str = '只改变主动想起的机会。等待不设置闹钟，放下也不取消已有提醒。'
    parameters: dict = field(default_factory=lambda:{'type':'object','properties':{
        'record_id':{'type':'string','description':'本次书架编号'},
        'mode':{'type':'string','enum':['open','waiting','parked','closed']},
        'until':{'type':'string','description':'waiting 时必填，例如 +2h 或 2027-01-01 14:00'}},
        'required':['record_id','mode']})
    core: Any = None

    async def call(self, context, **kw):
        key = resolve(context,kw.get('record_id'))
        if not key: return '请先查书架编号'
        try:
            mode = kw.get('mode')
            until = _parse_when(self.core,kw.get('until')) if mode=='waiting' and kw.get('until') else None
            versions = context.context.focus_versions
            result = await asyncio.to_thread(self.core.focus,BOT,record_id=key[0],expected_revision=key[1],
                focus_version=versions.get(key[0],0),mode=mode,resume_ms=until,op_id=_op())
            versions[key[0]] = result['version']
            return '已调整牵挂；没有改变闹钟或日程。'
        except LifeError as exc: return exc.message


@dataclass
class ReviseTool(FunctionTool):
    name: str = 'life_revise'
    description: str = '按本次编号修改原日程，不复制。可改期、暂缓、取消、恢复；完成用 life_finish。'
    parameters: dict = field(default_factory=lambda:{'type':'object','properties':{
        'record_id':{'type':'string'},'status':{'type':'string','enum':['planned','deferred','cancelled']},
        'day':{'type':'string','description':'YYYY-MM-DD'},'at':{'type':'string','description':'HH:MM，空串移除时间'},
        'tool':{'type':'string','description':'更换工具偏好或 auto'},'how':{'type':'string'},'note':{'type':'string'},'topic_id':{'type':'string'},'action_id':{'type':'string'}},
        'required':['record_id','status']})
    core: Any = None

    async def call(self, context, **kw):
        key = resolve(context,kw.get('record_id'))
        if not key: return '请先查书架编号'
        def revise():
            with self.core.store.read() as db: row = self.core._record(db,key[0])
            if row['kind']!='schedule' or row['payload']['status']=='done' or kw.get('status') not in ('planned','deferred','cancelled'):
                raise LifeError('INVALID_RECORD','不是可改的日程')
            body = dict(row['payload'])
            body.update({k:kw[k] for k in ('day','at','status','tool','how','note','topic_id','action_id') if k in kw})
            return self.core.put(BOT,'schedule',body,_op(),key[0],key[1])
        try:
            row = await asyncio.to_thread(revise)
            return '日程已更新：'+issue(context.context.refs,row)
        except LifeError as exc: return exc.message


@dataclass
class RestTool(WakeTool):
    name: str = 'life_rest'
    description: str = '自选休息 1–240 分钟，结束本轮并暂停空闲唤醒。明确提醒和直接来信不受影响。'
    parameters: dict = field(default_factory=lambda:{'type':'object','properties':{'minutes':{'type':'integer','minimum':1,'maximum':240}},'required':['minutes']})

    async def call(self,context,**kwargs):
        if self.scheduler and await asyncio.to_thread(self.scheduler.rest_free_time,kwargs.get('minutes')):
            return 'rest_scheduled'
        return '未安排休息'


def build_tools(core, scheduler=None):
    """一次装齐。scheduler 没传就只是定不了闹钟，别的栏照样能写。"""
    from .continuity import InterestTool,ProgressTool
    return [InterestTool(core=core),ProgressTool(core=core),FocusTool(core=core), ReviseTool(core=core), BoardTool(core=core),
            ReadTool(core=core),
            PlanTool(core=core),
            FinishTool(core=core),
            RuleTool(core=core),
            TopicTool(core=core),
            WakeTool(core=core, scheduler=scheduler)]
