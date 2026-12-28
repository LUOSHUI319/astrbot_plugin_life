PRAGMA foreign_keys=ON;
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS journal_owner(record_id TEXT PRIMARY KEY, persona TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_note_owner ON journal_owner(persona,record_id);
CREATE TABLE IF NOT EXISTS profile(
 id INTEGER PRIMARY KEY CHECK(id=1), life_id TEXT NOT NULL, tier INTEGER NOT NULL CHECK(tier BETWEEN 0 AND 5),
 enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN(0,1)), timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
 form TEXT NOT NULL DEFAULT 'cpu_pc', revision INTEGER NOT NULL DEFAULT 1,
 quiet_start TEXT NOT NULL DEFAULT '23:00', quiet_end TEXT NOT NULL DEFAULT '08:00',
 max_cost INTEGER NOT NULL DEFAULT 0 CHECK(max_cost>=0), max_seconds INTEGER NOT NULL DEFAULT 900 CHECK(max_seconds>=0),
 max_calls INTEGER NOT NULL DEFAULT 6 CHECK(max_calls>=0), max_wakes INTEGER NOT NULL DEFAULT 4 CHECK(max_wakes>=0),
 wake_mode TEXT NOT NULL DEFAULT 'fixed', wake_spec TEXT NOT NULL DEFAULT '{"times":["09:00","15:00","21:00"]}' CHECK(json_valid(wake_spec)),
 awake_minutes INTEGER NOT NULL DEFAULT 15 CHECK(awake_minutes>=0),
 min_online_minutes INTEGER NOT NULL DEFAULT 5 CHECK(min_online_minutes>=0));
CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE,exposures INTEGER NOT NULL DEFAULT 0,seconds INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS catalog(id TEXT PRIMARY KEY,name TEXT NOT NULL,tool_ref TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'unbound' CHECK(state='unbound'),risk INTEGER NOT NULL,points REAL NOT NULL,seconds INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS topic_actions(topic_id TEXT REFERENCES topics(id),action_id TEXT REFERENCES catalog(id),PRIMARY KEY(topic_id,action_id));
-- A common append-only revision store avoids three implementations of optimistic writes.
CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,kind TEXT NOT NULL CHECK(kind IN('interest','schedule','rule','journal')),
 natural_key TEXT,revision INTEGER NOT NULL DEFAULT 1,archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN(0,1)),created_at INTEGER NOT NULL,UNIQUE(kind,natural_key));
