"""Paused dev installation only. Call under RuntimeGuard before Store initialization."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import tempfile
from .migration_preflight import Incompatible
from .activity_app import _SCHEMA


def digest(path):
    value = sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()


def structure(db):
    return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE lower(name) IN ('life_activity','life_activity_event','life_activity_decision')"))


def before_upgrade(path):
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as source:
        source.execute('BEGIN')
        actual = structure(source)
        if actual:
            with closing(sqlite3.connect(':memory:')) as expected:
                for ddl in _SCHEMA:
                    expected.execute(ddl)
                current = structure(expected)
                if actual == current:
                    return None
                old = dict(current)
                old['life_activity_event'] = old['life_activity_event'].replace(",'executed'", '')
                older = dict(old)
                del older['life_activity_decision']
                if actual not in (old, older):
                    raise Incompatible('unexpected activity schema')
        parent = path.parent/'pre_dev7'
        if parent.is_symlink() or parent.resolve()!=parent:
            raise Incompatible('redirected snapshot directory')
        parent.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix='legacy_',dir=parent))
        temp = folder/'copy.tmp'
        with closing(sqlite3.connect(temp)) as target:
            source.backup(target)
            target.execute('PRAGMA journal_mode=DELETE')
            if (target.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or
                    target.execute('PRAGMA foreign_key_check').fetchone()):
                raise Incompatible('invalid legacy snapshot')
        final = folder/'life.sqlite3'
        temp.rename(final)
        pin = digest(final)
        (folder/'sha256.txt').write_text(pin,'ascii')
        return final


def restore_copy(snapshot, pin, destination):
    """Offline recovery into a new directory only. Never replace an active DB."""
    import shutil
    if digest(snapshot)!=pin:
        raise Incompatible('snapshot checksum mismatch')
    destination.parent.mkdir(exist_ok=False)
    with snapshot.open('rb') as src, destination.open('xb') as out:
        shutil.copyfileobj(src,out)
    if digest(destination)!=pin:
        raise Incompatible('restore checksum mismatch')
