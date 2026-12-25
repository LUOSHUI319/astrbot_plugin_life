"""这条日程现在能不能干——只读看一眼，不建事项、不动账本。

以前这里还有一条「执行通道」（core.port）：点开始 → 派发 → 调适配器 → 登记凭据。
但那个 port 一直是写死的 UnavailablePort，`is_ready()` 恒为 False，
于是能力页接得再全，点上来说的也是"工具未接入"（望山两次问到）。

2026-12-11 把这套拆了。现在这个模块不真调用任何东西：
日程里写清"打算用哪个工具、干什么"，下一次唤醒时交给 agent——
它在自己的工具集里挑，跟人一样先想"我打算用这个工具干这件事"，再动手。
真跑过了就写手札，那是它自己的账。
"""
from .domain import ADMIN, BOT, SYSTEM, LifeError, local_day, quiet_at


class Execution:
    def __init__(self, core):
        self.core = core

    def condition(self, actor, schedule_id):
        """逐条列出这条日程现在的状态，哪一条卡住就说哪一条。"""
        if actor not in (ADMIN, BOT, SYSTEM):
            raise LifeError('FORBIDDEN', '身份无效', 403)
        with self.core.store.read() as db:
            plan = self.core._record(db, schedule_id)
            if plan['kind'] != 'schedule':
                raise LifeError('INVALID_RECORD', '这不是日程', 400)
            body = plan['payload']
            row = db.execute('SELECT * FROM catalog WHERE id=?', (body['action_id'],)).fetchone()
            cap = self.core._decorate_catalog([dict(row)], db)[0] if row else {}
            p = self.core._profile(db)
            dup = db.execute('SELECT 1 FROM activities WHERE schedule_id=?',
                             (schedule_id,)).fetchone()
        now = self.core.clock()
        today = local_day(now, p['timezone'])
        state = cap.get('state') or 'unbound'
        names = {'bound': '已接入', 'pending': '已指向待检测',
                 'broken': '接入异常', 'unbound': '未接入'}
        where = cap.get('detail') or cap.get('pointer') or ''

        checks = []

        def add(key, ok, label, text):
            checks.append({'key': key, 'ok': bool(ok), 'label': label, 'text': text})

        plan_text = str(body.get('how') or '').strip()
        add('intent', bool(body.get('tool') or plan_text), '打算',
            (str(body.get('tool') or '').strip() + ('：' if body.get('tool') and plan_text else '')
             + plan_text) or '还没写要用什么工具——醒来时它得自己拿主意')
        add('capability', state == 'bound', '能力',
            f'{cap.get("name") or body["action_id"]} · {names.get(state, state)}'
            + (f'（{where}）' if where else ''))
        risk = int(row['risk']) if row else 0
        add('risk', risk == 0, '风险',
            '这个动作不带外部写操作' if risk == 0
            else '带风险的动作只登记，醒来也不做')
        add('enabled', bool(p['enabled']), '生活',
            '已启用' if p['enabled'] else '当前是暂停状态，不会醒来')
        quiet = quiet_at(now, p['timezone'], p['quiet_start'], p['quiet_end'])
        add('quiet', not quiet, '时段',
            '现在不是安静时段' if not quiet
            else f'现在在安静时段（{p["quiet_start"]}–{p["quiet_end"]}）')
        add('window', body['day'] == today, '窗口',
            '日程就在今天' if body['day'] == today
            else f'这条排在 {body["day"]}，那天才会叫它起来干')
        add('duplicate', not dup, '重复',
            '还没干过' if not dup else '已经有过执行登记')
        add('wake', bool(body.get('at')), '提醒',
            f'{body["at"]} 会醒一次' if body.get('at')
            else '没写几点做，只能靠基础唤醒碰上')

        blocker = next((c['key'] for c in checks if not c['ok']), None)
        return {'record_id': schedule_id, 'title': body.get('title', ''),
                'day': body['day'], 'at': body.get('at') or '',
                'tool': body.get('tool') or '', 'how': body.get('how') or '',
                'action_id': body['action_id'], 'capability_state': state,
                'ready': blocker is None, 'blocker': blocker, 'checks': checks}

    def recover(self):
        """Called once on exclusive runtime startup, not on every scheduler tick.

        把上次崩在"已派发"状态的请求标成 unknown，留给人工核对，绝不自动重试。
        现在没有派发这条路了，留着是为了收拾历史遗留的行。
        """
        with self.core.store.transaction() as db:
            rows = db.execute("SELECT id,activity_id FROM requests WHERE status='dispatched'").fetchall()
            for row in rows:
                db.execute("UPDATE requests SET status='unknown' WHERE id=?", (row['id'],))
                db.execute("UPDATE activities SET status='unknown' WHERE id=?", (row['activity_id'],))
            return len(rows)
