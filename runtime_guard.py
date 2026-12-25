"""Local SQLite worker ownership. Cooperating versions share the same OS lock."""
import asyncio
import os
from pathlib import Path
import uuid
from threading import Condition
from contextlib import contextmanager


class WorkerBusy(RuntimeError):
    pass


class RuntimeGuard:
    def __init__(self, db_path):
        self.path = Path(str(Path(db_path).resolve()) + '.worker.lock')
        self.epoch = uuid.uuid4().hex
        self._file = None
        self._tasks = set()
        self.stopping = False
        self.paused = False
        self._closing = None
        self.store = None
        self._readers=0
        self._condition=Condition()

    @contextmanager
    def reading(self):
        with self._condition:
            self.require()
            self._readers+=1
        try:
            yield
        finally:
            with self._condition:
                self._readers-=1
                self._condition.notify_all()

    def _wait_readers(self):
        with self._condition:
            self._condition.wait_for(lambda:self._readers==0)

    @property
    def active(self):
        return self._file is not None and not self.stopping

    def acquire(self):
        if self._file is not None or self.stopping:
            raise WorkerBusy('worker already used')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = self.path.open('a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            f.close()
            raise WorkerBusy('生活调度锁不可用，未启动第二个工作者') from exc
        self._file = f
        return self

    def require(self, *, autonomous=False):
        if not self.active or (autonomous and self.paused):
            raise WorkerBusy('生活工作者已停止或暂停')

    def spawn(self, factory, name):
        self.require()
        task = asyncio.create_task(factory(), name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _drain(self):
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        # Cancellation cannot stop an already running to_thread write. Drain the
        # writer lock before releasing ownership. Queued writes check active again.
        if self.store is not None:
            def barrier():
                with self.store.lock:
                    pass
            await asyncio.to_thread(barrier)
        await asyncio.to_thread(self._wait_readers)
        if self._file is not None:
            self._file.close()
            self._file = None

    async def close(self):
        if self._closing is None:
            self.stopping = True
            self._closing = asyncio.create_task(self._drain())
        await asyncio.shield(self._closing)
