"""One heavy RAM/GPU job on this Mac at a time (FLUX, LTX, render, the Ollama vision model).

A cross-process flock on factory/state/heavy.lock, re-entrant within a thread, so a job that already holds it
(e.g. the bake-off judging inside its own lock) never deadlocks, while other threads and processes wait their turn.
"""
import fcntl, pathlib, threading, time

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
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
            fcntl.flock(_local.f, fcntl.LOCK_UN)
            _local.f.close()
            _local.f = None
