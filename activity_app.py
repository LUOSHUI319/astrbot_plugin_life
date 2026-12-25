"""Persistent application layer for explicit, resumable life activities.

Only the built-in read-only journal-index adapter executes. No model,
toolkit, network request, or outbound message is invoked here.
"""
import json
import re
import uuid
from .domain import quiet_at

INDEX_TITLE = '统计手札数量与日期范围'

_SCHEMA = (
"""CREATE TABLE IF NOT EXISTS life_activity(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('ready','running','paused','review','completed','abandoned')),
 revision INTEGER NOT NULL DEFAULT 1, checkpoint TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(checkpoint)),
 created_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL, last_op TEXT NOT NULL UNIQUE)""",
"""CREATE TABLE IF NOT EXISTS life_activity_decision(
 wake_id TEXT PRIMARY KEY, choice TEXT NOT NULL CHECK(choice IN ('start','create','skip')),
 activity_id TEXT REFERENCES life_activity(id), reason TEXT NOT NULL, created_ms INTEGER NOT NULL,
 op_id TEXT NOT NULL UNIQUE, CHECK((choice='skip' AND activity_id IS NULL) OR (choice!='skip' AND activity_id IS NOT NULL)))""",
"""CREATE TABLE IF NOT EXISTS life_activity_event(
 id TEXT PRIMARY KEY, activity_id TEXT NOT NULL REFERENCES life_activity(id), revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('created','started','checkpoint','paused','resumed','completed','abandoned','recovered','executed')),
 payload TEXT NOT NULL CHECK(json_valid(payload)), created_ms INTEGER NOT NULL, op_id TEXT NOT NULL UNIQUE,
 UNIQUE(activity_id,revision))""",
)

class ActivityError(ValueError): pass

