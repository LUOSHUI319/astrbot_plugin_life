"""M1 offline metadata-only projection. No auto-binding, history import or delivery."""
from dataclasses import dataclass
from hashlib import sha256
import json
from .migration_preflight import Step, migrate_fixture
from .core import uid

SCHEMA = Step(1, (
    '''CREATE TABLE life3_masters(
        id TEXT PRIMARY KEY, instance_id TEXT NOT NULL, persona_id TEXT NOT NULL,
        last_seq INTEGER NOT NULL DEFAULT 0, UNIQUE(instance_id,persona_id), UNIQUE(id,instance_id))''',
    '''CREATE TABLE life3_bindings(
        id TEXT PRIMARY KEY, master_id TEXT NOT NULL, instance_id TEXT NOT NULL, umo TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('active','paused','review','revoked')),
        grant_rev INTEGER NOT NULL, start_ms INTEGER NOT NULL,
        target_r INTEGER NOT NULL CHECK(target_r BETWEEN 0 AND 4),
        effective_r INTEGER NOT NULL DEFAULT 0 CHECK(effective_r=0),
        UNIQUE(id,master_id), FOREIGN KEY(master_id,instance_id) REFERENCES life3_masters(id,instance_id))''',
    "CREATE UNIQUE INDEX life3_binding_live ON life3_bindings(instance_id,umo) WHERE state!='revoked'",
    '''CREATE TABLE life3_segments(
        id TEXT PRIMARY KEY,binding_id TEXT NOT NULL REFERENCES life3_bindings(id),
        cid TEXT NOT NULL,generation INTEGER NOT NULL,opened_ms INTEGER NOT NULL,closed_ms INTEGER,
        UNIQUE(binding_id,generation),UNIQUE(id,binding_id))''',
    'CREATE UNIQUE INDEX life3_current ON life3_segments(binding_id) WHERE closed_ms IS NULL',
    '''CREATE TABLE life3_events(
        id TEXT PRIMARY KEY,master_id TEXT NOT NULL,binding_id TEXT NOT NULL,segment_id TEXT NOT NULL,
        grant_rev INTEGER NOT NULL,seq INTEGER NOT NULL,kind TEXT NOT NULL CHECK(kind='incoming'),
        origin_key TEXT NOT NULL,received_ms INTEGER NOT NULL,occurred_ms INTEGER NOT NULL,
        UNIQUE(master_id,seq),UNIQUE(binding_id,origin_key),
        FOREIGN KEY(binding_id,master_id) REFERENCES life3_bindings(id,master_id),
        FOREIGN KEY(segment_id,binding_id) REFERENCES life3_segments(id,binding_id))''',
    '''CREATE TABLE life3_invalidations(
        binding_id TEXT NOT NULL REFERENCES life3_bindings(id),origin_key TEXT NOT NULL,
        invalid_ms INTEGER NOT NULL,PRIMARY KEY(binding_id,origin_key))''',
))

@dataclass(frozen=True)
class Binding:
    id: str
    master: str
    persona: str
    rev: int
    start_ms: int
    segment: str | None
    cid: str | None


def private_umo(umo):
    parts=umo.split(':')
    return len(parts)==3 and parts[1]=='FriendMessage' and all(p and p.strip()==p for p in parts)


def origin(umo, message_id):
    if not message_id or message_id in ('0','None','-1'): raise ValueError('missing native id')
    return sha256(json.dumps([umo,message_id],separators=(',',':')).encode()).hexdigest()


_PROCESS_EPOCH=uid()

