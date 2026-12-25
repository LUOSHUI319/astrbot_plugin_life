"""一次独处里实际做成了什么——把工具结果和成果挂在一行里。

2026-12-15 第五轮起的表。只记：哪次唤醒、哪条日程，用什么工具，做成了什么（或没做成、没授权）。
不存正文、不存二进制、不存密钥；外部工具的原始输出也不往这里写（截断 ≠ 摘要）。
"""
import json
from .core import uid
from .domain import LifeError

# 读一读、看一看的，不算成果，不记
READ_ONLY = frozenset(('life_board', 'life_read', 'life_choose_activity', 'life_tool_list',
                       'life_tool_open', 'life_rest', 'life_focus', 'life_interest',
                       'life_progress', 'life_topic', 'life_rule'))
OK = ('returned', 'ok')


def _clip(value, limit=200):
    text = '' if value is None else str(value).replace('\n', ' ').strip()
    return text if len(text) <= limit else text[:limit] + '…'


def record_in_db(db, core, *, key='', wake_id='', session_id='', schedule_id='',
                 schedule_revision=0, persona='', tool_name='', tool_key='',
                 kind='', status='', summary='', artifact=None):
    """在已经打开的事务里写一行结果。key 是稳定业务标识，重复提交只算一次。"""
    if key:
        row = db.execute('SELECT id,tool_name,kind,status,summary FROM outcomes WHERE op_key=?', (key,)).fetchone()
        if row:
            if (row['tool_name'] == tool_name and row['kind'] == kind and row['status'] == status
                    and row['summary'] == _clip(summary)):
                return row['id']
            raise LifeError('IDEMPOTENCY_CONFLICT', '同一个操作编号却对应不同的内容，已拒绝重复写入')
    oid = uid()
    db.execute('INSERT INTO outcomes(id,op_key,wake_id,session_id,schedule_id,schedule_revision,'
               'persona,tool_name,tool_key,kind,status,summary,artifact,created_at) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (oid, str(key or ''), wake_id, session_id, schedule_id, int(schedule_revision or 0),
                persona, tool_name, tool_key, kind, status, _clip(summary),
                json.dumps(artifact or {}, ensure_ascii=False), core.clock()))
    return oid


def record(core, **kw):
    if core is None:
        return ''
    with core.store.transaction() as db:
        return record_in_db(db, core, **kw)


def record_tool(core, frame, name, params, output, status, holder=None, call_id=''):
    """在 agent_tools 调完一个工具之后记一行。

    life_studio 的保存由它自己在同一个事务里记（见 studio.py），这里不重复记。
    外部工具只记结构化状态，不存输出原文——截断不等于摘要。
    """
    if core is None or not isinstance(frame, dict):
        return ''
    if name in READ_ONLY or name == 'life_studio':
        return ''
    out = str(output or '')
    anchor = frame.get('anchor') or {}
    persona = str(getattr(core, 'resolved_persona', '') or '')

    if name == 'life_wake':
        kind = 'reminder'
        if out.startswith(('定好了', '撤掉了')):
            return record(core, kind='reminder', status='succeeded', summary=out,
                          wake_id=str(frame.get('wake_id') or ''), session_id=str(frame.get('session_id') or ''),
                          persona=persona, tool_name='life_wake', tool_key='life')
        return record(core, kind='reminder', status='failed', summary=out,
                      wake_id=str(frame.get('wake_id') or ''), session_id=str(frame.get('session_id') or ''),
                      persona=persona, tool_name='life_wake', tool_key='life')
    if name == 'life_search':
        kind, tool_key = 'search', 't:search'
    elif name == 'life_api_call':
        cap = str(params.get('capability') or '').strip()
        if not cap:
            return ''
        kind, tool_key = 'api', 'a:' + cap
    elif name == 'life_package_run':
        tool_key = str(params.get('key') or '').strip()
        if not tool_key:
            return ''
        kind = 'package'
    elif name.startswith('life_'):
        return ''      # 其它 life_* 有自己的业务表，不重复记
    else:
        kind = 'tool'
        tool_key = str((holder or {}).get('mounted', {}).get(name) or '')

    final = str(status or '')
    if final in OK:
        final = 'returned_unverified'   # 没抛错 ≠ 这件事做成了
    if final == 'returned_unverified':
        summary = f'{name} 已返回，结果未确认（输出 {len(out)} 字符）'
    else:
        summary = f'{name} {final}'
    # 2026-12-15（5.3）：调用编号只在一次模型请求里唯一，必须带上会话和唤醒
    key = (f"call:{frame.get('session_id') or ''}:{frame.get('wake_id') or ''}:{call_id}") if call_id else ''
    return record(core, key=key, wake_id=str(frame.get('wake_id') or ''),
                  session_id=str(frame.get('session_id') or ''),
                  schedule_id=str(anchor.get('id') or ''),
                  schedule_revision=int(anchor.get('revision') or 0),
                  persona=persona, tool_name=str(name or ''), tool_key=tool_key,
                  kind=kind, status=final, summary=summary)