class ActivityApp:
    def __init__(self, store, clock):
        self.store, self.clock = store, clock
        with store.transaction() as db:
            for ddl in _SCHEMA: db.execute(ddl)
            event=db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='life_activity_event'").fetchone()
            if event and "'executed'" not in (event[0] or ''):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='life_activity_event_dev10_old'").fetchone():
                    raise ActivityError('unfinished activity event migration')
                db.execute('ALTER TABLE life_activity_event RENAME TO life_activity_event_dev10_old')
                db.execute(_SCHEMA[2])
                db.execute('INSERT INTO life_activity_event(id,activity_id,revision,kind,payload,created_ms,op_id) SELECT id,activity_id,revision,kind,payload,created_ms,op_id FROM life_activity_event_dev10_old')
                db.execute('DROP TABLE life_activity_event_dev10_old')
                if db.execute('PRAGMA foreign_key_check').fetchone():raise ActivityError('activity event migration foreign key check failed')

    @staticmethod
    def _json(value):
        return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

    @staticmethod
    def _valid_json(value):
        if not isinstance(value,dict) or len(ActivityApp._json(value))>4000: raise ActivityError('checkpoint must be a small JSON object')
        return value

    def _event(self,db,row,kind,payload,now,op,*,state=None,checkpoint=None):
        rev=row['revision']+1; data=self._json(payload)
        value=self._json(checkpoint) if checkpoint is not None else row['checkpoint']
        db.execute('UPDATE life_activity SET state=?,revision=?,checkpoint=?,updated_ms=?,last_op=? WHERE id=? AND revision=?',
                   (state or row['state'],rev,value,now,op,row['id'],row['revision']))
        if db.execute('SELECT changes()').fetchone()[0]!=1:raise ActivityError('revision conflict')
        db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,row['id'],rev,kind,data,now,op))

    def create(self,title,op_id):
        if not isinstance(title,str) or not title.strip() or len(title.strip())>100: raise ActivityError('invalid title')
        self._op(op_id)
        now=self.clock(); aid=uuid.uuid4().hex; payload={'checkpoint':{}}
        with self.store.transaction() as db:
            existing=db.execute('SELECT activity_id FROM life_activity_event WHERE op_id=?',(op_id,)).fetchone()
            if existing:return existing[0]
            db.execute('INSERT INTO life_activity VALUES(?,? ,\'ready\',1,?,?,?,?)',(aid,title.strip(),self._json({}),now,now,op_id))
            db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,1,'created',self._json(payload),now,op_id))
        return aid

    @staticmethod
    def _op(op_id):
        if not isinstance(op_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',op_id): raise ActivityError('invalid op_id')

    def transition(self,aid,action,expected_revision,op_id,checkpoint=None):
        self._op(op_id)
        if type(expected_revision) is not int or expected_revision<1: raise ActivityError('invalid revision')
        if checkpoint is not None:self._valid_json(checkpoint)
        now=self.clock()
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM life_activity WHERE id=?',(aid,)).fetchone()
            if not row: raise ActivityError('activity not found')
            existing=db.execute('SELECT * FROM life_activity WHERE id=(SELECT activity_id FROM life_activity_event WHERE op_id=?)',(op_id,)).fetchone()
            if existing:return dict(existing)
            if row['revision']!=expected_revision: raise ActivityError('revision conflict')
            allowed={('ready','start'):('running','started'),('running','checkpoint'):('running','checkpoint'),('running','pause'):('paused','paused'),('paused','resume'):('review','resumed'),('paused','abandon'):('abandoned','abandoned'),('review','continue'):('running','started'),('review','complete'):('completed','completed'),('running','complete'):('completed','completed'),('ready','abandon'):('abandoned','abandoned')}
            target=allowed.get((row['state'],action))
            if not target: raise ActivityError('transition not allowed')
            data=checkpoint if checkpoint is not None else json.loads(row['checkpoint'])
            rev=expected_revision+1; encoded=self._json(data)
            db.execute('UPDATE life_activity SET state=?,revision=?,checkpoint=?,updated_ms=?,last_op=? WHERE id=? AND revision=?',(target[0],rev,encoded,now,op_id,aid,expected_revision))
            if db.execute('SELECT changes()').fetchone()[0]!=1:raise ActivityError('revision conflict')
            db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,rev,target[1],encoded,now,op_id))
            return dict(db.execute('SELECT * FROM life_activity WHERE id=?',(aid,)).fetchone())

    def recover(self):
        """Fail closed: interrupted running activities enter review; never replay."""
        now=self.clock(); count=0
        with self.store.transaction() as db:
            rows=db.execute("SELECT * FROM life_activity WHERE state='running'").fetchall()
            for row in rows:
                op='recovery:'+uuid.uuid4().hex
                db.execute("UPDATE life_activity SET state='review',revision=revision+1,updated_ms=?,last_op=? WHERE id=? AND revision=?",(now,op,row['id'],row['revision']))
                if db.execute('SELECT changes()').fetchone()[0]!=1:raise ActivityError('recovery revision conflict')
                db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,row['id'],row['revision']+1,'recovered',row['checkpoint'],now,op));count+=1
        return count

    def get(self,aid):
        with self.store.read() as db:
            row=db.execute('SELECT * FROM life_activity WHERE id=?',(aid,)).fetchone()
            return dict(row) if row else None

    def list(self,limit=50):
        if type(limit) is not int or not 1<=limit<=100: raise ActivityError('invalid limit')
        with self.store.read() as db:return [dict(r) for r in db.execute('SELECT * FROM life_activity ORDER BY updated_ms DESC LIMIT ?',(limit,))]


    def review_failed_local(self,aid,wake_id,error):
        now=self.clock();op='review-failed:'+str(wake_id)
        with self.store.transaction() as db:
            decision=db.execute('SELECT activity_id,op_id FROM life_activity_decision WHERE wake_id=?',(wake_id,)).fetchone()
            row=db.execute('SELECT * FROM life_activity WHERE id=?',(aid,)).fetchone()
            if not decision or decision['activity_id']!=aid or not row or row['state']!='running' or row['last_op']!=decision['op_id']+':activity':return False
            payload={'reason':str(error or 'local adapter failed')[:180]}
            rev=row['revision']+1
            db.execute("UPDATE life_activity SET state='review',revision=?,updated_ms=?,last_op=? WHERE id=? AND revision=?",(rev,now,op,aid,row['revision']))
            if db.execute('SELECT changes()').fetchone()[0]!=1:raise ActivityError('review revision conflict')
            db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,rev,'recovered',self._json(payload),now,op))
            return True

    def _check_tick(self,db,wake_id,lease_token):
        now=self.clock()
        guard=getattr(self.store,'runtime_guard',None)
        if guard is not None:
            guard.require(autonomous=True)
            if not db.execute("SELECT 1 FROM wakes WHERE id=? AND source='tick' AND status='leased' AND owner=? AND lease_until>?",(wake_id,lease_token,now)).fetchone():
                raise ActivityError('invalid heartbeat lease')
        rest=db.execute("SELECT value FROM metadata WHERE key='solo_rest_until'").fetchone()
        if rest and int(rest[0])>now:raise ActivityError('resting')
        profile=db.execute('SELECT * FROM profile WHERE id=1').fetchone()
        if not profile or not profile['enabled']:raise ActivityError('自主活动选择未授权')
        guidance=db.execute("SELECT value FROM metadata WHERE key='solo_guidance'").fetchone()
        if guidance and guidance[0]!='C':raise ActivityError('自主选择仅在独处引导 C 下开放')
        if quiet_at(now,profile['timezone'],profile['quiet_start'],profile['quiet_end']):raise ActivityError('安静时段')
        return now

    def execute_local(self,aid,wake_id,*,lease_token=None):
        """Atomic allowlisted local read-only adapter; computes counts, never returns journal content."""
        now=self.clock()
        guard=getattr(self.store,'runtime_guard',None)
        if guard is not None and guard.paused:raise ActivityError('自主活动执行已暂停')
        with self.store.transaction() as db:
            now=self._check_tick(db,wake_id,lease_token)
            decision=db.execute('SELECT * FROM life_activity_decision WHERE wake_id=?',(wake_id,)).fetchone()
            if not decision or decision['choice'] not in ('start','create') or decision['activity_id']!=aid:raise ActivityError('no matching heartbeat choice')
            row=db.execute('SELECT * FROM life_activity WHERE id=?',(aid,)).fetchone()
            if not row:raise ActivityError('activity not found')
            checkpoint=json.loads(row['checkpoint'])
            if checkpoint.get('plan')!={'adapter':'journal_index','version':1}:raise ActivityError('unsupported local adapter')
            if row['state']=='completed':
                receipt=db.execute("SELECT payload FROM life_activity_event WHERE activity_id=? AND revision=? AND kind='executed' AND op_id=?",(aid,row['revision'],'execute:'+wake_id)).fetchone()
                if not receipt:raise ActivityError('missing execution receipt')
                return json.loads(receipt[0])
            if row['title'] != INDEX_TITLE:raise ActivityError('旧活动标题与统计操作不一致，需复核')
            if row['state']!='running' or row['last_op']!=decision['op_id']+':activity':raise ActivityError('activity must be explicitly selected in this heartbeat; review is never auto-resumed')
            total, first, last = db.execute("""SELECT count(*), min(json_extract(v.payload,'$.day')),
                max(json_extract(v.payload,'$.day')) FROM records r JOIN revisions v
                ON v.record_id=r.id AND v.version=r.revision
                WHERE r.kind='journal' AND r.archived=0""").fetchone()
            result={'adapter':'journal_index','journal_entries':total,'journal_day_range':[first,last]}
            checkpoint['result']=result;checkpoint['executed_at']=now
            encoded=self._json(checkpoint);rev=row['revision']+1;op='execute:'+wake_id
            db.execute("UPDATE life_activity SET state='completed',revision=?,checkpoint=?,updated_ms=?,last_op=? WHERE id=? AND revision=?",(rev,encoded,now,op,aid,row['revision']))
            if db.execute('SELECT changes()').fetchone()[0]!=1:raise ActivityError('activity revision conflict')
            db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,rev,'executed',self._json(result),now,op))
            return result

    def history(self,aid):
        with self.store.read() as db:return [dict(r) for r in db.execute('SELECT * FROM life_activity_event WHERE activity_id=? ORDER BY revision',(aid,))]

    def choices(self,wake_id=None,lease_token=None):
        with self.store.read() as db:
            self._check_tick(db,wake_id,lease_token)
            return [dict(r) for r in db.execute("SELECT id,title,state,revision,checkpoint FROM life_activity WHERE state='ready' AND json_extract(checkpoint,'$.plan.adapter')='journal_index' AND json_extract(checkpoint,'$.plan.version')=1 AND title=? ORDER BY updated_ms DESC LIMIT 20",(INDEX_TITLE,))]

    def decisions(self,limit=50):
        if type(limit) is not int or not 1<=limit<=100:raise ActivityError('invalid limit')
        with self.store.read() as db:return [dict(r) for r in db.execute('SELECT * FROM life_activity_decision ORDER BY created_ms DESC LIMIT ?',(limit,))]

    def choose(self,wake_id,choice,op_id,*,activity_id=None,title='',reason='',activity_type='journal_index',lease_token=None):
        """Durably record one conscious heartbeat choice. No task/tool/message execution."""
        self._op(op_id)
        if not isinstance(wake_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',wake_id):raise ActivityError('invalid wake id')
        if choice not in ('start','create','skip'):raise ActivityError('invalid choice')
        reason=str(reason or '').strip()[:240]
        if activity_type!='journal_index':raise ActivityError('unsupported local activity type')
        if choice=='create':
            if title not in ('',INDEX_TITLE):
                raise ActivityError('此处只能统计手札。写作请用 life_studio，其他事项请使用对应工具或 life_plan。')
            title=INDEX_TITLE
        now=self.clock()
        with self.store.transaction() as db:
            now=self._check_tick(db,wake_id,lease_token)
            existing=db.execute('SELECT * FROM life_activity_decision WHERE wake_id=?',(wake_id,)).fetchone()
            if existing:return dict(existing)
            if choice=='skip':aid=None
            elif choice=='create':
                if db.execute("SELECT 1 FROM life_activity WHERE state='running' LIMIT 1").fetchone():raise ActivityError('已有持续活动正在进行')
                aid=uuid.uuid4().hex;checkpoint={'plan':{'adapter':'journal_index','version':1}};encoded=self._json(checkpoint)
                db.execute("INSERT INTO life_activity VALUES(?,?,'running',2,?,?,?,?)",(aid,title.strip(),encoded,now,now,op_id+':activity'))
                payload=self._json({'checkpoint':checkpoint,'source':'solo-heartbeat'})
                db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,1,'created',payload,now,op_id+':created'))
                db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,2,'started',self._json({'source':'solo-heartbeat'}),now,op_id+':started'))
            else:
                row=db.execute("SELECT * FROM life_activity WHERE id=? AND state='ready'",(activity_id,)).fetchone()
                if not row:raise ActivityError('只可选择待开始的活动；暂停或待复核事项不会自动恢复')
                if row['title']!=INDEX_TITLE:raise ActivityError('旧活动需核对用途，不能用统计结果完成该项')
                plan=json.loads(row['checkpoint'])
                if plan.get('plan')!={'adapter':'journal_index','version':1}:raise ActivityError('活动没有受支持的本地执行计划')
                if db.execute("SELECT 1 FROM life_activity WHERE state='running' LIMIT 1").fetchone():raise ActivityError('已有持续活动正在进行')
                aid=row['id'];rev=row['revision']+1;checkpoint=row['checkpoint']
                db.execute("UPDATE life_activity SET state='running',revision=?,updated_ms=?,last_op=? WHERE id=? AND revision=?",(rev,now,op_id+':activity',aid,row['revision']))
                db.execute('INSERT INTO life_activity_event VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,aid,rev,'started',self._json({'source':'solo-heartbeat'}),now,op_id+':started'))
            db.execute('INSERT INTO life_activity_decision VALUES(?,?,?,?,?,?)',(wake_id,choice,aid,reason,now,op_id))
            return dict(db.execute('SELECT * FROM life_activity_decision WHERE wake_id=?',(wake_id,)).fetchone())

