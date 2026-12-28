from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading

# 2026-12-11：绑定表加了 API 注入，老库上的 CHECK 只认三种，得把表换掉。
# SQLite 改不了 CHECK，只能重命名 → 建新表 → 搬数据 → 删旧表。
BINDING_DDL = """CREATE TABLE capability_binding(
 action_id TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN('manual','plugin','toolkit','api')),
 ref TEXT NOT NULL DEFAULT '', entry TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
 flow TEXT NOT NULL DEFAULT '', tools TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(tools)),
 updated_at INTEGER NOT NULL)"""


# 2026-12-11：日程自己也能带一条唤醒（source='plan'），老的 CHECK 只认四种，得换表。
# 2026-12-12：心跳（source='tick'）——独处改成每分钟一拍、一直醒着，再加一种来源。
WAKES_DDL = """CREATE TABLE wakes(
 id TEXT PRIMARY KEY,dedupe TEXT NOT NULL UNIQUE,
 source TEXT NOT NULL CHECK(source IN('base','bot','manual','day_close','plan','tick')),
 due_at INTEGER NOT NULL,window_end INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','leased','done','cancelled','expired','failed')),
 owner TEXT,lease_until INTEGER,reason TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL,
 CHECK(window_end>due_at))"""


def _migrate(db):
    """只做加法式的修补，改完能直接用在老库上。"""
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' "
                     "and name='capability_binding'").fetchone()
    if row and "'api'" not in (row[0] or ''):
        db.execute('ALTER TABLE capability_binding RENAME TO capability_binding_legacy')
        db.execute(BINDING_DDL)
        db.execute('INSERT INTO capability_binding(action_id,mode,ref,entry,label,flow,tools,updated_at) '
                   'SELECT action_id,mode,ref,entry,label,flow,tools,updated_at '
                   'FROM capability_binding_legacy')
        db.execute('DROP TABLE capability_binding_legacy')

    # 醒来之后在线上待多久（awake_minutes）：让"醒一次"不等于"办完一件就下线"
    prof_cols = {item[1] for item in db.execute('PRAGMA table_info(profile)')}
    if prof_cols and 'awake_minutes' not in prof_cols:
        db.execute('ALTER TABLE profile ADD COLUMN awake_minutes INTEGER NOT NULL DEFAULT 15')
    # 醒着的最短时间：到点之前不许收工，免得"上线两分钟办完就走"
    if prof_cols and 'min_online_minutes' not in prof_cols:
        db.execute('ALTER TABLE profile ADD COLUMN min_online_minutes INTEGER NOT NULL DEFAULT 5')

    # 检测多了「agent 实测」这一路，得记下来这次是谁测的
    probe_cols = {item[1] for item in db.execute('PRAGMA table_info(capability_probe)')}
    if probe_cols and 'strategy' not in probe_cols:
        db.execute("ALTER TABLE capability_probe ADD COLUMN strategy TEXT NOT NULL DEFAULT ''")

    # wakes 换了 CHECK（多认一个 'plan'）。sessions 有外键指着它，
    # 所以 RENAME 时要用 legacy_alter_table 保住引用，别让 SQLite 把
    # sessions 的 REFERENCES 改写成 wakes_legacy——那样一 DROP 就悬空了。
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' and name='wakes'").fetchone()
    if row and ("'plan'" not in (row[0] or '') or "'tick'" not in (row[0] or '')):
        # 注意：legacy_alter_table / foreign_keys 在事务里设是无效的，
        # 所以这两个 pragma 由 Store._run_migrations 在事务外先摆好（踩过一次）。
        db.execute('ALTER TABLE wakes RENAME TO wakes_legacy')
        db.execute(WAKES_DDL)
        db.execute('INSERT INTO wakes(id,dedupe,source,due_at,window_end,status,owner,lease_until,reason,created_at) '
                   'SELECT id,dedupe,source,due_at,window_end,status,owner,lease_until,reason,created_at '
                   'FROM wakes_legacy')
        db.execute('DROP TABLE wakes_legacy')
        db.execute('CREATE INDEX IF NOT EXISTS wakes_due ON wakes(status,due_at)')

    # 2026-12-15 5.1轮：outcomes 加幂等键 op_key（round5 建的库没有这一列）
    try:
        cols = {item[1] for item in db.execute('PRAGMA table_info(outcomes)')}
    except Exception:
        cols = set()
    if cols and 'op_key' not in cols:
        db.execute("ALTER TABLE outcomes ADD COLUMN op_key TEXT NOT NULL DEFAULT ''")
    if cols:
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS outcomes_key ON outcomes(op_key) WHERE op_key<>''")

    # 2026-12-28：作品分集（书架上的书）。老库的 drafts 补一列 collection，
    # 老稿子全部先归到「散页」这本书里，之后用 life_studio 再分。
    try:
        dcols = {item[1] for item in db.execute('PRAGMA table_info(drafts)')}
    except Exception:
        dcols = set()
    if dcols and 'collection' not in dcols:
        db.execute("ALTER TABLE drafts ADD COLUMN collection TEXT NOT NULL DEFAULT 'unsorted'")
    if dcols:
        row = db.execute("SELECT 1 FROM collections WHERE id='unsorted'").fetchone()
        if not row:
            last = db.execute('SELECT coalesce(max(written_at),0) FROM drafts').fetchone()[0] or 0
            db.execute("INSERT OR IGNORE INTO collections(id,title,brief,created_at,updated_at,seen_at) "
                       "VALUES('unsorted','散页','还没归进哪本书的稿子',?,?,0)", (last, last))
        db.execute("UPDATE drafts SET collection='unsorted' WHERE collection='' OR collection IS NULL")

    # 2026-12-29：书的封面。老库的 collections 补三列（cover / cover_mode / cover_at）。
    try:
        ccols = {item[1] for item in db.execute('PRAGMA table_info(collections)')}
    except Exception:
        ccols = set()
    if ccols:
        if 'cover' not in ccols:
            db.execute("ALTER TABLE collections ADD COLUMN cover TEXT NOT NULL DEFAULT ''")
        if 'cover_mode' not in ccols:
            db.execute("ALTER TABLE collections ADD COLUMN cover_mode TEXT NOT NULL DEFAULT ''")
        if 'cover_at' not in ccols:
            db.execute("ALTER TABLE collections ADD COLUMN cover_at INTEGER NOT NULL DEFAULT 0")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._batch=threading.local()
        with self.transaction() as db:
            db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
        # 迁移单独一条连接：legacy_alter_table / foreign_keys 这两个 pragma
        # 在事务内设置是无效的，而重建表必须靠它们保住 sessions 的外键。
        self._run_migrations()
        with self.transaction() as db:
            row = db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
            if row and row[0] != '1': raise RuntimeError('Unsupported schema version')
            db.execute("INSERT OR IGNORE INTO metadata VALUES('schema_version','1')")

    def _run_migrations(self):
        db = self.connect()
        try:
            db.execute('PRAGMA foreign_keys=OFF')
            db.execute('PRAGMA legacy_alter_table=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                _migrate(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise
        finally:
            db.close()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA busy_timeout=5000')
        return db

    @contextmanager
    def transaction(self):
        if getattr(self._batch,'db',None) is not None:
            yield self._batch.db
            return
        with self.lock:
            guard = getattr(self, 'runtime_guard', None)
            if guard is not None:
                guard.require()
            db = self.connect()
            try:
                db.execute('BEGIN IMMEDIATE')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()

    @contextmanager
    def atomic(self):
        with self.transaction() as db:
            self._batch.db=db
            try:yield db
            finally:self._batch.db=None

    @contextmanager
    def read(self):
        if getattr(self._batch,'db',None) is not None:
            yield self._batch.db
            return
        from contextlib import nullcontext,closing
        guard=getattr(self,'runtime_guard',None)
        with guard.reading() if guard is not None else nullcontext():
            with closing(self.connect()) as db:
                db.execute('BEGIN')
                try:yield db
                finally:db.rollback()

    def backup(self, destination):
        target = Path(destination)
        if target.exists(): raise FileExistsError(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.read() as source:
            dest = sqlite3.connect(target)
            try:
                source.backup(dest)
            finally:
                dest.close()
