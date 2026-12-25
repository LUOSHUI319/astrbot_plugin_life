"""Persistent, leased wakeups. Only T0/T1 receive plugin-selected tasks."""
import asyncio
from datetime import datetime, timedelta
import json
import random
from zoneinfo import ZoneInfo

from .core import uid, digest
from .attention import reserve_slot
from .domain import ADMIN, BOT, SYSTEM, LifeError, canonical, local_day, quiet_at, text


class Scheduler:
    def __init__(self, core, thinker=None):
        self.core = core
        # 由插件在 initialize 时注入；None 表示工具层还没接，走旧的记账逻辑。
        self.thinker = thinker
        # 心跳（本地补丁 2026-12-12）：一直醒着，每分钟一拍，自己找事做。
        # 关掉时完全退回 0.2.0 原行为：15 秒扫一遍，只有到点的唤醒才会真的醒。
        self.heartbeat_on = False
        self.heartbeat_interval = 60
        self._cached_plan = None
        self._running = None

    def rest_free_time(self,minutes):
        if type(minutes) is not int or not 1<=minutes<=240:return False
        with self.core.store.transaction() as db:
            p=self.core._profile(db)
            if not p['enabled']:return False
            until=self.core.clock()+minutes*60000
            db.execute("INSERT INTO metadata(key,value) VALUES('solo_rest_until',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(until),))
        return True

    @staticmethod
    def _resting(db,p,now):
        row=db.execute("SELECT value FROM metadata WHERE key='solo_rest_until'").fetchone()
        return bool(row and int(row[0])>now)

    def add(self, actor, due_at, reason, op_id):
        if actor not in (ADMIN, BOT): raise LifeError('FORBIDDEN', '身份无效', 403)
        text(reason, '唤醒原因', 500)
        now = self.core.clock()
        if type(due_at) is not int or not now <= due_at <= now + 30 * 86400000:
            raise LifeError('INVALID_WAKE', '唤醒应在现在到未来 30 天之间')
        with self.core.store.transaction() as db:
            def apply():
                p = self.core._profile(db)
                if actor == BOT and p['tier'] < 4: raise LifeError('TIER_DENIED', '当前档位不能自行加唤醒', 403)
                if quiet_at(due_at, p['timezone'], p['quiet_start'], p['quiet_end']):
                    raise LifeError('QUIET_HOURS', '处于安静时段')
                day = local_day(due_at, p['timezone'])
                if actor == BOT:
                    reserve_slot(db,p,day,due_at)
                wake_id = uid()
                db.execute('INSERT INTO wakes(id,dedupe,source,due_at,window_end,reason,created_at) VALUES(?,?,?,?,?,?,?)',
                           (wake_id, 'op:' + op_id, 'bot' if actor == BOT else 'manual', due_at, due_at + 900000, reason, now))
                self.core._audit(db, 'wake.created', wake_id, actor, {'due_at': due_at})
                return {'id': wake_id, 'due_at': due_at, 'status': 'pending'}
            return self.core._op(db, op_id, ['wake', actor.role, due_at, reason], apply)

    def cancel(self, actor, wake_id):
        with self.core.store.transaction() as db:
            row = db.execute('SELECT * FROM wakes WHERE id=?', (wake_id,)).fetchone()
            if not row: raise LifeError('NOT_FOUND', '唤醒不存在', 404)
            p = self.core._profile(db)
            if actor != ADMIN and not (actor == BOT and p['tier'] >= 4 and row['source'] == 'bot'):
                raise LifeError('FORBIDDEN', '只能取消有权管理的唤醒', 403)
            if row['status'] == 'cancelled': return {'status': 'cancelled'}
            if row['status'] != 'pending': raise LifeError('INVALID_TRANSITION', '唤醒已经发生或结束', 409)
            db.execute("UPDATE wakes SET status='cancelled' WHERE id=?", (wake_id,))
            if row['source']=='bot':
                day = local_day(row['due_at'],p['timezone'])
                db.execute('UPDATE budgets SET extra_wakes=max(0,extra_wakes-1) WHERE day=?',(day,))
            self.core._audit(db, 'wake.cancelled', wake_id, actor, {})
            return {'status': 'cancelled'}

    def ensure_base(self):
        p = self.core.profile()
        if not p['enabled']: return
        if p['wake_mode'] == 'interval':
            # 2026-12-15（5.3）：间隔唤醒就是 beat() 的 tick，不再另外生成 base 唤醒。
            # 顺手把以前残留的 base（pending/cancelled）清掉，免得 claim 又捡起来跑一遍。
            with self.core.store.transaction() as db:
                db.execute("DELETE FROM wakes WHERE source='base' AND status IN('pending','cancelled')")
            return
        now = self.core.clock()
        tz = ZoneInfo(p['timezone'])
        today = datetime.fromtimestamp(now / 1000, tz).date()
        from .planning import slots
        key=(today,p['revision'])
        if not self._cached_plan or self._cached_plan[0]!=key:
            days=[today+timedelta(days=i) for i in (-1,0,1)]
            result=[]
            for d in days:
                try:result.extend(slots(p,d))
                except LifeError as exc:
                    if exc.code!='WINDOW_FULL':raise
                    if d>=today:
                        import logging
                        logging.getLogger(__name__).warning('%s',exc.message)
            self._cached_plan=(key,sorted(set(result)))
        with self.core.store.transaction() as db:
            if self.core._profile(db)['revision']!=p['revision']:return
            for day in (today, today + timedelta(days=1)):
                midnight = datetime.combine(day, datetime.min.time(), tzinfo=tz)
                stop=int((midnight+timedelta(days=1)).timestamp()*1000)
                # dedupe 不带 revision：以前带，于是改个档位/开关就整套重排一遍，
                # 同一个时刻排出两条（2026-12-11 实测踩到，pending 翻倍）。
                start = int(midnight.timestamp() * 1000)
                finished={r[0] for r in db.execute("SELECT due_at FROM wakes WHERE source='base' AND status NOT IN ('pending','cancelled') AND due_at>=? AND due_at<?",(start,stop))}
                want=[t for t in self._cached_plan[1] if start<=t<stop and t+900000>now and t not in finished]
                have = [r[0] for r in db.execute(
                    "SELECT due_at FROM wakes WHERE source='base' AND status='pending' "
                    "AND due_at>=? AND due_at<?", (start,stop))]
                if sorted(have) == sorted(want):
                    continue  # 已经对上了，别动它——id 一变，页面上那条就撤不掉了
                # 连 cancelled 一起清：改时段/唤醒方式时 configure 会把 pending 的
                # base 置成 cancelled，可它的 dedupe 还占着 UNIQUE 位置，
                # 新的 INSERT OR IGNORE 全被吃掉——结果 base 唤醒清空后重建不出来，
                # 明天一条都不醒（2026-12-11 实测抓到）。
                db.execute("DELETE FROM wakes WHERE source='base' AND status IN('pending','cancelled') "
                           "AND due_at>=? AND due_at<?", (start,stop))
                for due in want:
                    dedupe = f"base:{day}:{due}"
                    db.execute('INSERT OR IGNORE INTO wakes(id,dedupe,source,due_at,window_end,reason,created_at) VALUES(?,?,\'base\',?,?,?,?)',
                               (uid(), dedupe, due, due + 900000, '基础唤醒', now))

    def ensure_plan(self):
        """日程自己带的唤醒：日程里写了几点做，到点就把 Bot 叫醒。

        只认今天和明天、状态 planned、带 at 的日程。dedupe 里带上时间，
        所以改时间等于换一条新的，不会和基础唤醒打架。
        """
        p = self.core.profile()
        if not p['enabled']: return
        now = self.core.clock()
        tz = ZoneInfo(p['timezone'])
        today = datetime.fromtimestamp(now / 1000, tz).date()
        days = {(today+timedelta(days=i)).isoformat() for i in (-1,0,1)}
        want = {}
        with self.core.store.read() as db:
            slots = dict(db.execute('SELECT record_id,due_at FROM plan_slots'))
            extended={r[0] for r in db.execute("SELECT dedupe FROM wakes WHERE source='plan' AND status='pending' AND window_end>?",(now,))}
        for row in self.core.records('schedule'):
            body = row.get('payload') or {}
            if body.get('status') != 'planned' or not body.get('at'): continue
            day = str(body.get('day') or '')
            if day not in days: continue
            try:
                hour, minute = (int(part) for part in str(body['at']).split(':'))
                midnight = datetime.combine(datetime.fromisoformat(day).date(),
                                            datetime.min.time(), tzinfo=tz)
                due = int((midnight + timedelta(hours=hour, minutes=minute)).timestamp() * 1000)
            except (TypeError, ValueError):
                continue
            if due + 900000 <= now and f"plan:{row['id']}:{due}" not in extended: continue
            if quiet_at(due, p['timezone'], p['quiet_start'], p['quiet_end']): continue
            if row['author']=='bot' and (p['tier']<4 or slots.get(row['id'])!=due): continue
            want['plan:' + row['id'] + ':' + str(due)] = (
                due, '日程：' + str(body.get('title') or '没写名字')[:80])
        with self.core.store.transaction() as db:
            have = {r[0]: (r[1], r[2]) for r in db.execute(
                "SELECT dedupe,due_at,reason FROM wakes WHERE source='plan' AND status='pending'")}
            if have == want:
                return  # 对上了就别动，id 一变页面上那条就撤不掉了
            for key in have.keys()-want.keys():
                db.execute("UPDATE wakes SET status='cancelled' WHERE dedupe=? AND status='pending'",(key,))
            for key, (due, reason) in want.items():
                db.execute("INSERT INTO wakes(id,dedupe,source,due_at,window_end,reason,created_at) VALUES(?,?,'plan',?,?,?,?) "
                           "ON CONFLICT(dedupe) DO UPDATE SET reason=excluded.reason,status='pending' WHERE wakes.status IN ('pending','cancelled') "
                           "AND NOT EXISTS(SELECT 1 FROM sessions WHERE wake_id=wakes.id)",
                           (uid(),key,due,due+900000,reason,now))

    def claim(self, asleep=False):
        now = self.core.clock()
        with self.core.store.transaction() as db:
            p = self.core._profile(db)
            # A begun, interrupted run may have produced an external effect. Never replay it.
            db.execute("UPDATE sessions SET status='failed' WHERE status='open' AND wake_id IN "
                       "(SELECT id FROM wakes WHERE status='leased' AND lease_until<=?)", (now,))
            db.execute("UPDATE wakes SET status=CASE WHEN EXISTS(SELECT 1 FROM sessions WHERE wake_id=wakes.id) "
                       "THEN 'failed' ELSE 'pending' END,owner=NULL,lease_until=NULL WHERE status='leased' AND lease_until<=?", (now,))
            if asleep or db.execute("SELECT 1 FROM wakes WHERE status='leased' AND lease_until>?",(now,)).fetchone():
                db.execute("UPDATE wakes SET window_end=? WHERE status='pending' AND source IN ('plan','bot') AND due_at<=? AND window_end>? AND window_end<=? AND due_at>?",(now+900000,now,now,now+60000,now-86400000))
            db.execute("UPDATE wakes SET status='expired' WHERE status='pending' AND window_end<=?",(now,))
            # 普通拍只在创建时直接持租约；旧版遗留、异常中断的普通拍不补跑。
            db.execute("UPDATE wakes SET status='expired' WHERE status='pending' AND source='tick'")
            if not p['enabled'] or quiet_at(now,p['timezone'],p['quiet_start'],p['quiet_end']): return None
            if self._resting(db,p,now):
                db.execute("UPDATE wakes SET status='expired' WHERE source IN ('base','tick') AND status='pending' AND due_at<=?",(now,))
            if asleep:
                db.execute("UPDATE wakes SET status='expired' WHERE source='base' AND status='pending' AND due_at<=?",(now,))
            if db.execute("SELECT 1 FROM wakes WHERE status='leased'").fetchone(): return None
            row = db.execute("SELECT * FROM wakes WHERE status='pending' AND due_at<=? AND (?=0 OR source='manual') ORDER BY CASE source WHEN 'manual' THEN 0 WHEN 'plan' THEN 1 WHEN 'base' THEN 3 ELSE 2 END,due_at,id LIMIT 1",(now,int(asleep))).fetchone()
            if not row: return None
            token = uid()
            db.execute("UPDATE wakes SET status='leased',owner=?,lease_until=? WHERE id=?",(token,now+30000,row['id']))
            return dict(dict(row),owner=token,status='leased')

    def _preset(self, day):
        # Explicit preset task, no preference inference. Existing tasks are never overwritten.
        if any(r['payload']['day'] == day for r in self.core.records('schedule', archived=True)): return
        with self.core.store.read() as db:
            topics = [r[0] for r in db.execute('SELECT DISTINCT topic_id FROM topic_actions ORDER BY topic_id')]
            if not topics:
                return
            rng = random.Random(day)
            topic = rng.choice(topics)
            action = rng.choice([r[0] for r in db.execute('SELECT action_id FROM topic_actions WHERE topic_id=? ORDER BY action_id', (topic,))])
        self.core.put(SYSTEM, 'schedule', {'day': day, 'title': '完成一件明确的小事', 'topic_id': topic,
            'action_id': action, 'minutes': 10, 'status': 'planned', 'note': '按既定任务执行；遇到未接入能力即可停止。'}, 'preset:' + day)

    def _begin(self, wake):
        """认领之后的第一件事：校验租约、补预设、建会话、写下唤醒原因。

        返回 dict 表示这次唤醒可以继续；None 表示这条唤醒不该现在处理。
        使用每次认领的独立代号，运行中的租约不受启动窗口限制。
        """
        with self.core.store.read() as db:
            lease = db.execute('SELECT * FROM wakes WHERE id=?', (wake['id'],)).fetchone()
            current = self.core._profile(db)
            if not lease or lease['status'] != 'leased' or lease['owner'] != wake['owner'] or lease['lease_until'] <= self.core.clock() or not current['enabled']:
                return None
        p = self.core.profile()
        if p['tier'] < 2:
            try: self._preset(local_day(self.core.clock(), p['timezone']))
            except LifeError as e:
                if e.code not in ('NO_PLUGIN_THINKING', 'PLAN_LIMIT'): raise
        frame = self.core.context()
        with self.core.store.transaction() as db:
            now = self.core.clock()
            row = db.execute('SELECT * FROM wakes WHERE id=?', (wake['id'],)).fetchone()
            current = self.core._profile(db)
            if not row or row['status'] != 'leased' or row['owner'] != wake['owner'] or row['lease_until'] <= now: return None
            if not current['enabled'] or row['window_end'] <= now:
                db.execute("UPDATE wakes SET status='expired',owner=NULL,lease_until=NULL WHERE id=?", (wake['id'],))
                return None
            if current['revision'] != p['revision']:
                db.execute("UPDATE wakes SET status='pending',owner=NULL,lease_until=NULL WHERE id=?", (wake['id'],))
                return None
            if quiet_at(now,current['timezone'],current['quiet_start'],current['quiet_end']): return None
            if row['source']=='plan':
                rid = row['dedupe'].split(':')[1]
                plan = self.core._record(db,rid)
                body = plan['payload']
                valid = not plan['archived'] and body.get('status')=='planned' and body.get('at')
                if valid:
                    at = datetime.fromisoformat(body['day']+'T'+body['at']).replace(tzinfo=ZoneInfo(current['timezone']))
                    valid = int(at.timestamp()*1000)==row['due_at']
                if plan['author']=='bot':
                    valid = valid and current['tier']>=4 and db.execute('SELECT 1 FROM plan_slots WHERE record_id=? AND due_at=?',(rid,row['due_at'])).fetchone()
                if not valid:
                    db.execute("UPDATE wakes SET status='cancelled',owner=NULL,lease_until=NULL WHERE id=?",(wake['id'],))
                    return None
                frame['anchor'] = plan
            if row['source'] in ('plan','bot','manual'):
                db.execute("UPDATE wakes SET status='done' WHERE source='base' AND due_at=? AND status='pending'",(row['due_at'],))
            previous = db.execute('SELECT id FROM sessions WHERE wake_id=?', (wake['id'],)).fetchone()
            sid = previous[0] if previous else uid()
            # 唤醒原因也放进材料：手动唤醒时人写的那句话，模型得看得见。
            # 以前只写进消息表，模型压根看不到（2026-12-11 踩到）。
            frame = dict(frame, wake_reason=row['reason'], wake_source=row['source'],wake_id=wake['id'],lease_token=wake['owner'],session_id=sid)
            if not previous:
                db.execute("INSERT INTO sessions VALUES(?,?,'open',?,?)", (sid, wake['id'], canonical({k:frame[k] for k in ('today','now','wake_source','wake_id')}), now))
                db.execute('INSERT INTO messages(session_id,kind,payload,created_at) VALUES(?,?,?,?)',
                           (sid, 'wake', canonical({'reason': row['reason'], 'tier': current['tier']}), now))
            # 续租要盖住整场：以前固定 3 分钟，可唤醒现在会摊到十几二十分钟，
            # 一到点调度器就把这条又抢回去，同一次唤醒会跑两遍（会真重复花钱）。
            span = (max(200, int(current['awake_minutes'])*60) + 120) * 1000
            db.execute('UPDATE wakes SET lease_until=? WHERE id=?', (now + span, wake['id']))
            return {'session_id': sid, 'frame': frame, 'wake_id': wake['id'], 'owner':wake['owner']}

    def _finish(self, context, messages, session_status='finished'):
        """收尾：写消息、定会话状态、把唤醒置 done。

        只有这条唤醒还挂在我们自己名下时才动 wake，避免慢模型跑完之后
        把已经被别人处理过的唤醒又改一遍。
        """
        with self.core.store.transaction() as db:
            now = self.core.clock()
            row = db.execute('SELECT * FROM wakes WHERE id=?',(context['wake_id'],)).fetchone()
            if not row or row['owner'] != context['owner'] or row['status'] != 'leased' or row['lease_until']<=now:
                return False
            for kind, payload in messages:
                db.execute('INSERT INTO messages(session_id,kind,payload,created_at) VALUES(?,?,?,?)',
                           (context['session_id'], kind, canonical(payload), now))
            db.execute('UPDATE sessions SET status=? WHERE id=?', (session_status, context['session_id']))
            db.execute('UPDATE wakes SET status=?,owner=NULL,lease_until=NULL WHERE id=?',
                       ('failed' if session_status=='failed' else 'done',context['wake_id']))
            return True

    def process(self, wake):
        """没接工具层时的同步版本：只记账，不思考。"""
        context = self._begin(wake)
        if not context: return None
        self._finish(context, [
            ('tool_result', {'tool_ref': '工具层＋模型思考', 'status': 'not_connected', 'code': 'TOOL_NOT_BOUND'}),
        ], 'waiting')
        return {'session_id': context['session_id'], 'status': 'waiting', 'reason': '工具层＋模型思考尚未接入'}

    async def process_async(self, wake):
        """醒来的完整一趟：建会话 → 交给主模型想 → 落账 → 结束。"""
        if self.thinker is None:
            return await asyncio.to_thread(self.process, wake)
        context = await asyncio.to_thread(self._begin, wake)
        if not context: return None
        try:
            thought = await self.thinker.think(context['frame'])
        except LifeError as e:
            await asyncio.to_thread(self._finish, context, [
                ('tool_result', {'tool_ref': '工具层＋模型思考', 'status': 'failed', 'code': e.code, 'message': e.message}),
            ], 'failed')
            return {'session_id': context['session_id'], 'status': 'failed', 'reason': e.message}
        except Exception as e:
            await asyncio.to_thread(self._finish, context, [
                ('tool_result', {'tool_ref': '工具层＋模型思考', 'status': 'failed', 'code': 'THINK_ERROR', 'message': repr(e)[:200]}),
            ], 'failed')
            return {'session_id': context['session_id'], 'status': 'failed', 'reason': repr(e)[:200]}
        # 主动找人这条线 2026-12-12 砍了：它反复说同一件事，与其让它刷存在感，
        # 不如把心思花在自己手上。历史里的 spoken 记录留着不删，只是不再产生新的。
        entries = [('thought', thought),
                   ('tool_result', {'tool_ref': '工具层＋模型思考', 'status': 'completed',
                                    'code': None, 'chars': thought['chars'],
                                    'elapsed_ms': thought['elapsed_ms']})]
        # 2026-12-15（5.3）：把这次独处留下的进度记下（没做完的，下次能接着看）
        try:
            await asyncio.to_thread(self._note_progress, context, thought)
        except Exception:
            import logging
            logging.getLogger(__name__).debug('[life] 进度记录失败', exc_info=True)
        status='waiting' if thought.get('end_reason')=='step_limit' else 'finished'
        if not await asyncio.to_thread(self._finish, context, entries, status):
            return {'session_id':context['session_id'],'status':'failed','reason':'租约已失效'}
        return {'session_id': context['session_id'], 'status': status, 'thought': thought['text']}

    def _note_progress(self, context, thought):
        """2026-12-15（5.3）：这次独处做到哪了。

        只记可验证的事实（用了几次工具、存了哪些作品）；只有「时间到了 / 步数还卡着」
        这种没做完的才写成“未完成”，留给下一次醒来一句提示。不存模型的内心独白。
        """
        core = self.core
        wake_id = context['wake_id']; session_id = context['session_id']
        status = str(thought.get('end_reason') or '')
        arts = []
        try:
            with core.store.read() as db:
                rows = db.execute("SELECT artifact FROM outcomes WHERE wake_id=? AND kind='draft' AND status='succeeded'",
                                  (wake_id,)).fetchall()
            for r in rows:
                try: a = json.loads(r['artifact'] or '{}')
                except Exception: a = {}
                if a.get('title'): arts.append(f"《{a['title']}》v{a.get('version', '')}")
        except Exception:
            pass
        note = ''
        if status in ('time_limit', 'step_limit'):
            n = len(thought.get('trace') or [])
            note = f'上次独处到时间就停了（这一趟用了 {n} 次工具）'
            if arts: note += '；已经保存：' + '、'.join(arts[:3])
            note += '。接着做还是先放着，你自己定。'
        with core.store.transaction() as db:
            db.execute('INSERT OR REPLACE INTO wake_progress(wake_id,session_id,status,note,artifact,updated_at) '
                       'VALUES(?,?,?,?,?,?)',
                       (wake_id, session_id, status, note[:400],
                        json.dumps({'drafts': arts[:3]}, ensure_ascii=False), core.clock()))

    async def tick_async(self):
        guard = getattr(self.core, 'runtime_guard', None)
        if guard is not None:
            guard.require(autonomous=True)
        return await self._tick_active()

    async def _tick_active(self):
        """一次完整的唤醒扫描（会真的调用模型）。"""
        await asyncio.to_thread(self.ensure_base)
        await asyncio.to_thread(self.ensure_plan)
        status = await self.thinker.rest_status() if hasattr(self.thinker,'rest_status') else {}
        asleep = status.get('mode') in ('asleep','waking')
        wake = await asyncio.to_thread(self.claim, asleep)
        if wake:
            return await self.process_async(wake)
        return await self.beat(asleep)

    async def beat(self, asleep=False):
        """普通自主唤醒：按 wake_mode=interval 的时间槽叫醒一次。

        2026-12-15（5.3）：基础唤醒里的「间隔唤醒」就是这一拍。不再由 ensure_base
        另外生成 base 唤醒，所以一分钟只会叫醒一次。
        固定 / 随机模式走 ensure_base 的唤醒，不走这里；wake_mode=off 时这里也不叫。
        """
        guard = getattr(self.core, 'runtime_guard', None)
        if guard is not None:
            guard.require(autonomous=True)
        if asleep:
            return None
        now = self.core.clock()
        try:
            with self.core.store.transaction() as db:
                p = self.core._profile(db)
                if p['wake_mode'] != 'interval':
                    return None
                if self._resting(db,p,now):return None
                if not p['enabled'] or quiet_at(now,p['timezone'],p['quiet_start'],p['quiet_end']):
                    return None
                from .ledger import Ledger
                agent = getattr(self.thinker, 'agent', None)
                price = getattr(agent, 'price', (getattr(self.core, 'runtime', None) or {}).get('request_cap_micros', 0))
                if type(price) is not int or price < 0:
                    return None
                # First model call plus at least one second available for tool work.
                if not Ledger.fits(db, local_day(now, p['timezone']), p,
                                   dict(cost=price, calls=1, seconds=1)):
                    return None
                if db.execute("SELECT 1 FROM wakes WHERE status='leased'").fetchone():
                    return None
                # 有别的唤醒在排队就让给它（到点的日程、她自己的闹钟、管理员叫醒）
                if db.execute("SELECT 1 FROM wakes WHERE status='pending' AND due_at<=?", (now,)).fetchone():
                    return None
                spec = p['wake_spec'] if isinstance(p['wake_spec'], dict) else json.loads(p['wake_spec'])
                from .planning import slots as plan_slots
                day = datetime.fromtimestamp(now/1000, ZoneInfo(p['timezone'])).date()
                try:
                    all_slots = plan_slots(dict(p, wake_spec=spec), day)
                except LifeError:
                    return None
                past = [t for t in all_slots if t <= now]
                if not past:
                    return None
                boundary = past[-1]
                if now - boundary >= 900000:
                    return None      # 错过的槽不补跑
                sig = f"{spec.get('start','')}|{spec.get('end','')}|{spec.get('minutes','')}"
                key = 'tick_watermark:' + str(p['life_id'])
                row = db.execute('SELECT value FROM metadata WHERE key=?', (key,)).fetchone()
                rev = 1
                if row:
                    try:
                        previous, width, rev = json.loads(row[0])
                    except Exception:
                        previous, width, rev = 0, None, 1
                    if width != sig:
                        db.execute('UPDATE metadata SET value=? WHERE key=?',
                                   (json.dumps([boundary, sig, rev+1]), key))
                        return None
                    if boundary <= previous:
                        return None
                db.execute('INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)',
                           (key, json.dumps([boundary, sig, rev])))
                wid, token = uid(), uid()
                dedupe = f"tick:{p['life_id']}:{rev}:{boundary}"
                db.execute("INSERT INTO wakes(id,dedupe,source,due_at,window_end,status,reason,created_at,owner,lease_until) "
                           "VALUES(?,?,'tick',?,?,'leased','',?,?,?)",
                           (wid, dedupe, now, boundary+900000, now, token, now+30000))
                wake = dict(db.execute('SELECT * FROM wakes WHERE id=?',(wid,)).fetchone())
        except Exception:
            import logging
            logging.getLogger(__name__).debug('[life] 间隔唤醒插入失败', exc_info=True)
            return None
        return await self.process_async(wake)

    def messages(self, session_id):
        with self.core.store.read() as db:
            if not db.execute('SELECT 1 FROM sessions WHERE id=?', (session_id,)).fetchone():
                raise LifeError('NOT_FOUND', '会话不存在', 404)
            return [{**dict(r), 'payload': json.loads(r['payload'])} for r in db.execute(
                'SELECT * FROM messages WHERE session_id=? ORDER BY id', (session_id,))]

    def tick(self):
        self.ensure_base()
        self.ensure_plan()
        wake = self.claim()
        return self.process(wake) if wake else None

    async def run(self):
        from .outbox import Delivery
        delivery = Delivery(self.core)
        next_reclaim = 0.0
        while True:
            try:
                if self._running is None or self._running.done():
                    previous=self._running
                    self._running=None
                    if previous is not None: previous.result()
                    guard=getattr(self.core,'runtime_guard',None)
                    if guard:
                        self._running=guard.spawn(self.tick_async,'life-current-wake')
                    else:await self.tick_async()
                else:
                    await asyncio.to_thread(self.ensure_plan)
                    await asyncio.to_thread(self._extend_waiters)
                p = self.core.profile()
                if p['enabled']:
                    # Close yesterday after sleep/restart; natural keys and hashes make this idempotent.
                    day = (datetime.fromisoformat(local_day(self.core.clock(), p['timezone'])) - timedelta(days=1)).date().isoformat()
                    await asyncio.to_thread(delivery.close_day, day)
                    await delivery.deliver_one()
                    now = asyncio.get_running_loop().time()
                    if now >= next_reclaim:
                        next_reclaim = now + 300
                        from .ledger import Ledger
                        await asyncio.to_thread(Ledger(self.core).reclaim_unknown, self.core.clock()-3600000)
            except asyncio.CancelledError:
                raise
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Life worker tick failed; will retry')
            # 睡到下一自然边界，慢调用期间经过的普通槽不排队。
            interval = max(5, int(self.heartbeat_interval)) * 1000
            delay = (interval - self.core.clock() % interval) / 1000 if self.heartbeat_on else 15
            await asyncio.sleep(min(10,delay))

    def _extend_waiters(self):
        now=self.core.clock()
        with self.core.store.transaction() as db:
            db.execute("UPDATE wakes SET window_end=? WHERE source IN ('plan','manual','bot') AND status='pending' AND window_end>? AND window_end<=? AND due_at>?",(now+900000,now,now+60000,now-86400000))
