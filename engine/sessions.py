"""Global (cross-process) semaphore for headless LLM sessions.

N slot files under ~/.studio/sessions; a slot is taken by holding flock on it.
Locks die with the process, so crashes never leak slots. Replaceable by a
Redis token bucket when workers span machines.
"""
from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path

SLOT_DIR = Path(os.environ.get("STUDIO_HOME", Path.home() / ".studio")) / "sessions"
MAX_GLOBAL = int(os.environ.get("STUDIO_MAX_SESSIONS", "3"))


class GlobalSessionSlot:
    """Context manager: blocks until one of MAX_GLOBAL slots is free."""

    def __init__(self, poll: float = 1.0):
        self.poll = poll
        self._fh = None

    def __enter__(self):
        SLOT_DIR.mkdir(parents=True, exist_ok=True)
        while True:
            for i in range(MAX_GLOBAL):
                fh = open(SLOT_DIR / f"slot_{i}", "w")
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fh.write(str(os.getpid()))
                    fh.flush()
                    self._fh = fh
                    return self
                except OSError:
                    fh.close()
            time.sleep(self.poll)

    def __exit__(self, *exc):
        if self._fh:
            fcntl.flock(self._fh, fcntl.LOCK_UN)
            self._fh.close()
