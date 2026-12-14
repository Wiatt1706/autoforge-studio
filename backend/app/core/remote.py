"""Local opt-in and input state for an attended, single-controller desktop share."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.database import VaultCipher
from app.core.input_engine import InputEngine


def signature(key: str, *parts: str) -> str:
    return hmac.new(key.encode(), "\n".join(parts).encode(), hashlib.sha256).hexdigest()


class DesktopUnavailable(RuntimeError):
    """The interactive desktop cannot currently be captured."""


class DesktopAccess:
    """One paired phone. Only an unused pairing code and challenges expire."""

    def __init__(self, path: Path | None = None) -> None:
        self.lock = threading.RLock()
        self._path = path
        self._cipher = VaultCipher() if path else None
        self._key = ""
        self._code = ""
        self.binding = ""
        self.direct = False
        self._expires = 0.0
        self._nonces: dict[str, float] = {}
        self.keyboard = False
        self.shortcuts = False
        self.clipboard = False
        # Only the last accepted session can sign a continuation. This is
        # intentionally volatile, unlike the long-lived device binding.
        self.resume_id = ""
        self.session: Any = None
        if path and path.exists():
            try:
                saved = json.loads(self._cipher.decrypt(path.read_text("ascii")))
                if len(saved["key"]) == 64 and saved["binding"]:
                    self.binding = saved["binding"]
                    self.keyboard = saved["keyboard"] is True
                    self.shortcuts = self.keyboard and saved.get("shortcuts") is True
                    self.clipboard = saved.get("clipboard", True) is True
                    self.direct = saved["direct"] is True
                    self._key = saved["key"]
            except (OSError, ValueError, KeyError, TypeError):
                pass  # Damaged or unreadable grants never authorize a session.

    @property
    def busy(self) -> bool:
        return self.session is not None

    def status(self) -> dict:
        with self.lock:
            return {"pairing": bool(self._code and self._expires > time.monotonic()),
                    "paired": bool(self._key), "busy": self.busy, "binding": self.binding,
                    "keyboard": self.keyboard, "shortcuts": self.shortcuts, "direct": self.direct,
                    "clipboard": self.clipboard}

    def enable(self, *, keyboard: bool = False, direct: bool = True, shortcuts: bool = False,
               clipboard: bool = False) -> str:
        with self.lock:
            if self.busy or self._key:
                raise RuntimeError("请先撤销已绑定手机的权限")
            self._nonces.clear()
            self.keyboard = keyboard
            self.shortcuts = keyboard and shortcuts
            self.clipboard = clipboard
            self.direct = direct
            self._code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(20))
            self._expires = time.monotonic() + 300
            return self._code

    def _save(self, binding: str, key: str, direct: bool, keyboard: bool, shortcuts: bool, clipboard: bool) -> None:
        if self._path:
            data = json.dumps(dict(key=key, binding=binding, keyboard=keyboard,
                                   shortcuts=shortcuts, direct=direct, clipboard=clipboard))
            temp = self._path.with_suffix(".tmp")
            temp.write_text(self._cipher.encrypt(data), encoding="ascii")
            temp.replace(self._path)

    def permissions(self, binding: str, direct: bool, keyboard: bool, shortcuts: bool, clipboard: bool = False) -> None:
        with self.lock:
            if not self._key or binding != self.binding or self.busy:
                raise RuntimeError("请先断开远控并确认当前绑定的手机")
            self._save(binding, self._key, direct, keyboard, keyboard and shortcuts, clipboard)
            self.direct, self.keyboard, self.shortcuts = direct, keyboard, keyboard and shortcuts
            self.clipboard = clipboard
            self.resume_id = ""

    def pair(self, nonce: str, client: str, proof: str) -> tuple[str, str]:
        with self.lock:
            now = time.monotonic()
            if (now >= min(self._nonces.pop(nonce, 0), self._expires) or not self._code
                    or not hmac.compare_digest(signature(self._code, nonce, "pair", client), proof)):
                raise PermissionError("连接二维码无效或已过期，请在电脑上重新生成")
            key = signature(self._code, nonce, "device", client)
            # Both sides can derive the ID before committing. A lost HTTP reply
            # must not leave the only valid device key stranded on the PC.
            binding = signature(self._code, nonce, "binding", client)[:32]
            self._save(binding, key, self.direct, self.keyboard, self.shortcuts, self.clipboard)
            self.binding, self._key = binding, key
            self._code = ""
            self._nonces.clear()
            return binding, signature(key, nonce, "paired", binding)

    def disconnect(self) -> None:
        with self.lock:
            self.resume_id = ""
            self._nonces.clear()
            session = self.session
        if session:
            session.end()

    def revoke(self) -> None:
        with self.lock:
            self._key = ""
            self._code = self.binding = ""
            self.direct = False
            self._expires = 0
            self.keyboard = False
            self.shortcuts = False
            self.clipboard = False
            self._nonces.clear()
            try:
                if self._path:
                    self._path.unlink(missing_ok=True)
            finally:
                self.disconnect()

    def challenge(self) -> str:
        with self.lock:
            now = time.monotonic()
            if not self._key and (not self._code or now >= self._expires):
                raise PermissionError("请在电脑「连接手机」中生成连接二维码")
            self._nonces = {n: d for n, d in self._nonces.items() if d > now}
            if len(self._nonces) >= 32:
                raise RuntimeError("请求过于频繁，请稍后再试")
            nonce = secrets.token_urlsafe(24)
            self._nonces[nonce] = now + 45
            return nonce

    def verify(self, nonce: str, proof: str, *parts: str, consume: bool = True) -> str:
        with self.lock:
            until = self._nonces.get(nonce, 0)
            if consume:
                self._nonces.pop(nonce, None)
            if (time.monotonic() >= until or not self._key
                    or not proof.isascii() or not hmac.compare_digest(signature(self._key, nonce, *parts), proof)):
                raise PermissionError("设备校验失败，请检查绑定状态后重连")
            return self._key

    def valid(self, key: str) -> bool:
        with self.lock:
            return bool(key) and key == self._key


access = DesktopAccess(DATA_DIR / ".remote-device")


class Pointer:
    """Apply absolute samples, never resurrect a cancelled or finished gesture."""

    MODIFIERS = frozenset(("ctrl", "alt", "shift", "win"))
    SPECIAL_KEYS = frozenset(("esc", "tab", "enter", "backspace", "space", "delete", "insert",
                              "home", "end", "pageup", "pagedown", "left", "right", "up", "down",
                              *(f"f{i}" for i in range(1, 13))))

    def __init__(self, width: int, height: int, engine: Any = None, keyboard: bool = False,
                 shortcuts: bool = False, origin_x: int = 0, origin_y: int = 0) -> None:
        self.engine = engine or InputEngine(human_like=False)
        self.width, self.height = width, height
        self.origin_x, self.origin_y = origin_x, origin_y
        self.keyboard = keyboard
        self.shortcuts = keyboard and shortcuts
        self.seq = -1
        self.gesture = -1
        self.held = ""
        self.lock = threading.RLock()
        self.closed = False
        self.last_hold = 0.0
        self.hold_seq = -1
        self.hover_seq = -1

    def _release(self) -> None:
        if self.held:
            self.engine.mouse_up(self.held)
            self.held = ""

    def set_bounds(self, width: int, height: int, origin_x: int = 0, origin_y: int = 0) -> None:
        with self.lock:
            self._release()
            self.width, self.height = width, height
            self.origin_x, self.origin_y = origin_x, origin_y

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self._release()

    def interrupt(self) -> None:
        """End a drag on transport loss without closing the controller's lease."""
        with self.lock:
            self._release()

    def expire(self, now: float) -> bool:
        with self.lock:
            if self.held and now - self.last_hold > .8:
                self._release()
                return True
            return False

    def release_late(self, data: dict) -> None:
        """A delayed release may lift this button, never move it or end another gesture."""
        with self.lock:
            if (data.get("op") in ("cancel", "up") and type(data.get("gesture")) is int
                    and data["gesture"] == self.gesture and self.held):
                self._release()

    def reserve_text(self, data: dict) -> bool:
        """Reserve the reliable sequence before handing text to the input worker."""
        seq, gesture, text = data.get("seq"), data.get("gesture"), data.get("text")
        mode = data.get("mode", "auto")
        max_len = 8192 if mode == "paste" else 128
        extra_ok = ("\u200d", "\u00a0", "\n", "\r", "\t") if mode == "paste" else ("\u200d", "\u00a0")
        with self.lock:
            if (self.closed or self.held or not self.keyboard
                    or type(seq) is not int or seq <= self.seq
                    or type(gesture) is not int or gesture < self.gesture
                    or mode not in ("auto", "keys", "paste")
                    or (mode == "paste" and not self.shortcuts)
                    or not isinstance(text, str) or not 0 < len(text) <= max_len
                    or not all(ch.isprintable() or ch in extra_ok for ch in text)):
                return False
            self.seq = seq
            return True

    def _chord(self, modifiers: list, key: str) -> None:
        # One reliable message per shortcut. No modifier remains held between
        # network packets, even when a later key fails or the phone disconnects.
        if (not isinstance(modifiers, list) or len(modifiers) > 4
                or not all(isinstance(m, str) and m in self.MODIFIERS for m in modifiers)
                or len(set(modifiers)) != len(modifiers) or not isinstance(key, str)):
            return
        if not (key in self.SPECIAL_KEYS or (key == "win" and not modifiers)
                or (modifiers and len(key) == 1 and key.isascii()
                    and (key.isalnum() or key in "-=[]\\;',./`"))):
            return
        with ExitStack() as release:
            for part in [*modifiers, key]:
                self.engine.key_down(part)
                release.callback(self.engine.key_up, part)

    def apply(self, data: dict, moves: bool = False) -> None:
        op, seq, gesture = data.get("op"), data.get("seq"), data.get("gesture")
        if type(seq) is not int or type(gesture) is not int or moves != (op in ("move","hover")):
            return
        with self.lock:
            if self.closed or gesture < self.gesture:
                return
            # Reliable holds and unordered motion can cross in flight. Moving
            # the pointer must neither discard a fresh hold nor extend it.
            if op == "hold":
                if self.held and gesture == self.gesture and seq > self.hold_seq:
                    self.hold_seq = seq
                    self.last_hold = time.monotonic()
                return
            if seq <= self.seq:
                return
            if op == "cancel":
                self._release()
                self.seq, self.gesture = seq, gesture
                return
            if op == "chord" and self.shortcuts and not self.held:
                self.seq = seq
                self._chord(data.get("modifiers"), data.get("key"))
                return
            if op == "key" and self.keyboard and not self.held:
                key = data.get("key")
                if key in ("enter", "tab", "backspace", "esc"):
                    self.engine.key_down(key)
                    self.engine.key_up(key)
                elif isinstance(key, str) and len(key) == 1 and key.isprintable():
                    self.engine._send_unicode_char(key)
                self.seq = seq
                return
            if op not in {"move", "up", "down", "scroll", "hover", "position", "middle"}:
                return
            if op in ("hover","position"):
                # An unordered hover may overtake an earlier click on the
                # reliable channel. It must never suppress that click.
                if self.held or seq <= self.hover_seq:
                    return
            elif op in ("down", "middle"):
                if self.held or gesture <= self.gesture:
                    return
            elif op == "scroll":
                if self.held:
                    return
                delta = data.get("delta")
                amount = data.get("amount")
                if delta is not None:
                    if type(delta) is not int or delta == 0 or not -720 <= delta <= 720:
                        return
                elif type(amount) is not int or amount == 0 or not -12 <= amount <= 12:
                    return
            elif gesture != self.gesture or not self.held:
                return
            u, v = data.get("x"), data.get("y")
            if not all(type(x) in (float, int) and 0 <= x <= 1 and math.isfinite(x) for x in (u, v)):
                self._release()
                return
            self.engine.move_to(
                self.origin_x + round(u * (self.width - 1)),
                self.origin_y + round(v * (self.height - 1)),
            )
            if op == "hover":
                self.hover_seq = seq
                return
            self.seq = seq
            if op in ("down", "middle"):
                self.gesture = gesture
                self.hold_seq = seq
                self.last_hold = time.monotonic()
                self.held = "middle" if op == "middle" else "right" if data.get("right") is True else "left"
                self.engine.mouse_down(self.held)
                if op == "middle":
                    self._release()
            elif op == "up":
                self._release()
            elif op == "scroll":
                delta = data.get("delta")
                horizontal = data.get("horizontal") is True
                if delta is not None:
                    self.engine.scroll(clicks=0, delta=int(delta), horizontal=horizontal, smooth=False)
                else:
                    self.engine.scroll(clicks=int(data["amount"]), horizontal=horizontal, smooth=False)
