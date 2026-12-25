"""Offline K05: projections over application-owned events. No chat text in SQL."""
import asyncio
from dataclasses import dataclass
from .migration_preflight import Step, migrate_fixture, Incompatible
from .shadow_store import SCHEMA, origin

EVIDENCE = Step(2, (
    '''CREATE TABLE life3_observations(
        event_id TEXT NOT NULL REFERENCES life3_events(id),
        stage TEXT NOT NULL CHECK(stage IN ('generated','send_flow','failed','accepted','unknown')),
        recorded_ms INTEGER NOT NULL, PRIMARY KEY(event_id,stage))''',
    '''CREATE TABLE life3_topics(
        id TEXT PRIMARY KEY, master_id TEXT NOT NULL, binding_id TEXT NOT NULL,
        segment_id TEXT NOT NULL, grant_rev INTEGER NOT NULL,
        FOREIGN KEY(binding_id,master_id) REFERENCES life3_bindings(id,master_id),
        FOREIGN KEY(segment_id,binding_id) REFERENCES life3_segments(id,binding_id))''',
    '''CREATE TABLE life3_topic_sources(
        topic_id TEXT NOT NULL REFERENCES life3_topics(id),event_id TEXT NOT NULL REFERENCES life3_events(id),
        PRIMARY KEY(topic_id,event_id))''',
    '''CREATE INDEX life3_events_by_segment ON life3_events(binding_id,segment_id,grant_rev,seq)''',
))
FLOW=Step(3,(
    """CREATE TABLE life3_focus(
         master TEXT PRIMARY KEY REFERENCES life3_masters(id),
         rev INTEGER NOT NULL DEFAULT 0, rest_until INTEGER NOT NULL DEFAULT 0,
         slot INTEGER NOT NULL DEFAULT -1)""",
    """CREATE TABLE life3_frames(
         master TEXT NOT NULL REFERENCES life3_focus(master),
         topic TEXT NOT NULL REFERENCES life3_topics(id),
         kind TEXT NOT NULL CHECK(kind IN ('draw','chat','read')),
         position INTEGER NOT NULL, cursor INTEGER NOT NULL CHECK(cursor>=0),
         abandoned INTEGER NOT NULL DEFAULT 0 CHECK(abandoned IN (0,1)),
         PRIMARY KEY(master,topic,kind), UNIQUE(master,position))""",
    """CREATE TABLE life3_reviews(
         master TEXT NOT NULL REFERENCES life3_focus(master),
         topic TEXT NOT NULL REFERENCES life3_topics(id),
         version INTEGER NOT NULL, due INTEGER NOT NULL,
         state TEXT NOT NULL CHECK(state IN ('pending','claimed','obsolete')),
         PRIMARY KEY(master,topic,version))""",
))
ACK=Step(4,(
    """CREATE TABLE life3_review_ack(master TEXT NOT NULL,topic TEXT NOT NULL,version INTEGER NOT NULL,
        PRIMARY KEY(master,topic,version), FOREIGN KEY(master,topic,version) REFERENCES life3_reviews(master,topic,version))""",
))
NOTICE=Step(5,(
    """CREATE TABLE life3_listener(
        binding_id TEXT PRIMARY KEY REFERENCES life3_bindings(id),
        grant_rev INTEGER NOT NULL, process_epoch TEXT NOT NULL, owner TEXT NOT NULL)""",
))
STEPS=(SCHEMA,EVIDENCE,FLOW,ACK,NOTICE)

@dataclass(frozen=True)
class Source:
    event_id: str
    key: str
    binding: object


def verify(db, count):
    from contextlib import closing
    import sqlite3
    def defs(conn):
        return {r[0]:r[1] for r in conn.execute("SELECT name,sql FROM sqlite_master WHERE name GLOB 'life3_*' AND name!='life3_migrations'")}
    with closing(sqlite3.connect(':memory:')) as temp:
        for step in STEPS[:count]:
            for sql in step.statements:temp.execute(sql)
        if defs(temp)!=defs(db):raise Incompatible('shadow schema mismatch')


