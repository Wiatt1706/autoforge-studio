"""Bounded telemetry delivery from workflow threads to one network connection."""
from __future__ import annotations

import asyncio
from collections import deque
import json
import threading
from typing import Awaitable, Callable


class MobileOutbox:
    """One writer and at most one queued wakeup, even if the network stalls."""

    MOBILE_TYPES = frozenset({
        "run_log", "approval_created", "approval_resolved", "assist_created",
        "assist_changed", "remote_changed", "pool_updated", "run_started",
        "run_finished", "queue_updated", "sync_required", "pong",
    })
    CAPACITY = 32

    def __init__(self, send: Callable[[str], Awaitable], disconnect: Callable[[], Awaitable],
                 *, relayed: bool = False):
        self.relayed = relayed
        self._loop = asyncio.get_running_loop()
        self._ready = asyncio.Event()
        self._lock = threading.Lock()
        self._pending: deque[str] = deque()
        self._closed = False
        self._task = self._loop.create_task(self._write(send, disconnect))

    def _encode(self, kind: str, data: dict) -> str:
        event = {"type": kind, "data": data}
        frame = {"type": "event", "payload": event} if self.relayed else event
        return json.dumps(frame, ensure_ascii=False, default=str, separators=(",", ":"))

    def post(self, kind: str, data: dict) -> None:
        # Relays may also have older subscribers. Only filter the explicitly
        # negotiated mobile connection on a direct or tunneled link.
        if not self.relayed and kind not in self.MOBILE_TYPES:
            return
        if kind == "queue_updated" and not self.relayed:
            data = {}
        frame = self._encode(kind, data)
        with self._lock:
            if self._closed or self._loop.is_closed():
                return
            if kind == "run_log" and (len(self._pending) >= self.CAPACITY - 8 or len(frame) > 8192):
                return
            wake = not self._pending
            if len(self._pending) >= self.CAPACITY or len(frame) > 65536:
                self._pending.clear()
                self._pending.append(self._encode("sync_required", {}))
            if len(frame) <= 65536:
                self._pending.append(frame)
            if wake:
                self._loop.call_soon_threadsafe(self._ready.set)

    async def _write(self, send, disconnect):
        try:
            while True:
                await self._ready.wait()
                self._ready.clear()
                while True:
                    with self._lock:
                        if not self._pending or self._closed:
                            break
                        frame = self._pending.popleft()
                    await asyncio.wait_for(send(frame), timeout=5)
        except Exception:
            with self._lock:
                self._closed = True
                self._pending.clear()
            try:
                await asyncio.wait_for(disconnect(), timeout=2)
            except Exception:
                pass  # the connection may already have failed

    async def close(self):
        with self._lock:
            self._closed = True
            self._pending.clear()
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
