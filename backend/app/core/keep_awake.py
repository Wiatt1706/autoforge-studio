"""Windows unattended keep-awake guard using SetThreadExecutionState.

Prevents Windows from automatically entering sleep or idle auto-lock while the
Runfold engine is running unattended, so remote mobile takeover and scheduled
workflows remain reachable 24/7 (users can simply turn off the physical monitor
power button when away instead of locking with Win+L).
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


class KeepAwakeGuard:
    """Periodically asserts Windows execution state on a dedicated thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self) -> None:
        if sys.platform != "win32" or os.environ.get("RUNFOLD_ALLOW_SLEEP", "").strip() == "1":
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="RunfoldKeepAwake",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=1.5)

    def _loop(self) -> None:
        # SetThreadExecutionState is per-thread on Windows; keep asserting and
        # clearing on the exact same background thread.
        set_state = getattr(getattr(ctypes, "windll", None), "kernel32", None)
        fn = getattr(set_state, "SetThreadExecutionState", None) if set_state else None
        if not fn:
            return
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
        try:
            while not self._stop.is_set():
                try:
                    res = fn(flags)
                    self._active = bool(res)
                except Exception:
                    self._active = False
                self._stop.wait(45.0)
        finally:
            self._active = False
            try:
                fn(ES_CONTINUOUS)
            except Exception:
                pass


keep_awake_guard = KeepAwakeGuard()
