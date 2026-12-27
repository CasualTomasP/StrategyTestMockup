"""Stop user strategy code that never returns (an endless loop at import or in on_bar)."""

from __future__ import annotations

import ctypes
import threading


class Interruptible:
    """`with` block in which `fire()`, called from another thread, raises `exc` in the thread running the block.

    shortcut: only Python code can be stopped; a hang inside one C call (time.sleep, a socket) lasts until it returns.
    Run strategies in a worker process if that matters."""

    def __init__(self, exc: type[BaseException]):
        self._exc = exc
        self._lock = threading.Lock()
        self._thread: int | None = None

    def _raise(self, exc) -> None:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self._thread), exc and ctypes.py_object(exc))

    def __enter__(self):
        self._thread = threading.get_ident()
        return self

    def __exit__(self, *_):
        with self._lock:
            self._raise(None)              # one that was sent but not raised yet must not hit the code after the block
            self._thread = None

    def fire(self) -> None:
        with self._lock:
            if self._thread is not None:
                self._raise(self._exc)