class ShadowStore:
    def __init__(self,store,instance,clock):
        if not instance: raise ValueError('instance required')
        self.store,self.instance,self.clock=store,instance,clock

    @classmethod
    def offline(cls,store,instance,clock):
        from .shadow_review import STEPS, verify
        migrate_fixture(store.path, STEPS)
        with store.read() as db:verify(db, len(STEPS))
        journal=cls(store,instance,clock)
        journal.recover_listeners()
        return journal

    def _quarantine(self,db,bid,rev):
        changed=db.execute("""UPDATE life3_bindings SET state='review', grant_rev=grant_rev+1
            WHERE instance_id=? AND id=? AND grant_rev=? AND state='active'""",
            (self.instance,bid,rev)).rowcount
        if changed:
            db.execute('UPDATE life3_segments SET closed_ms=? WHERE binding_id=? AND closed_ms IS NULL',(self.clock(),bid))

    def recover_listeners(self):
        # Offline single-owner store: do not infer a specific recall after an unclean exit.
        with self.store.transaction() as db:
            rows=db.execute("""SELECT l.binding_id,l.grant_rev FROM life3_listener l
                JOIN life3_bindings b ON b.id=l.binding_id
                WHERE b.instance_id=? AND l.process_epoch!=?""",(self.instance,_PROCESS_EPOCH)).fetchall()
            for bid,rev in rows:
                self._quarantine(db,bid,rev)
                db.execute('DELETE FROM life3_listener WHERE binding_id=?',(bid,))

    def begin_listener(self,umo,b):
        owner=uid()
        with self.store.transaction() as db:
            if self._lookup(db,umo)!=b:raise ValueError('stale listener binding')
            if not db.execute('INSERT OR IGNORE INTO life3_listener VALUES(?,?,?,?)',
                    (b.id,b.rev,_PROCESS_EPOCH,owner)).rowcount:
                raise RuntimeError('listener already active')
        return owner

    def end_listener(self,b,owner,clean):
        with self.store.transaction() as db:
            removed=db.execute('DELETE FROM life3_listener WHERE binding_id=? AND grant_rev=? AND process_epoch=? AND owner=?',
                               (b.id,b.rev,_PROCESS_EPOCH,owner)).rowcount
            if removed and not clean:self._quarantine(db,b.id,b.rev)

    def _lookup(self,db,umo):
        row=db.execute('''SELECT b.id,b.master_id,m.persona_id,b.grant_rev,b.start_ms,s.id,s.cid
            FROM life3_bindings b JOIN life3_masters m ON m.id=b.master_id
            LEFT JOIN life3_segments s ON s.binding_id=b.id AND s.closed_ms IS NULL
            WHERE b.instance_id=? AND b.umo=? AND b.state='active' ''',(self.instance,umo)).fetchone()
        return Binding(*row) if row else None

    def lookup(self,umo):
        with self.store.read() as db:return self._lookup(db,umo)

    def bind(self,umo,persona,*,confirm=False,target_r=0):
        if confirm is not True or not private_umo(umo) or not persona.strip() or type(target_r)!=int or not 0<=target_r<=4:
            raise ValueError('confirmed private binding required')
        with self.store.transaction() as db:
            db.execute('INSERT INTO life3_masters(id,instance_id,persona_id) VALUES(?,?,?) ON CONFLICT(instance_id,persona_id) DO NOTHING',(uid(),self.instance,persona))
            master=db.execute('SELECT id FROM life3_masters WHERE instance_id=? AND persona_id=?',(self.instance,persona)).fetchone()[0]
            db.execute("INSERT INTO life3_bindings(id,master_id,instance_id,umo,state,grant_rev,start_ms,target_r) VALUES(?,?,?,?,'active',1,?,?)",(uid(),master,self.instance,umo,self.clock(),target_r))
            return self._lookup(db,umo)

    def transition(self,bid,rev,action):
        allowed={'pause':({'active'},'paused'),'resume':({'paused'},'active'),'revoke':({'active','paused','review'},'revoked')}
        states,target=allowed[action]
        with self.store.transaction() as db:
            row=db.execute('SELECT state FROM life3_bindings WHERE id=? AND instance_id=? AND grant_rev=?',(bid,self.instance,rev)).fetchone()
            if not row or row[0] not in states:raise ValueError('stale or forbidden transition')
            now=self.clock()
            db.execute('UPDATE life3_bindings SET state=?,grant_rev=grant_rev+1,start_ms=? WHERE id=?',(target,now,bid))
            db.execute('UPDATE life3_segments SET closed_ms=? WHERE binding_id=? AND closed_ms IS NULL',(now,bid))
            return rev+1

    def invalidate(self,umo,native_id,*,expected_id=None):
        key=origin(umo,native_id)
        with self.store.transaction() as db:
            row=db.execute("SELECT id FROM life3_bindings WHERE instance_id=? AND umo=? AND state!='revoked'",(self.instance,umo)).fetchone()
            if not row or (expected_id is not None and row[0]!=expected_id):return 'ignored'
            db.execute('INSERT OR IGNORE INTO life3_invalidations VALUES(?,?,?)',(row[0],key,self.clock()))
            return 'invalidated'

    def accept(self,b,umo,cid,persona,native_id,occurred_ms,received_ms,*,hold=None):
        if not cid or not persona:return 'unknown'
        key=origin(umo,native_id)
        with self.store.transaction() as db:
            # The binding snapshot includes the current segment, fencing delayed decisions.
            if self._lookup(db,umo)!=b:return 'stale'
            if occurred_ms<b.start_ms or received_ms<b.start_ms:return 'outside'
            if db.execute('SELECT 1 FROM life3_invalidations WHERE binding_id=? AND origin_key=?',(b.id,key)).fetchone():return 'recalled'
            if b.persona!=persona:
                db.execute("UPDATE life3_bindings SET state='review',grant_rev=grant_rev+1 WHERE id=?",(b.id,))
                db.execute('UPDATE life3_segments SET closed_ms=? WHERE binding_id=? AND closed_ms IS NULL',(self.clock(),b.id))
                return 'review'
            if db.execute('SELECT 1 FROM life3_events WHERE binding_id=? AND origin_key=?',(b.id,key)).fetchone():return 'duplicate'
            sid=b.segment
            if b.cid!=cid:
                sid=uid();now=self.clock()
                db.execute('UPDATE life3_segments SET closed_ms=? WHERE binding_id=? AND closed_ms IS NULL',(now,b.id))
                generation=db.execute('SELECT coalesce(max(generation),0)+1 FROM life3_segments WHERE binding_id=?',(b.id,)).fetchone()[0]
                db.execute('INSERT INTO life3_segments VALUES(?,?,?,?,?,NULL)',(sid,b.id,cid,generation,now))
            db.execute('UPDATE life3_masters SET last_seq=last_seq+1 WHERE id=?',(b.master,))
            seq=db.execute('SELECT last_seq FROM life3_masters WHERE id=?',(b.master,)).fetchone()[0]
            event_id=uid()
            db.execute("INSERT INTO life3_events VALUES(?,?,?,?,?,?,'incoming',?,?,?)",(event_id,b.master,b.id,sid,b.rev,seq,key,received_ms,occurred_ms))
            # Only the explicitly attached offline session supplies a scope. No message body.
            if hold and hold[0]==b and sid==b.segment:
                db.execute("""INSERT INTO demo_hold_barrier(source,topic)
                    SELECT ?,id FROM life3_topics WHERE id=? AND binding_id=? AND segment_id=? AND grant_rev=?""",
                    (event_id,hold[1],b.id,sid,b.rev))
            return 'recorded'

    def visible(self,umo):
        with self.store.read() as db:
            b=self._lookup(db,umo)
            if not b:return []
            return [dict(r) for r in db.execute('''SELECT e.seq,e.kind,e.occurred_ms FROM life3_events e
              WHERE e.binding_id=? AND e.segment_id=? AND e.grant_rev=? AND NOT EXISTS
              (SELECT 1 FROM life3_invalidations i WHERE i.binding_id=e.binding_id AND i.origin_key=e.origin_key)
              ORDER BY e.seq''',(b.id,b.segment,b.rev))]