CREATE TABLE IF NOT EXISTS revisions(record_id TEXT NOT NULL REFERENCES records(id),version INTEGER NOT NULL,author TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),created_at INTEGER NOT NULL,PRIMARY KEY(record_id,version));
CREATE TABLE IF NOT EXISTS diary_grants(record_id TEXT PRIMARY KEY REFERENCES records(id), version INTEGER NOT NULL, grant_id TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS drafts(title TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL,
 written_at INTEGER NOT NULL, collection TEXT NOT NULL DEFAULT 'unsorted', PRIMARY KEY(title,version));
CREATE TABLE IF NOT EXISTS focus_state(
 record_id TEXT PRIMARY KEY REFERENCES records(id), mode TEXT NOT NULL CHECK(mode IN('open','waiting','parked','closed')),
 resume_ms INTEGER, version INTEGER NOT NULL, changed_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS focus_shown(
 wake_id TEXT NOT NULL, record_id TEXT NOT NULL, shown_at INTEGER NOT NULL,
 PRIMARY KEY(wake_id,record_id));
CREATE INDEX IF NOT EXISTS focus_recent ON focus_shown(record_id,shown_at);
CREATE TABLE IF NOT EXISTS plan_slots(record_id TEXT PRIMARY KEY REFERENCES records(id), due_at INTEGER NOT NULL, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,hash TEXT NOT NULL,result TEXT NOT NULL CHECK(json_valid(result)));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,event TEXT NOT NULL,entity TEXT NOT NULL,actor TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS wakes(id TEXT PRIMARY KEY,dedupe TEXT NOT NULL UNIQUE,source TEXT NOT NULL CHECK(source IN('base','bot','manual','day_close','plan','tick')),
 due_at INTEGER NOT NULL,window_end INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','leased','done','cancelled','expired','failed')),
 owner TEXT,lease_until INTEGER,reason TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL,CHECK(window_end>due_at));
CREATE INDEX IF NOT EXISTS wakes_due ON wakes(status,due_at);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,wake_id TEXT NOT NULL UNIQUE REFERENCES wakes(id),status TEXT NOT NULL CHECK(status IN('open','waiting','paused','finished','failed')),
 frame TEXT NOT NULL CHECK(json_valid(frame)),created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT NOT NULL REFERENCES sessions(id),kind TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS activities(id TEXT PRIMARY KEY,schedule_id TEXT REFERENCES records(id),schedule_revision INTEGER,topic_id TEXT NOT NULL REFERENCES topics(id),
 action_id TEXT NOT NULL REFERENCES catalog(id),status TEXT NOT NULL CHECK(status IN('ready','running','paused','completed','partial','failed','unknown')),
 local_date TEXT NOT NULL,checkpoint TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(checkpoint)),created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS budgets(day TEXT PRIMARY KEY,used_cost INTEGER NOT NULL DEFAULT 0,held_cost INTEGER NOT NULL DEFAULT 0,
 used_seconds INTEGER NOT NULL DEFAULT 0,held_seconds INTEGER NOT NULL DEFAULT 0,used_calls INTEGER NOT NULL DEFAULT 0,held_calls INTEGER NOT NULL DEFAULT 0,extra_wakes INTEGER NOT NULL DEFAULT 0,
 CHECK(min(used_cost,held_cost,used_seconds,held_seconds,used_calls,held_calls,extra_wakes)>=0));
CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,activity_id TEXT REFERENCES activities(id),day TEXT NOT NULL REFERENCES budgets(day),status TEXT NOT NULL,
 reserved_cost INTEGER NOT NULL,reserved_seconds INTEGER NOT NULL,reserved_calls INTEGER NOT NULL,input_hash TEXT NOT NULL,
 actual_cost INTEGER,actual_seconds INTEGER,actual_calls INTEGER,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,request_id TEXT NOT NULL UNIQUE REFERENCES requests(id),payload TEXT NOT NULL CHECK(json_valid(payload)),created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,day TEXT NOT NULL,revision INTEGER NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),hash TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','sending','acked','retry','parked')),attempts INTEGER NOT NULL DEFAULT 0,next_at INTEGER NOT NULL,
 lease_until INTEGER,owner TEXT,ack TEXT,error TEXT,UNIQUE(day,revision));
-- 能力指向：一个能力靠什么干活。只登记，不复制文件。
-- manual=手写流程 / plugin=本地插件目录 / toolkit=路径工具包
CREATE TABLE IF NOT EXISTS capability_binding(
 action_id TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN('manual','plugin','toolkit','api')),
 ref TEXT NOT NULL DEFAULT '', entry TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
 flow TEXT NOT NULL DEFAULT '', tools TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(tools)), updated_at INTEGER NOT NULL);
-- API 注入：一个能力由某个 API 端点提供。
-- source=astrbot 用 AstrBot 里已经配好的 provider；source=custom 是自己填的 key+url。
-- api_key 只写不读：接口永远不回明文，只回掩码。
CREATE TABLE IF NOT EXISTS capability_api(
 action_id TEXT PRIMARY KEY,
 source TEXT NOT NULL CHECK(source IN('astrbot','custom')),
 provider_id TEXT NOT NULL DEFAULT '',
 base_url TEXT NOT NULL DEFAULT '',
 api_key TEXT NOT NULL DEFAULT '',
 model TEXT NOT NULL DEFAULT '',
 api_type TEXT NOT NULL DEFAULT 'openai',
 extra TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(extra)),
 updated_at INTEGER NOT NULL);
-- AI 修一下的账本：动了哪个文件、改前改后、备份在哪，一条都不许丢
CREATE TABLE IF NOT EXISTS capability_fix(
 id TEXT PRIMARY KEY, action_id TEXT NOT NULL, mode TEXT NOT NULL DEFAULT '',
 ref TEXT NOT NULL DEFAULT '', diagnosis TEXT NOT NULL DEFAULT '',
 patches TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(patches)),
 dropped TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(dropped)),
 files TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(files)),
 backups TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(backups)),
 reload TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'applied',
 created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS capability_fix_recent ON capability_fix(action_id,created_at);
