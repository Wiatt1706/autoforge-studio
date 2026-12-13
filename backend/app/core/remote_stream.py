"""Bounded, authenticated screen transport for networks without an ICE route."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time

import cv2
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.remote import access, signature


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
        self.capturing = asyncio.Lock()
        self.socket = False

    def active(self):
        return not self.session.closed.is_set() and access.valid(self.session.key)

    def heartbeat(self, data: dict):
        # HTTPS clients may include a signed acknowledgement in their next
        # frame request. That path cannot supply a mouse or keyboard command.
        if type(data.get("frame")) is int:
            self._reuse = data.get("reuse") is True
            self.ack = max(self.ack, min(self.sent, data["frame"]))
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

    def _capture(self, low: bool, confirmed):
        frame = self.session.screen.read(self.session.size, 640 if low else 960)
        pixels = frame.to_ndarray(format="bgr24")
        # Compare a fresh capture before JPEG encoding. Never keep a copy of
        # desktop pixels between captures or acknowledge a failed capture.
        fingerprint = (low, pixels.shape, hashlib.sha256(pixels.tobytes()).digest())
        if fingerprint == confirmed:
            return fingerprint, b""
        ok, jpg = cv2.imencode(".jpg", pixels,
                               [cv2.IMWRITE_JPEG_QUALITY, 55 if low else 70])
        if not ok:
            raise RuntimeError("桌面编码失败")
        return fingerprint, jpg.tobytes()

    async def frame(self) -> bytes:
        async with self.capturing:
            if not self.active():
                raise PermissionError
            low = self.session.track.profile == "economy"
            fps = 5 if self.session.idle else (8 if low else 12)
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
                fingerprint, jpg = await self.session.loop.run_in_executor(
                    self.session.pool, self._capture, low, self._fingerprint if confirmed else None)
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
            # Retransmitted copies share an image ID, so an ACK delayed by
            # one frame still confirms the correct image. Periodically refresh.
            if refresh or self._fingerprint != fingerprint:
                self._image, self._fingerprint = self.sent, fingerprint
                self._refresh = self.last_frame + 8
            meta = json.dumps({**self.session.sample(), "image": self._image, "inline_ack": True}).encode()
            packet = iv + self.video.encrypt(iv, meta + b"\n" + jpg, None)
            # Pace large, changing screens toward 2 / 0.8 Mbit/s. The cap on
            # delay protects input freshness, so these are soft targets.
            self._pacing = min(.2, len(packet) / (100_000 if low else 250_000))
            return packet

    async def serve(self, ws):
        async def receive():
            while self.active():
                self.receive(await ws.receive_bytes())

        async def send():
            while self.active():
                # Keep at most two ordinary frames in flight. A sparse probe
                # lets a stalled decoder recover without buffering a movie.
                if self.sent - self.ack >= 2 and time.monotonic() - self.last_frame < .6:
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
