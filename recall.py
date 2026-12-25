"""把"我最近独自醒着做过什么"塞进每一轮对话。

为什么要有这个：唤醒是另一条链路，它醒着的时候写的手札、标掉的日程、
主动说的那句话，都不在普通会话的上下文里。用户接着一说话，接话的那个它
对这些一无所知——"我什么时候做的？"，出戏就出在这儿。

试过直接往 conversation history 里插两条消息，能插进去、也确实读得到，
但 AstrBot 每轮收尾会用 messages_to_save 重写整段 history，插的会被冲掉
（2026-12-11 实测：80 条时还在，88 条时没了）。所以改成钩子注入：
每轮现取现拼，不进历史，也就不怕被重写。
"""
import json

MAX_JOURNAL = 1
CLIP = 110


def _clip(value, limit):
    text = '' if value is None else str(value).replace('\n', ' ').strip()
    return text if len(text) <= limit else text[:limit] + '…'


def recent_block(core, limit_hours=36):
    """近况：最近写的手札 + 今天的日程 + 最近主动说过的话。读不到就返回空。"""
    if core is None:
        return ''
    try:
        profile = core.profile()
        with core.store.read() as db:
            records = [{'kind': r['kind'], 'payload': json.loads(r['payload'])}
                       for r in db.execute(
                           'SELECT kind,payload,v.created_at FROM revisions v JOIN records r '
                           'ON r.id=v.record_id AND r.revision=v.version '
                           "WHERE r.archived=0 AND r.kind IN('journal','schedule') "
                           "AND (r.kind='schedule' OR r.id IN (SELECT record_id FROM journal_owner WHERE persona=?)) "
                           'AND v.created_at>=? ORDER BY v.created_at DESC LIMIT 40',
                           (core.diary_persona(),core.clock()-int(limit_hours*3600000)))]
    except Exception:
        return ''

    now_ms = core.clock()
    lines = []

    journals = [r['payload'] for r in records if r['kind'] == 'journal'
                and isinstance(r['payload'], dict) and r['payload'].get('source')=='bot_note' and r['payload'].get('text')]
    if journals:
        lines.append('【你最近自己写的】')
        for body in journals[:MAX_JOURNAL]:
            lines.append('- ' + _clip(body.get('text'), CLIP))

    today = None
    try:
        from .domain import local_day
        today = local_day(now_ms, profile['timezone'])
    except Exception:
        pass
    plans = [r['payload'] for r in records
             if r['kind'] == 'schedule' and isinstance(r['payload'], dict)
             and (not today or r['payload'].get('day') == today)]
    if plans:
        lines.append('【今天排的】')
        for body in plans[:1]:
            at = f"{body['at']} " if body.get('at') else ''
            lines.append(f"- {at}{_clip(body.get('title'), 40)}（{body.get('status')}）")
            if body.get('tool'):
                lines.append(f"  打算用：{_clip(body['tool'], 60)}")


    if not lines:
        return ''
    return ('<!--life:recent-->\n'
            '【这是你自己那条线的近况，不是他说的】\n'
            + '\n'.join(lines)
            + '\n（想起来了就接着聊，别照着念，也别提"上下文""注入"这类词。）')

LIVE_STATES = ('running', 'review')
PROGRESS_WORDS = ('怎么样了', '进度', '做到哪', '忙什么', '在忙什么')


def progress_block(core):
    """当前这一件事与已确认进度。只读；没有在办的事就返回空。

    只取一条（最新更新的在办活动），不列全部，免得把私人活动摊开。
    只用已落库的事件与断点说话——没写进事件的一律不算做过。
    """
    if core is None:
        return ''
    try:
        app = core.activities
        rows = app.list(20)
    except Exception:
        return ''
    if not rows:
        return ''
    live = [r for r in rows if str(r.get('state')) in LIVE_STATES]
    if not live:
        return ''
    row = live[0]
    aid = str(row.get('id') or '')
    if not aid:
        return ''
    try:
        events = app.history(aid)
    except Exception:
        events = []
    confirmed = [e for e in events if str(e.get('kind')) in ('started', 'checkpoint', 'completed')]
    step = None
    try:
        cp = json.loads(row.get('checkpoint') or '{}')
        if isinstance(cp, dict):
            step = cp.get('step')
    except Exception:
        step = None

    lines = ['【你手上正做着的这件事，不是他说的】']
    lines.append('- 在做：' + _clip(row.get('title'), 60))
    state = str(row.get('state'))
    lines.append('- 状态：' + ('暂停待复核' if state == 'review' else '进行中'))
    if isinstance(step, int) and not isinstance(step, bool):
        lines.append('- 已确认到第 %d 步（有断点落库才算）' % step)
    elif confirmed:
        lines.append('- 已确认 %d 个动作，还没写断点' % len(confirmed))
    else:
        lines.append('- 还没有确认过的进度')
    if state == 'review':
        lines.append('- 上次是中断转复核，不是做完了；说清卡在哪，别默认成功。')
    return ('<!--life:progress-->\n' + '\n'.join(lines) +
            '\n（接着聊就行；没做过的不要说成做过，没完成的不要说成完成。）')