def recent_actions(core, limit=5):
    """最近发生过的行动记录（含失败、被拒、未确认）。"""
    try:
        with core.store.read() as db:
            rows = db.execute('SELECT kind,status,summary,artifact,tool_name,created_at FROM outcomes '
                              'ORDER BY created_at DESC, rowid DESC LIMIT ?', (int(limit),)).fetchall()
        return [dict(kind=r[0], status=r[1], summary=r[2], artifact=json.loads(r[3] or '{}'),
                     tool_name=r[4], created_at=r[5]) for r in rows]
    except Exception:
        return []


def recent_artifacts(core, limit=5):
    """最近确认成功的成果（有 artifact 的）。"""
    try:
        with core.store.read() as db:
            rows = db.execute("SELECT kind,summary,artifact,tool_name,created_at FROM outcomes "
                              "WHERE status='succeeded' ORDER BY created_at DESC, rowid DESC LIMIT ?",
                              (int(limit),)).fetchall()
        return [dict(kind=r[0], summary=r[1], artifact=json.loads(r[2] or '{}'),
                     tool_name=r[3], created_at=r[4]) for r in rows]
    except Exception:
        return []


def recent(core, limit=5):
    return recent_actions(core, limit)


def continuity_block(core, frame, mode='C'):
    """给下一次醒来一点“上次做到哪儿”的线索。只读、少量、不是命令。

    C（最大限度自主）只报数量不摊内容；A/B 才给标题和时间。
    实际作品数量用数据库 COUNT，不用 LIMIT 之后的列表长度。
    """
    if core is None or not isinstance(frame, dict):
        return ''
    anchor_id = str((frame.get('anchor') or {}).get('id') or '')
    plans = []
    for row in list(frame.get('recent') or []) + list(frame.get('future') or []):
        if row.get('kind') != 'schedule' or row.get('id') == anchor_id:
            continue
        body = row.get('payload') or {}
        if body.get('status') == 'planned':
            plans.append(body)
    plans.sort(key=lambda b: (str(b.get('day') or ''), str(b.get('at') or '99:99')))
    try:
        with core.store.read() as db:
            total = int(db.execute('SELECT COUNT(DISTINCT title) FROM drafts').fetchone()[0] or 0)
            drafts = [(r[0], int(r[1] or 0)) for r in db.execute(
                'SELECT title, MAX(version) FROM drafts GROUP BY title '
                'ORDER BY MAX(written_at) DESC LIMIT 2')]
            goods = [r[0] for r in db.execute(
                "SELECT summary FROM outcomes WHERE status='succeeded' "
                'ORDER BY created_at DESC, rowid DESC LIMIT 2')]
            try:
                row = db.execute("SELECT note, updated_at FROM wake_progress "
                                 "WHERE status IN ('time_limit','step_limit') AND note<>'' "
                                 'ORDER BY updated_at DESC LIMIT 1').fetchone()
                unfinished = (row[0], row[1]) if row else None
            except Exception:
                unfinished = None
    except Exception:
        return ''
    if unfinished and unfinished[1] < (frame.get('now') or 0) - 2 * 86400000:
        unfinished = None
    if not plans and not total and not unfinished:
        return ''
    if mode in ('A', 'B'):
        lines = ['【上次留下的 · 不是指令，要不要接着做你自己决定】']
        if unfinished:
            lines.append('- ' + unfinished[0])
        for title, ver in drafts:
            lines.append(f'- 作品架上最近的一份：《{title}》v{ver}')
        if total > len(drafts):
            lines.append(f'- 作品架一共 {total} 份作品。')
        for summary in goods[:2]:
            lines.append(f'- 最近做成的事：{_clip(summary, 80)}')
        for body in plans[:3]:
            at = (str(body.get('at')) + ' ') if body.get('at') else ''
            lines.append(f"- 还没做的安排：{body.get('day')} {at}{_clip(body.get('title'), 60)}")
        return '\n'.join(lines)
    parts = []
    if plans:
        parts.append(f'{len(plans)} 件还没做的安排')
    if total:
        parts.append(f'作品架上 {total} 份作品')
    if unfinished:
        parts.append('1 件上次没做完的事')
    return '【上次留下的 · 只是数量，想看自己去翻】' + '、'.join(parts) + '。'
