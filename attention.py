"""Attention is separate from the contents and completion status of a record."""
from datetime import datetime
from zoneinfo import ZoneInfo
from .domain import BOT, ADMIN, LifeError, quiet_at

DAY = 86_400_000


def states(db, now):
    out = {}
    for item in db.execute('SELECT * FROM focus_state'):
        row = dict(item)
        if row['mode'] == 'waiting' and row['resume_ms'] <= now:
            row.update(mode='open', resume_ms=None)
        out[row['record_id']] = row
    return out


def change(core, actor, record_id, mode, expected_revision, focus_version, op_id, resume_ms=None):
    with core.store.transaction() as db:
        def write():
            p = core._profile(db)
            if actor != ADMIN and (actor != BOT or p['tier'] < 2 or not p['enabled']):
                raise LifeError('TIER_DENIED', '当前不能调整牵挂', 403)
            old = core._record(db, record_id)
            if old['archived'] or old['kind'] not in ('journal', 'schedule'):
                raise LifeError('INVALID_RECORD', '该记录不能调整牵挂')
            previous = db.execute('SELECT version FROM focus_state WHERE record_id=?', (record_id,)).fetchone()
            if old['revision'] != expected_revision or (previous[0] if previous else 0) != focus_version:
                raise LifeError('REVISION_CONFLICT', '记录或牵挂已变化，请刷新', 409)
            now = core.clock()
            if mode not in ('open', 'parked', 'waiting', 'closed'):
                raise LifeError('INVALID_FOCUS', '未知状态')
            if mode == 'waiting':
                if type(resume_ms) is not int or not now < resume_ms <= now + 366 * DAY:
                    raise LifeError('INVALID_TIME', '请设定未来一年内的时间')
            elif resume_ms is not None:
                raise LifeError('INVALID_TIME', '只有等待可以设置时间')
            db.execute('INSERT INTO focus_state VALUES(?,?,?,?,?) ON CONFLICT(record_id) DO UPDATE SET '
                       'mode=excluded.mode,resume_ms=excluded.resume_ms,version=excluded.version,changed_at=excluded.changed_at',
                       (record_id, mode, resume_ms, focus_version + 1, now))
            core._audit(db, 'focus.'+mode, record_id, actor, {'resume_ms': resume_ms})
            return {'mode': mode, 'version': focus_version + 1, 'resume_ms': resume_ms}
        return core._op(db, op_id, [actor.role,'focus',record_id,mode,resume_ms,expected_revision,focus_version], write)


def update_slot(db, row, actor, p, now):
    """Only a change of timing consumes a new reservation. Keep fired usage."""
    rid, body = row['id'], row['payload']
    old = db.execute('SELECT * FROM plan_slots WHERE record_id=?', (rid,)).fetchone()
    due = None
    if not row['archived'] and body.get('status') == 'planned' and body.get('at'):
        moment = datetime.fromisoformat(body['day']+'T'+body['at']).replace(tzinfo=ZoneInfo(p['timezone']))
        due = int(moment.timestamp()*1000)
    if old and old['due_at'] == due:
        return
    if old:
        if old['due_at'] > now:
            db.execute('UPDATE budgets SET extra_wakes=max(0,extra_wakes-1) WHERE day=?', (old['day'],))
        db.execute('DELETE FROM plan_slots WHERE record_id=?', (rid,))
    db.execute("UPDATE wakes SET status='cancelled' WHERE source='plan' AND dedupe LIKE ? AND status='pending'", ('plan:'+rid+':%',))
    if actor != BOT or due is None or p['tier'] < 4 or due <= now:
        return
    if quiet_at(due, p['timezone'], p['quiet_start'], p['quiet_end']):
        raise LifeError('QUIET_HOURS','该时刻在安静时段内')
    reserve_slot(db, p, body['day'], due)
    db.execute('INSERT INTO plan_slots VALUES(?,?,?)', (rid, due, body['day']))


def reserve_slot(db, p, day, due):
    if db.execute("SELECT 1 FROM wakes WHERE source='bot' AND status!='cancelled' AND abs(due_at-?)<1800000",(due,)).fetchone() or db.execute(
            'SELECT 1 FROM plan_slots WHERE abs(due_at-?)<1800000', (due,)).fetchone():
        raise LifeError('WAKE_SPACING', '两次自主唤醒至少相隔 30 分钟')
    db.execute('INSERT OR IGNORE INTO budgets(day) VALUES(?)', (day,))
    if not db.execute('UPDATE budgets SET extra_wakes=extra_wakes+1 WHERE day=? AND extra_wakes<?', (day,p['max_wakes'])).rowcount:
        raise LifeError('WAKE_LIMIT', '当天自主唤醒额度不足')
