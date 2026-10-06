"""One heavy RAM/GPU job on this Mac at a time (FLUX, LTX, render, the Ollama vision model).

A cross-process flock on factory/state/heavy.lock, re-entrant within a thread, so a job that already holds it
(e.g. the bake-off judging inside its own lock) never deadlocks, while other threads and processes wait their turn.
"""
import os, pathlib, threading, time

if os.name == "nt":
    import msvcrt

    def _try_lock(f):
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise BlockingIOError

    def _unlock(f):
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(f):
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(f):
        fcntl.flock(f, fcntl.LOCK_UN)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ST = ROOT / "factory" / "state"
LOCK = ST / "heavy.lock"
PAUSED = ST / "PAUSED"
_local = threading.local()


class heavy_lock:
    """Waits for the lock (aborting with InterruptedError if the factory gets paused, when `pausable`)."""

    def __init__(self, pausable=True):
        self.pausable = pausable

    def __enter__(self):
        if getattr(_local, "depth", 0):
            _local.depth += 1
            return self
        ST.mkdir(parents=True, exist_ok=True)
        f = open(LOCK, "a+")
        while True:
            try:
                _try_lock(f)
                break
            except BlockingIOError:
                if self.pausable and PAUSED.exists():
                    f.close()
                    raise InterruptedError
                time.sleep(2)
        _local.f, _local.depth = f, 1
        return self

    def __exit__(self, *a):
        _local.depth -= 1
        if _local.depth == 0:
            _unlock(_local.f)
            _local.f.close()
            _local.f = None