-- 每次 AI 检测的现场都留一份，出了问题能翻回来
CREATE TABLE IF NOT EXISTS capability_probe(
 id TEXT PRIMARY KEY, action_id TEXT NOT NULL, mode TEXT NOT NULL, ref TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL CHECK(status IN('ok','broken','empty')), command TEXT NOT NULL DEFAULT '',
 exit_code INTEGER, elapsed_ms INTEGER NOT NULL DEFAULT 0,
 stdout TEXT NOT NULL DEFAULT '', stderr TEXT NOT NULL DEFAULT '',
 verdict TEXT NOT NULL DEFAULT '', advice TEXT NOT NULL DEFAULT '', provider TEXT NOT NULL DEFAULT '',
 strategy TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS capability_probe_recent ON capability_probe(action_id,created_at);
CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records BEGIN SELECT RAISE(ABORT,'archive only'); END;
CREATE TRIGGER IF NOT EXISTS revisions_no_delete BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS revisions_no_update BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS receipts_no_delete BEFORE DELETE ON receipts BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS receipts_no_update BEFORE UPDATE ON receipts BEGIN SELECT RAISE(ABORT,'append only'); END;

-- 2026-12-15 第五轮：一次独处里实际做成了什么。只记指针与状态，不存正文和二进制。
CREATE TABLE IF NOT EXISTS outcomes(
 id TEXT PRIMARY KEY, op_key TEXT NOT NULL DEFAULT '', wake_id TEXT NOT NULL DEFAULT '', session_id TEXT NOT NULL DEFAULT '',
 schedule_id TEXT NOT NULL DEFAULT '', schedule_revision INTEGER NOT NULL DEFAULT 0,
 persona TEXT NOT NULL DEFAULT '', tool_name TEXT NOT NULL DEFAULT '', tool_key TEXT NOT NULL DEFAULT '',
 kind TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
 artifact TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(artifact)), created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS outcomes_created ON outcomes(created_at);
CREATE INDEX IF NOT EXISTS outcomes_wake ON outcomes(wake_id);

-- 2026-12-15（5.3）：重复阅读统计 + 上次独处没做完的进度
CREATE TABLE IF NOT EXISTS read_log(
 id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
 session_id TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS read_log_rec ON read_log(record_id, revision, at);
CREATE TABLE IF NOT EXISTS wake_progress(
 wake_id TEXT PRIMARY KEY, session_id TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '',
 note TEXT NOT NULL DEFAULT '', artifact TEXT NOT NULL DEFAULT '{}', updated_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS wake_progress_at ON wake_progress(updated_at);


-- 2026-12-28：主动发消息时留下的「来路」。不进聊天记录，只跟着那个会话的上下文被看到。
CREATE TABLE IF NOT EXISTS chat_context(
 id TEXT PRIMARY KEY, umo TEXT NOT NULL, at_ms INTEGER NOT NULL,
 about TEXT NOT NULL DEFAULT '', body TEXT NOT NULL,
 wake_id TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS chat_context_umo ON chat_context(umo, at_ms);


-- 2026-12-28：作品集（一本"书"）。书架上一本本摆着，稿子（drafts）用 collection 指到自己的书。
-- seen_at 是最后一次翻开的时刻：updated_at 比它新，书架上的书就挂一个小提示。
CREATE TABLE IF NOT EXISTS collections(
 id TEXT PRIMARY KEY, title TEXT NOT NULL UNIQUE, brief TEXT NOT NULL DEFAULT '',
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, seen_at INTEGER NOT NULL DEFAULT 0,
 cover TEXT NOT NULL DEFAULT '', cover_mode TEXT NOT NULL DEFAULT '', cover_at INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS collections_updated ON collections(updated_at);
-- cover：书的封面（media/journal/<名字>，和手札配图同一个目录）；
-- cover_mode：'baked' 图里自带书名 / 'typeset' 图 + 书页上另排书名。


-- 2026-12-28：留言板。望山留的言（不强制、只是让独处看一眼）和她的回言。
-- shown_at：第一次在独处材料里亮过的时刻；read_at：望山看过回言的时刻。
CREATE TABLE IF NOT EXISTS guestbook(
 id TEXT PRIMARY KEY, body TEXT NOT NULL, created_at INTEGER NOT NULL,
 shown_at INTEGER NOT NULL DEFAULT 0,
 reply TEXT NOT NULL DEFAULT '', replied_at INTEGER NOT NULL DEFAULT 0,
 read_at INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS guestbook_created ON guestbook(created_at);