class Review:
    """Fixture source must resolve an exact native reference or return None.
    It is never allowed to infer a message from a history array position.
    """
    def __init__(self,journal,resolver,scope_current):
        self.j=journal
        self.resolver=resolver
        self.scope_current=scope_current

    def resolve(self,umo,cid,mid):
        with self.j.store.read() as db:
            b=self.j._lookup(db,umo)
            if not b or b.cid!=cid:return None
            key=origin(umo,mid)
            r=db.execute('''SELECT id FROM life3_events e WHERE binding_id=? AND segment_id=?
               AND grant_rev=? AND origin_key=? AND NOT EXISTS
               (SELECT 1 FROM life3_invalidations i WHERE i.binding_id=e.binding_id AND i.origin_key=e.origin_key)''',
               (b.id,b.segment,b.rev,key)).fetchone()
            return Source(r[0],key,b) if r else None

    def _valid(self,db,umo,ref):
        if not ref or self.j._lookup(db,umo)!=ref.binding:return False
        b=ref.binding
        return bool(db.execute('''SELECT 1 FROM life3_events e WHERE e.id=? AND e.binding_id=?
          AND e.segment_id=? AND e.grant_rev=? AND e.origin_key=? AND NOT EXISTS
          (SELECT 1 FROM life3_invalidations i WHERE i.binding_id=e.binding_id AND i.origin_key=e.origin_key)''',
          (ref.event_id,b.id,b.segment,b.rev,ref.key)).fetchone())

    def valid(self,umo,ref):
        with self.j.store.read() as db:return self._valid(db,umo,ref)

    async def read(self,umo,ref):
        try:
            if not await asyncio.to_thread(self.valid,umo,ref):return None
            if not await asyncio.wait_for(self.scope_current(umo,ref.binding),.2):return None
            item=await asyncio.wait_for(self.resolver(umo,ref.binding.cid,ref.key),.2)
            if (not item or item['umo']!=umo or item['cid']!=ref.binding.cid or
                    item['persona']!=ref.binding.persona or origin(umo,str(item['mid']))!=ref.key
                    or not isinstance(item['text'],str)):return None
            if not await asyncio.wait_for(self.scope_current(umo,ref.binding),.2):return None
            if await asyncio.to_thread(self.valid,umo,ref):return item['text'][:1200]
        except Exception:
            return None
        return None

    def stage(self,umo,ref,kind):
        # Host hooks may attest only these two stages. Neither proves delivery.
        if kind not in ('generated','send_flow'):raise ValueError('not hook evidence')
        with self.j.store.transaction() as db:
            if not self._valid(db,umo,ref):return False
            return bool(db.execute('INSERT OR IGNORE INTO life3_observations VALUES(?,?,?)',
                (ref.event_id,kind,self.j.clock())).rowcount)

    def link(self,umo,ref,topic_id=None):
        from .core import uid
        with self.j.store.transaction() as db:
            if not self._valid(db,umo,ref):raise ValueError('source unavailable')
            b=ref.binding
            if topic_id is None:
                topic_id=uid()
                db.execute('INSERT INTO life3_topics VALUES(?,?,?,?,?)',(topic_id,b.master,b.id,b.segment,b.rev))
            elif not db.execute('''SELECT 1 FROM life3_topics WHERE id=? AND master_id=? AND
                binding_id=? AND segment_id=? AND grant_rev=?''',(topic_id,b.master,b.id,b.segment,b.rev)).fetchone():
                raise ValueError('topic scope mismatch')
            db.execute('INSERT OR IGNORE INTO life3_topic_sources VALUES(?,?)',(topic_id,ref.event_id))
            return topic_id

    def timeline(self,umo,expected):
        with self.j.store.read() as db:
            b=self.j._lookup(db,umo)
            if not b or b!=expected:return {'mode':'unavailable','items':[]}
            rows=db.execute('''SELECT e.seq,e.received_ms,
              EXISTS(SELECT 1 FROM life3_observations o WHERE o.event_id=e.id AND o.stage='generated') generated,
              EXISTS(SELECT 1 FROM life3_observations o WHERE o.event_id=e.id AND o.stage='send_flow') send_flow,
              EXISTS(SELECT 1 FROM life3_topic_sources t WHERE t.event_id=e.id AND NOT EXISTS
                (SELECT 1 FROM life3_topic_sources u JOIN life3_events a ON a.id=u.event_id
                 JOIN life3_invalidations i ON i.binding_id=a.binding_id AND i.origin_key=a.origin_key
                 WHERE u.topic_id=t.topic_id)) linked
              FROM life3_events e WHERE e.binding_id=? AND e.segment_id=? AND e.grant_rev=?
              AND NOT EXISTS(SELECT 1 FROM life3_invalidations i WHERE i.binding_id=e.binding_id AND i.origin_key=e.origin_key)
              ORDER BY e.seq DESC LIMIT 30''',(b.id,b.segment,b.rev))
            return {'mode':'fixture','items':[dict(r) for r in rows]}
