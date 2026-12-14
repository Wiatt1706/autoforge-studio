"""One confirmed text operation at a time, outside the media/event loop."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Callable

from app.core.input_engine import InputEngine, is_remote_desktop_foreground, set_clipboard_text, user32


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("active", wintypes.HWND), ("focus", wintypes.HWND),
                ("capture", wintypes.HWND), ("menu", wintypes.HWND),
                ("move", wintypes.HWND), ("caret", wintypes.HWND), ("rect", wintypes.RECT)]


def target_window() -> tuple[int, int]:
    info = _GuiThreadInfo()
    info.size = ctypes.sizeof(info)
    if user32.GetGUIThreadInfo(0, ctypes.byref(info)):
        return info.active or 0, info.focus or 0
    return user32.GetForegroundWindow() or 0, 0


def _stroke(engine: InputEngine, vk: int, modifier: int = 0) -> bool:
    """Finish every pressed key, even if focus or the connection is lost."""
    if modifier and not engine._send_vk_scancode(modifier):
        return False
    try:
        if not engine._send_vk_scancode(vk):
            return False
        try:
            time.sleep(.018)
        finally:
            released = engine._send_vk_scancode(vk, key_up=True)
    finally:
        modifier_up = not modifier or engine._send_vk_scancode(modifier, key_up=True)
    return released and modifier_up


def _paste_via_clipboard(engine: InputEngine, text: str, ready: Callable[[], bool],
                         on_clipboard_write: Callable[[int], None] | None = None) -> str:
    if not set_clipboard_text(text):
        return "clipboard"
    version = user32.GetClipboardSequenceNumber()
    if version and on_clipboard_write:
        on_clipboard_write(int(version))
    time.sleep(.4 if is_remote_desktop_foreground() else .04)
    if not ready():
        return "interrupted"
    if not version or user32.GetClipboardSequenceNumber() != version:
        return "clipboard"
    return "ok" if _stroke(engine, ord("V"), 0xA2) else "failed"


def write_text(engine: InputEngine, text: str, mode: str, target: tuple[int, int],
               active: Callable[[], bool], *, allow_remote_paste: bool = False,
               on_clipboard_write: Callable[[int], None] | None = None) -> str:
    """An OK confirms local Windows input dispatch, not the contents of another PC."""
    def ready():
        return active() and target_window() == target

    if not target[0] or not ready():
        return "interrupted"
    if mode == "paste":
        return _paste_via_clipboard(engine, text, ready, on_clipboard_write)

    remote_fg = is_remote_desktop_foreground()
    keys = mode == "keys" or remote_fg
    if keys:
        can_hw = text.isascii()
        codes: list[int] = []
        if can_hw:
            # Validate the whole string before dispatch. Never turn ordinary text
            # into a Ctrl/Alt shortcut on a different keyboard layout.
            codes = [user32.VkKeyScanW(ch) for ch in text]
            can_hw = not any(code < 0 or code >> 8 not in (0, 1) for code in codes)
        if not can_hw:
            if mode == "auto" and remote_fg and allow_remote_paste:
                return _paste_via_clipboard(engine, text, ready, on_clipboard_write)
            return "paste_required"
    for i, ch in enumerate(text):
        if not ready():
            return "interrupted"
        if keys:
            shift = bool(codes[i] & 0x100)
            if ch.isalpha() and user32.GetKeyState(0x14) & 1:
                shift = not shift
            if not _stroke(engine, codes[i] & 255, 0xA0 if shift else 0):
                return "failed"
        elif not engine._send_unicode_char(ch):
            return "failed"
        if i+1 < len(text):
            time.sleep(.024 if keys else .008)
    return "ok"
