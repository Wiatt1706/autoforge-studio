"""Bounded, authenticated screen transport for networks without an ICE route."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time

import cv2
import numpy as np
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.remote import access, signature


_TILE = 128  # aligned to JPEG MCU boundaries, including 4:2:0 encoders
_PROFILES = {
    # longest edge, JPEG quality, maximum fps, soft bytes/sec
    "clear": (1920, 86, 18, 450_000),
    "balanced": (1440, 80, 14, 300_000),
    "economy": (960, 70, 9, 125_000),
}


def _tiles(pixels):
    """Keep only digests between captures, never a raw copy of the desktop."""
    h, w = pixels.shape[:2]
    return tuple(hashlib.sha256(np.ascontiguousarray(pixels[y:y+_TILE, x:x+_TILE])).digest()
                 for y in range(0, h, _TILE) for x in range(0, w, _TILE))


def _bounds(before, after, w, h):
    columns = (w + _TILE - 1) // _TILE
    changed = [divmod(i, columns) for i, (a, b) in enumerate(zip(before, after)) if a != b]
    if not changed:
        return None
    rows, cols = zip(*changed)
    x, y = min(cols) * _TILE, min(rows) * _TILE
    right = min(w, (max(cols) + 1) * _TILE)
    bottom = min(h, (max(rows) + 1) * _TILE)
    if (right - x) * (bottom - y) >= w * h * .75:
        return None
    return x, y, right, bottom


class DesktopStream:
    """One connection, one capture at a time, no queue of old screens.

    WebSocket and HTTP use the same session keys and sequence spaces. The
    tunnel can forward binary data without seeing the desktop or the keys.
    """
    def __init__(self, session):
        self.session = session
        self.video = AESGCM(bytes.fromhex(signature(session.key, session.nonce, "frames")))
        self.control = AESGCM(bytes.fromhex(signature(session.key, session.nonce, "inputs")))
        self.sent = self.received = self.ack = self.poll = 0
        self.last_frame = 0.0
        self._pacing = 0.0
        self._image = 0
        self._fingerprint = None
        self._refresh = 0.0
        self._reuse = False
        self._partial = False
        self.capturing = asyncio.Lock()
        self.socket = False

    def active(self):
        return not self.session.closed.is_set() and access.valid(self.session.key)

    def heartbeat(self, data: dict):
        # HTTPS clients may include a signed acknowledgement in their next
        # frame request. That path cannot supply a mouse or keyboard command.
        if type(data.get("frame")) is int and self.ack < data["frame"] <= self.sent:
            self._reuse = data.get("reuse") is True
            self._partial = self._reuse and data.get("partial") is True
            self.ack = data["frame"]
        self.session.receive(data, False)

    def receive(self, packet: bytes):
        if not self.active() or not 28 <= len(packet) <= 32768:
            raise PermissionError
        seq = int.from_bytes(packet[:12], "big")
        if seq <= self.received:
            raise PermissionError
        try:
            batch = json.loads(self.control.decrypt(packet[:12], packet[12:], None))
        except (InvalidTag, ValueError, UnicodeError):
            raise PermissionError
        if not isinstance(batch, list) or not 0 < len(batch) <= 128:
            raise PermissionError
        self.received = seq
        for data in batch:
            if not isinstance(data, dict):
                raise PermissionError
            op = data.get("op")
            try:
                if op == "alive":
                    self.heartbeat(data)
                else:
                    self.session.receive(data, op in ("move", "hover"))
            except Exception:
                self.session.end()
                raise

    def _capture(self, limit: int, quality: int, confirmed, partial: bool):
        frame = self.session.screen.read(self.session.size, limit)
        pixels = frame.to_ndarray(format="bgr24")
        fingerprint = (quality, pixels.shape, _tiles(pixels))
        if fingerprint == confirmed:
            return fingerprint, b"", None
        rect = None
        if partial and confirmed and fingerprint[:2] == confirmed[:2]:
            h, w = pixels.shape[:2]
            rect = _bounds(confirmed[2], fingerprint[2], w, h)
            if rect:
                x, y, right, bottom = rect
                pixels = pixels[y:bottom, x:right]
        ok, jpg = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise RuntimeError("桌面编码失败")
        return fingerprint, jpg.tobytes(), rect

    async def frame(self) -> bytes:
        async with self.capturing:
            if not self.active():
                raise PermissionError
            profile = self.session.track.profile
            limit, quality, fps, budget = _PROFILES.get(profile, _PROFILES["balanced"])
            if self.session.idle:
                fps = 5
            gap = max(1 / fps, self._pacing)
            await asyncio.sleep(max(0, self.last_frame + gap - time.monotonic()))
            # A disconnect during pacing may have already stopped the
            # capture thread. Do not enqueue a final read after screen.close.
            if not self.active():
                raise PermissionError
            self.last_frame = time.monotonic()
            try:
                refresh = self.last_frame >= self._refresh
                confirmed = self._reuse and self.ack >= self._image and not refresh
                base = self._image
                fingerprint, jpg, rect = await self.session.loop.run_in_executor(
                    self.session.pool, self._capture, limit, quality,
                    self._fingerprint if confirmed else None, self._partial)
            except asyncio.CancelledError:
                if self.session.closed.is_set():
                    raise PermissionError from None
                raise
            except Exception:
                self.session.end()
                raise
            if not self.active():
                raise PermissionError
            self.sent += 1
            iv = self.sent.to_bytes(12, "big")
            # Only update the base after a successful capture. The deadline
            # forces an independent frame even during continuous small edits.
            if refresh or self._fingerprint != fingerprint:
                self._image, self._fingerprint = self.sent, fingerprint
            if jpg and not rect:
                self._refresh = self.last_frame + 20
            info = {**self.session.sample(), "image": self._image, "inline_ack": True,
                    "partial": True, "profile": profile}
            if rect:
                info.update(base=base, patch=rect[:2])
            meta = json.dumps(info, separators=(",", ":")).encode()
            packet = iv + self.video.encrypt(iv, meta + b"\n" + jpg, None)
            self._pacing = min(.16, len(packet) / budget)
            return packet

    async def serve(self, ws):
        async def receive():
            while self.active():
                self.receive(await ws.receive_bytes())

        async def send():
            while self.active():
                # Keep at most two ordinary frames in flight. A sparse probe
                # lets a stalled decoder recover without buffering a movie.
                # Do not send a second full screen while the phone is still
                # decoding the initial image and negotiating partial updates.
                pending_image = (self._partial or self.ack == 0) and self._image > self.ack
                if (pending_image or self.sent - self.ack >= 2) and time.monotonic() - self.last_frame < .42:
                    await asyncio.sleep(.02)
                    continue
                await asyncio.wait_for(ws.send_bytes(await self.frame()), timeout=3)

        tasks = [asyncio.create_task(receive()), asyncio.create_task(send())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
