"""One-way materials. Delivery ACKs affect delivery state only."""
import asyncio
import json
from .core import uid, digest
from .domain import SYSTEM, canonical, valid_day, LifeError


class Delivery:
    def __init__(self, core, receiver=None):
        self.core, self.receiver, self.owner = core, receiver, uid()

    def close_day(self, day):
        valid_day(day)
        entries = [r for r in self.core.records('journal', archived=True) if r['payload']['day'] == day and r['payload']['level'] == 'day']
        if not entries:
            with self.core.store.read() as db:
                count = db.execute("SELECT count(*) FROM activities WHERE local_date=? AND status='completed'", (day,)).fetchone()[0]
            self.core.put(SYSTEM, 'journal', {'day': day, 'level': 'day',
                'text': f'当天登记了 {count} 件有执行记录的已完成事项。' if count else '当天没有登记已完成的事项。',
                'unfinished': '', 'checkpoint': {}, 'selected': False}, 'close:' + day)
        return self.enqueue(day)

    def enqueue(self, day):
        valid_day(day)
        with self.core.store.transaction() as db:
            records = [r for r in self.core._records(db, 'journal') if r['payload']['day'] == day]
            selected = [r for r in records if r['payload']['level'] == 'day' or
                        (r['payload']['level'] == 'event' and r['payload'].get('selected'))]
            facts = [dict(r) for r in db.execute("SELECT id,topic_id,action_id,status,checkpoint FROM activities WHERE local_date=? AND status IN('completed','partial')", (day,))]
            p = self.core._profile(db)
            material = {'schema': 'life.material.v1', 'life_id': p['life_id'], 'day': day,
                        'journals': selected, 'facts': facts, 'facts_are_separate_from_notes': True}
            h = digest(material)
            old = db.execute('SELECT * FROM outbox WHERE day=? ORDER BY revision DESC LIMIT 1', (day,)).fetchone()
            if old and old['hash'] == h: return {'id': old['id'], 'status': old['status'], 'revision': old['revision']}
            revision, oid = (old['revision'] + 1 if old else 1), uid()
            material.update({'material_id': oid, 'revision': revision})
            db.execute('INSERT INTO outbox(id,day,revision,payload,hash,next_at) VALUES(?,?,?,?,?,?)',
                       (oid, day, revision, canonical(material), h, self.core.clock()))
            return {'id': oid, 'status': 'pending', 'revision': revision}

    def _claim(self):
        now = self.core.clock()
        with self.core.store.transaction() as db:
            db.execute("UPDATE outbox SET status='retry' WHERE status='sending' AND lease_until<=?", (now,))
            if self.receiver is None:
                db.execute("UPDATE outbox SET status='parked',error='从绫接收器未接入' WHERE status IN('pending','retry')")
                return None
            row = db.execute("SELECT * FROM outbox WHERE status IN('pending','retry','parked') AND next_at<=? ORDER BY day,revision LIMIT 1", (now,)).fetchone()
            if not row: return None
            db.execute("UPDATE outbox SET status='sending',attempts=attempts+1,owner=?,lease_until=? WHERE id=?", (self.owner, now + 30000, row['id']))
            return dict(row)

    async def deliver_one(self):
        item = await asyncio.to_thread(self._claim)
        if not item: return None
        try:
            ack = await asyncio.wait_for(self.receiver(json.loads(item['payload'])), timeout=3)
            if not isinstance(ack, dict) or ack.get('material_id') != item['id'] or ack.get('status') not in ('accepted', 'duplicate'):
                raise LifeError('INVALID_ACK', '从绫返回的回执不匹配')
            status, error = 'acked', None
        except Exception as e:
            ack, status, error = None, 'retry', type(e).__name__
        def finish():
            with self.core.store.transaction() as db:
                db.execute('UPDATE outbox SET status=?,ack=?,error=?,next_at=?,owner=NULL,lease_until=NULL WHERE id=? AND owner=? AND status=\'sending\'',
                           (status, canonical(ack), error, self.core.clock() + min(3600000, 1000 * 2 ** min(item['attempts'] + 1, 12)), item['id'], self.owner))
        await asyncio.to_thread(finish)
        return {'id': item['id'], 'status': status}
