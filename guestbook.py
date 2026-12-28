"""留言板：望山留的言，和她回的话。

留言不是安排 —— 不要求她做完什么。
下一次独处时把没看过的留言亮给她看一眼（只看一次），
想回就用 life_guestbook 回一句；回言记在留言下面，面板里一页页摊着看。
"""
import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from astrbot.core.agent.tool import FunctionTool

from .domain import LifeError, text as clean

TZ = 'Asia/Shanghai'


def _when(ms):
    try:
        d = datetime.fromtimestamp(int(ms) / 1000, ZoneInfo(TZ))
    except Exception:
        return ''
    return f'{d.month}.{d.day} {d.hour:02d}:{d.minute:02d}'


def add(core, body, op_id=''):
    """面板上留一条言。"""
    body = clean(body, '留言', 2000)
    now = int(core.clock())
    mid = uuid.uuid4().hex
    with core.store.transaction() as db:
        db.execute('INSERT INTO guestbook(id,body,created_at) VALUES(?,?,?)', (mid, body, now))
    return {'id': mid, 'created_at': now}


def recent(core, limit=40):
    with core.store.read() as db:
        return [dict(r) for r in db.execute(
            'SELECT * FROM guestbook ORDER BY created_at DESC LIMIT ?', (int(limit),))]


def pending(core):
    with core.store.read() as db:
        return [dict(r) for r in db.execute('SELECT * FROM guestbook WHERE shown_at=0 ORDER BY created_at')]


def wake_block(core):
    """没看过的留言 → 一段独处材料。看过就记 shown_at，别每一拍都念一遍。"""
    rows = pending(core)
    if not rows:
        return ''
    now = int(core.clock())
    with core.store.transaction() as db:
        db.executemany('UPDATE guestbook SET shown_at=? WHERE id=?', [(now, r['id']) for r in rows])
    lines = ['【望山留的言 · 不是安排，也不用非做什么】']
    for r in rows:
        lines.append(f"· {_when(r['created_at'])}　{r['body']}")
    lines.append('（看看就好。想回就 life_guestbook action=reply 回一条，不想回也可以。）')
    return '\n'.join(lines)


def reply(core, message, text_):
    """她在独处里回一条。一条留言只回一次。"""
    key = str(message or '').strip()
    if not key:
        raise LifeError('INVALID_TEXT', '没说要回哪一条留言——把编号带上。')
    body = clean(text_, '回言', 1200)
    now = int(core.clock())
    with core.store.transaction() as db:
        rows = db.execute('SELECT * FROM guestbook WHERE id=? ORDER BY created_at DESC', (key,)).fetchall()
        if not rows:
            rows = db.execute('SELECT * FROM guestbook WHERE id LIKE ? ORDER BY created_at DESC',
                              (key + '%',)).fetchall()
        if not rows:
            raise LifeError('NOT_FOUND', '留言板上没找到这个编号。')
        if len(rows) > 1:
            raise LifeError('AMBIGUOUS', '这个编号对上了好几条，编号给长一点。')
        row = rows[0]
        if row['reply']:
            raise LifeError('ALREADY', '这条已经回过了。')
        db.execute('UPDATE guestbook SET reply=?, replied_at=? WHERE id=?', (body, now, row['id']))
    return f"回好了 —— {_when(row['created_at'])} 的那一条（{row['body'][:24]}）。"


def remove(core, mid):
    """撤下一条留言。已经给她看过（或回过）的，不让删 —— 那是已经发生过的事了。"""
    key = str(mid or '').strip()
    if not key:
        raise LifeError('INVALID_TEXT', '没说要撤哪一条留言。')
    with core.store.transaction() as db:
        rows = db.execute('SELECT * FROM guestbook WHERE id=?', (key,)).fetchall()
        if not rows:
            rows = db.execute('SELECT * FROM guestbook WHERE id LIKE ?', (key + '%',)).fetchall()
        if not rows:
            raise LifeError('NOT_FOUND', '留言板上没找到这一条。')
        if len(rows) > 1:
            raise LifeError('AMBIGUOUS', '编号对上了好几条，给完整编号。')
        row = rows[0]
        if row['reply'] or row['shown_at']:
            raise LifeError('ALREADY', '这条她已经看过了，撤不下来。')
        db.execute('DELETE FROM guestbook WHERE id=?', (row['id'],))
    return {'id': row['id'], 'deleted': True}


@dataclass
class GuestbookTool(FunctionTool):
    name: str = 'life_guestbook'
    description: str = (
        '留言板：望山留给你的话。它不是安排，不要求你做什么，只是让你看看。'
        ' · action=list：看最近的留言（带编号和你的回言）。'
        ' · action=reply：回一条 —— message 给留言编号（或前几位），text 写你的回言。'
        '一条留言只回一次；回不回、回多少，都由你自己定。'
    )
    parameters: dict = field(default_factory=lambda: {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['list', 'reply']},
        'message': {'type': 'string', 'description': 'reply 用：要回哪一条留言的编号'},
        'text': {'type': 'string', 'description': 'reply 用：你的回言，1200 字以内'},
        'limit': {'type': 'integer', 'description': 'list 看几条，默认 20'},
    }, 'required': ['action']})
    core: Any = None

    def operation(self, action, message='', text='', limit=20):
        if self.core is None:
            return '生活核心没接上。'
        action = str(action or '').strip().lower()
        if action == 'list':
            try:
                n = max(1, min(int(limit or 20), 100))
            except Exception:
                n = 20
            rows = recent(self.core, n)
            if not rows:
                return '留言板上还空着。'
            lines = ['留言板（新的在前）：']
            for r in rows:
                lines.append(f"· 编号 {r['id'][:8]} · {_when(r['created_at'])} · {r['body']}")
                if r['reply']:
                    lines.append(f"　你回过的：{r['reply']}")
            return '\n'.join(lines)
        if action == 'reply':
            return reply(self.core, message, text)
        return 'action 只能是 list / reply。'

    async def call(self, context, **kwargs):
        try:
            return await asyncio.to_thread(self.operation, **kwargs)
        except LifeError as exc:
            return exc.message
