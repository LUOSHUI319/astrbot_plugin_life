"""消息上下文：发出去的那句话、那张图，背后的来路。

独处的时候想到要给谁发消息 —— 画了一张画、写了两句话 ——
聊天窗口里看到的只有图和那两句话；至于"当时我在想什么、为什么发这个"，
以前只有自己知道，过一轮就忘了。

这个模块干两件事：
  1. 记。`life_message_context(action='write')` 把来路写进 chat_context 表。
  2. 挂。那个会话再来消息时，这些来路跟着请求一起给模型看（mark_as_temp，
     不进历史、也不出现在聊天窗口里），24 小时内最多 3 条。

另外还给了个 `read`：看别的会话最近聊了什么 —— 排日程、想话头之前，
先知道这几天大家都在说什么。
"""
import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from astrbot.core.agent.tool import FunctionTool

from .domain import LifeError, text

TTL_MS = 24 * 3600 * 1000   # 来路在这个会话里挂多久
MAX_ITEMS = 3               # 一次最多挂几条
BODY_MAX = 500
ABOUT_MAX = 200
TZ = 'Asia/Shanghai'


def when(ms):
    """12.28 19:40 —— 只说月日和分钟。"""
    try:
        d = datetime.fromtimestamp(int(ms) / 1000, ZoneInfo(TZ))
    except Exception:
        return ''
    return f'{d.month}.{d.day} {d.hour:02d}:{d.minute:02d}'


def add(core, umo, body, about='', wake_id=''):
    """记一条来路。append-only，不改不删。"""
    umo = str(umo or '').strip()
    if not umo:
        raise LifeError('NO_UMO', '没说要发给谁——会话的 umo 是空的。')
    body = text(body, '来路', BODY_MAX)
    about = str(about or '').strip()[:ABOUT_MAX]
    now = int(core.clock())
    cid = uuid.uuid4().hex
    with core.store.transaction() as db:
        db.execute('INSERT INTO chat_context(id,umo,at_ms,about,body,wake_id,created_at) '
                   'VALUES(?,?,?,?,?,?,?)', (cid, umo, now, about, body, str(wake_id or ''), now))
    return {'id': cid, 'umo': umo, 'at_ms': now, 'about': about, 'body': body}


def pending(core, umo, now=None, limit=MAX_ITEMS):
    """这个会话现在该被看到的来路（按时间正序，最多 limit 条）。"""
    umo = str(umo or '').strip()
    if not umo or core is None:
        return []
    now = int(core.clock() if now is None else now)
    with core.store.read() as db:
        rows = db.execute(
            'SELECT id,umo,at_ms,about,body FROM chat_context '
            'WHERE umo=? AND at_ms>=? ORDER BY at_ms DESC, rowid DESC LIMIT ?',
            (umo, now - TTL_MS, int(limit))).fetchall()
    return [dict(r) for r in reversed(rows)]


