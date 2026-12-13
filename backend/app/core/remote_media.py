"""A pull-based WebRTC video track with no backlog of desktop screenshots."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import ctypes
from fractions import Fraction
import json
import logging
import threading
import time

import cv2
import mss
import numpy as np
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from aiortc.mediastreams import MediaStreamError
from av import VideoFrame

from app.core.input_engine import HumanInterventionGuard, get_cursor_pos
from app.core.overlay_tools import RuntimeHUDProcess
from app.core.remote import Pointer, access
from app.core.runner import broadcaster, runner
from app.database import db

log = logging.getLogger(__name__)


def desktop_size() -> tuple[int, int]:
    user = ctypes.windll.user32
    return user.GetSystemMetrics(0), user.GetSystemMetrics(1)


class Screen:
    """Primary monitor only. The capture handle belongs to the single capture thread."""
    handle = None

    def read(self, size: tuple[int, int], limit: int) -> VideoFrame:
        if not self.handle:
            self.handle = mss.mss()
        w, h = size
        if desktop_size() != size or not ctypes.windll.user32.GetForegroundWindow():
            raise RuntimeError("桌面分辨率改变或已锁定")
        frame = np.asarray(self.handle.grab({"left": 0, "top": 0, "width": w, "height": h}))
        scale = min(1, limit / max(w, h))
        dims = (int(w * scale) & ~1, int(h * scale) & ~1)
        if dims != size:
            frame = cv2.resize(frame, dims, interpolation=cv2.INTER_AREA)
        return VideoFrame.from_ndarray(frame, format="bgra")

    def close(self) -> None:
        if self.handle:
            self.handle.close()


class DesktopVideo(VideoStreamTrack):
    # Prefer reducing temporal detail to making the desktop unreadable.
    PROFILES = {"clear": (1920, 24), "balanced": (1440, 16), "economy": (960, 12)}

    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session
        self.profile = "clear"
        self.limit, self.fps = self.PROFILES[self.profile]
        self.start = time.monotonic()
        self.last = 0.0

    def adapt(self, data: dict) -> None:
        profile = data.get("profile")
        if not isinstance(profile, str) or profile not in self.PROFILES:
            profile = "balanced" if data.get("low") else "clear"
        if profile == self.profile:
            return
        # Never resize the stream underneath a finger dragging on the phone.
        with self.session.pointer.lock:
            if not self.session.pointer.held:
                self.profile = profile
                self.limit, self.fps = self.PROFILES[profile]

    async def recv(self) -> VideoFrame:
        owner = self.session
        fps = min(5, self.fps) if owner.idle else self.fps
        await asyncio.sleep(max(0, self.last + 1 / fps - time.monotonic()))
        if owner.closed.is_set():
            raise MediaStreamError
        self.last = time.monotonic()
        try:
            frame = await owner.loop.run_in_executor(owner.pool, owner.screen.read, owner.size, self.limit)
        except Exception:
            owner.end()
            raise MediaStreamError
        if owner.closed.is_set():
            raise MediaStreamError
        frame.pts = round((self.last - self.start) * 90000)
        frame.time_base = Fraction(1, 90000)
        return frame


class Session:
    def __init__(self, key: str, pin: str, ice: list[dict]):
        self.key, self.pin = key, pin
        self.loop = asyncio.get_running_loop()
        self.stream = None
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(**s) for s in ice]))
        self.screen = Screen()
        self.size = desktop_size()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="RunfoldScreen")
        self.track = DesktopVideo(self)
        self.pointer = Pointer(*self.size, keyboard=access.keyboard, shortcuts=access.shortcuts)
        self.local_guard = HumanInterventionGuard(lambda *_: self.end(), lambda: False)
        self.indicator = None
        self.closed = threading.Event()
        self.release = self.end  # stable callback identity for the runner's lease
        self.command = None
        self.channels = set()
        self.created = time.monotonic()
        self.heartbeat = 0.0
        self.idle = False
        self.local_pointer = False
        self.ready = asyncio.Event()
        self.done = asyncio.Event()
        self.pc.on("datachannel", self._channel)
        self.pc.on("connectionstatechange", self._state)

    def _state(self):
        if not self.stream and self.heartbeat and self.pc.connectionState in ("failed", "closed"):
            self.end()

    async def answer(self, sdp: str) -> str:
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        if self.closed.is_set():
            raise RuntimeError("连接已结束")
        self.pc.addTrack(self.track)
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return self.pc.localDescription.sdp

    def _channel(self, channel):
        if self.stream:
            return
        if channel.label in self.channels or channel.label not in ("control", "motion"):
            self.end()
            return
        self.channels.add(channel.label)
        motion = channel.label == "motion"
        if not motion:
            self.command = channel
            self.ready.set()
        channel.on("close", lambda: self.end() if not self.stream and self.heartbeat else None)

        @channel.on("message")
        def receive(raw):
            if self.stream or not isinstance(raw, str) or len(raw) > 512:
                return
            try:
                self.receive(json.loads(raw), motion)
            except Exception:
                self.end()

    def receive(self, data: dict, motion: bool) -> None:
        if self.closed.is_set() or not isinstance(data, dict):
            return
        op = data.get("op")
        if not motion and op == "close":
            self.end()
            return
        # Time is measured on this PC. Extending the connection grace period
        # never gives stale commands or a held button a longer lifetime.
        now = time.monotonic()
        if not (0 <= now - float(data.get("tick", 0)) / 1000 <= .75):
            if not motion:
                self.pointer.release_late(data)
            return
        if not access.valid(self.key) or desktop_size() != self.size:
            self.end()
            return
        if op == "alive" and not motion:
            self.heartbeat = now
            self.idle = data.get("idle") is True
            if data.get("local_pointer") is True:
                self.local_pointer = True
            self.track.adapt(data)
        elif now - self.heartbeat < .8:
            self.idle = False
            self.pointer.apply(data, motion)
        elif not motion:
            self.pointer.release_late(data)

    def sample(self) -> dict:
        with self.pointer.lock:
            info = {"tick": int(time.monotonic() * 1000), "keyboard": self.pointer.keyboard,
                    "shortcuts": self.pointer.shortcuts, "middle": True, "batch_text": True,
                    "profile": self.track.profile, "local_pointer": True}
            # New phones only need a starting point. Keep reporting position
            # until an authenticated heartbeat opts out (legacy phones never do).
            if not self.local_pointer:
                x, y = get_cursor_pos()
                info.update(pointer_seq=self.pointer.seq, x=x / max(1, self.size[0] - 1),
                            y=y / max(1, self.size[1] - 1))
            return info

    def _watchdog(self):
        while not self.closed.wait(.08):
            now = time.monotonic()
            if self.indicator and (not self.indicator.proc or self.indicator.proc.poll() is not None):
                access.revoke()
                return
            self.pointer.expire(now)
            if (not access.valid(self.key)
                    or now - (self.heartbeat or self.created) > (10 if self.heartbeat else 25)):
                self.end()
                return

    async def supervise(self):
        threading.Thread(target=self._watchdog, name="RemoteInputWatchdog", daemon=True).start()
        try:
            await self.ready.wait()
            if not self.closed.is_set():
                self.indicator = await asyncio.to_thread(RuntimeHUDProcess, "远程桌面", "http://127.0.0.1", "remote-desktop")
                self.local_guard.start()
                self.local_guard.arm_grace(0)
            last_check = 0.0
            while not self.closed.is_set():
                now = time.monotonic()
                if now - last_check > 1:
                    last_check = now
                    config = await asyncio.to_thread(db.get_global_config)
                    if self.pin != config.mobile_pin.strip():
                        access.revoke()
                        break
                if (not self.stream and self.command and self.command.readyState == "open"
                        and self.command.bufferedAmount < 4096):
                    self.command.send(json.dumps(self.sample()))
                await asyncio.sleep(.15)
        except Exception:
            log.warning("远程控制连接已中断", exc_info=True)
        finally:
            self.end()
            self.local_guard.stop()
            if self.indicator:
                self.indicator.close()
            try:
                await self.pc.close()
                await self.loop.run_in_executor(self.pool, self.screen.close)
            finally:
                self.pool.shutdown(wait=False, cancel_futures=True)
                with access.lock:
                    if access.session is self:
                        access.session = None
                runner.release_remote(self.release)
                broadcaster.emit("remote_changed", {"busy": False})
                self.done.set()
                log.info("远程桌面会话已结束")

    def end(self):
        self.closed.set()
        self.pointer.close()
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.ready.set)