def recent(core, umo='', limit=20):
    with core.store.read() as db:
        if umo:
            rows = db.execute('SELECT id,umo,at_ms,about,body FROM chat_context '
                              'WHERE umo=? ORDER BY at_ms DESC LIMIT ?', (umo, int(limit))).fetchall()
        else:
            rows = db.execute('SELECT id,umo,at_ms,about,body FROM chat_context '
                              'ORDER BY at_ms DESC LIMIT ?', (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def render(rows):
    """给模型看的那段。开头带个标记，同一轮不重复挂。"""
    if not rows:
        return ''
    lines = ['<!--life:msgctx-->', '【我发出去的消息 · 当时的来路】']
    for r in rows:
        about = (r.get('about') or '').strip()
        head = f'· {when(r["at_ms"])}'
        if about:
            head += f'，发的是：{about}'
        lines.append(head)
        lines.append('  ' + str(r.get('body') or '').replace('\n', '\n  '))
    lines.append('（这段只有自己看得见：聊天窗口里没有它。记起来就好，别复述。）')
    return '\n'.join(lines)


# ---- 读宿主那边的会话（别的会话最近聊了什么）------------------------------

def _clip(value, size):
    value = str(value or '').strip().replace('\n', ' ')
    return value if len(value) <= size else value[:size] + '…'


def _content_text(content):
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                kind = str(item.get('type') or '')
                if kind == 'text':
                    parts.append(str(item.get('text') or ''))
                elif 'image' in kind:
                    parts.append('［图片］')
                elif 'record' in kind or 'audio' in kind:
                    parts.append('［语音］')
                elif 'video' in kind:
                    parts.append('［视频］')
                elif kind:
                    parts.append(f'［{kind}］')
        return ' '.join(x for x in parts if x).strip()
    return str(content or '').strip()


def history_lines(conversation, limit=12):
    """从一条 Conversation 里抠出最近的 user / assistant 发言。"""
    raw = getattr(conversation, 'history', '') or ''
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for record in data:
        if not isinstance(record, dict):
            continue
        role = record.get('role')
        if role not in ('user', 'assistant'):
            continue
        body = _content_text(record.get('content'))
        if body:
            out.append((role, body))
    return out[-int(limit):]


def describe(conversation):
    """一条会话最后说话的时间 + 最后两句话，给 list 用。"""
    lines = history_lines(conversation, 2)
    if not lines:
        return ''
    tail = ' / '.join(('对方：' if r == 'user' else '我：') + _clip(t, 40) for r, t in lines)
    stamp = when((getattr(conversation, 'updated_at', 0) or 0) * 1000)
    return f'{stamp} ｜ {tail}'


@dataclass
class MessageContextTool(FunctionTool):
    name: str = 'life_message_context'
    description: str = (
        '发消息时给它留个来路。'
        '你在独处里想到要给谁发一句话、一张图、一个视频——发之前（或发完）用 write 把'
        '"为什么发这个"写下来：当时在做什么、想到什么、跟谁有关。'
        '它不会出现在聊天窗口里，只会跟着那个会话的上下文被看到；'
        '所以下一轮再聊起来，你自己记得那张图和那两句话是怎么来的。'
        'action=read 反过来用：别的会话（或指定的一个会话）最近聊了什么，先看一眼再决定做什么。'
        'action=list 看有哪几个会话、各自最后聊到哪儿。'
    )
    parameters: dict = field(default_factory=lambda: {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['write', 'read', 'list'],
                   'description': 'write 记来路 / read 看某个会话最近的对话 / list 看有哪些会话'},
        'body': {'type': 'string',
                 'description': 'write 用：这条消息为什么发。第一人称，500 字以内。写具体——当时在做什么、想到谁、想说什么'},
        'about': {'type': 'string',
                  'description': 'write 用：你发出去的是什么（一句话 / 一张画 / 一个视频），留空也行'},
        'umo': {'type': 'string',
                'description': '会话的 umo。write 留空 = 当前这个会话（管理员私聊）；read 留空 = 先看 list'},
        'limit': {'type': 'integer', 'description': 'read 看几条，默认 12；list 看几个会话，默认 12'},
    }, 'required': ['action']})
    core: Any = None
    host: Any = None

    def write(self, umo, body, about=''):
        rec = add(self.core, umo, body, about)
        return (f'记下了（{when(rec["at_ms"])}）：{_clip(rec["body"], 60)}\n'
                f'之后这个会话里会跟着看到这段来路——聊天窗口里看不见。')

    async def _conversations(self, host, umo='', limit=12):
        manager = getattr(host, 'conversation_manager', None)
        if manager is None:
            return None
        try:
            convs = await manager.get_conversations(umo or None)
        except Exception:
            return None
        if not isinstance(convs, (list, tuple)):
            return None
        convs = [c for c in convs if getattr(c, 'history', '')]
        convs.sort(key=lambda c: getattr(c, 'updated_at', 0) or 0, reverse=True)
        return convs[:max(1, min(int(limit or 12), 30))]

    async def list_conversations(self, host, limit=12):
        convs = await self._conversations(host, '', limit)
        if convs is None:
            return '读不到宿主那边的会话（会话管理器没接上）。'
        rows = [c for c in convs if describe(c)]
        if not rows:
            return '还没有能看的会话。'
        lines = ['最近的会话（按最后说话时间排）：']
        for c in rows:
            lines.append(f'· {getattr(c, "user_id", "")} ｜ {describe(c)}')
        lines.append('（要看哪一个，就 read 那个 umo；别的会话里说过什么别带到别的会话去。）')
        return '\n'.join(lines)

    async def read_conversation(self, host, umo, limit=12):
        if not umo:
            return await self.list_conversations(host, limit)
        convs = await self._conversations(host, umo, 3)
        if convs is None:
            return '读不到宿主那边的会话（会话管理器没接上）。'
        if not convs:
            return f'没找到这个会话：{umo}'
        lines = []
        for c in convs[:1]:
            msgs = history_lines(c, limit)
            if not msgs:
                continue
            stamp = when((getattr(c, 'updated_at', 0) or 0) * 1000)
            lines.append(f'〔{getattr(c, "user_id", umo)} · 最近 {len(msgs)} 条 · 最后说话 {stamp}〕')
            for role, body in msgs:
                lines.append(('对方：' if role == 'user' else '我：') + _clip(body, 200))
        if not lines:
            return '这个会话里还没有对话。'
        return '\n'.join(lines)

    async def call(self, context, **kwargs):
        inner = getattr(context, 'context', None)
        event = getattr(inner, 'event', None)
        host = getattr(inner, 'context', None) or self.host
        action = str(kwargs.get('action') or '').strip().lower()
        umo = str(kwargs.get('umo') or '').strip()
        limit = kwargs.get('limit') if isinstance(kwargs.get('limit'), int) else 12
        try:
            if action == 'write':
                if self.core is None:
                    return '生活核心没接上，记不了。'
                if not self.core.profile().get('enabled'):
                    return '生活现在是暂停的，先不记。'
                runtime = getattr(self.core, 'runtime', {}) or {}
                target = (umo or str(getattr(event, 'unified_msg_origin', '') or '')
                          or str(runtime.get('owner_umo') or ''))
                if not target:
                    return '不知道这是发给谁的会话——请在 umo 里填上。'
                return await asyncio.to_thread(self.write, target, kwargs.get('body'), kwargs.get('about'))
            if action == 'list':
                return await self.list_conversations(host, limit)
            if action == 'read':
                return await self.read_conversation(host, umo, limit)
            return 'action 只能是 write / read / list。'
        except LifeError as exc:
            return exc.message
        except Exception as exc:  # noqa: BLE001 - 工具里出错要回一句话，别炸掉整趟独处
            return f'没成：{type(exc).__name__}'
