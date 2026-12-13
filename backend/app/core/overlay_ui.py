"""
Runfold Studio — Modern Anti-Aliased Canvas Floating UI (Zero Retro Win32 Widgets)
====================================================================================
- 2x-Supersampled Pillow (LANCZOS) anti-aliased pill buttons, custom geometric vector
  icons, shadcn-style toggle switches, segmented pill controls, and rounded input boxes.
- Native Win32 WS_EX_NOACTIVATE on Floating Recording Bar & HUD: clicking ANY tool
  button NEVER steals focus from the target app, so open dropdowns/popups stay OPEN!
- First-Class Mid-Recording Tools:
    1. 提取结果 : Live OCR region / CDP web element / clipboard capture with instant
                  preview, live cleaning pills, auto clipboard sync (Ctrl+V auto-binds
                  `{{var}}`!), and optional Data Pool push.
    2. 找图点   : 1-click freeze popup, crop icon, save template, insert `image_click`,
                  AND immediately click center so the target app advances seamlessly.
    3. 视觉巡检 : Branch-aware patrol (`main` / `else` 正常分支 / `then` 异常分支) +
                  OCR Click + Image Click.
    4. 用变量   : Live extracted results + Data Pools + Encrypted Secrets with seamless
                  instant paste & record.
    5. 手机协助 : Send cropped region live to Runfold Mobile and write back.
"""
from __future__ import annotations

import ctypes
import json
import locale
import re
import sys
import threading
import time
from typing import Any, Callable, Optional

from PIL import Image, ImageDraw, ImageTk

from app.core.input_engine import ensure_dpi_aware
from app.core.runtime_display import display_text as _hud_text

# ---- shadcn Daylight + Google Workspace Palette ----
C_BG = "#F5F8FF"
C_SUB = "#EAF1FF"
C_MUTED_BG = "#E6EEFF"
C_HOVER = "#D8E3F8"
C_BORDER = "#D8E3F8"
C_BORDER_STRONG = "#D4D4D8"

C_INK = "#152144"
C_SEC = "#38496C"
C_MUTED = "#526383"

C_BLUE = "#365CE5"
C_BLUE_HOVER = "#2542BE"
C_BLUE_TINT = "#EFF6FF"
C_BLUE_BORDER = "#BFDBFE"
C_BLUE_INK = "#1D4ED8"

C_CYAN_TINT = "#ECFEFF"
C_CYAN_BORDER = "#A5F3FC"
C_CYAN_INK = "#0E7490"

C_GREEN_TINT = "#F0FDF4"
C_GREEN_BORDER = "#BBF7D0"
C_GREEN_INK = "#15803D"

C_AMBER_TINT = "#FFFBEB"
C_AMBER_BORDER = "#FDE68A"
C_AMBER_INK = "#B45309"

C_RED = "#DC2626"
C_RED_TINT = "#FEF2F2"
C_RED_BORDER = "#FECACA"
C_RED_INK = "#B91C1C"

C_VIOLET_TINT = "#F5F3FF"
C_VIOLET_BORDER = "#DDD6FE"
C_VIOLET_INK = "#6D28D9"

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

def _system_english() -> bool:
    try:
        lang = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return (lang & 0x3ff) != 4
    except (AttributeError, OSError):
        return not (locale.getlocale()[0] or "en").lower().startswith(("zh", "chinese"))


ENGLISH = _system_english()
UI_FONT = "Segoe UI" if ENGLISH else "Microsoft YaHei UI"
MONO_FONT = "Consolas"


def _apply_google_light_glass(win: Any, alpha: float = 0.98, no_activate: bool = False) -> int:
    """Apply Win11 light titlebar, native rounded shadow corners, and optional WS_EX_NOACTIVATE."""
    try:
        win.attributes("-alpha", alpha)
    except Exception:
        pass
    hwnd = 0
    try:
        win.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetParent(win.winfo_id()) or win.winfo_id())
        dwmapi = ctypes.windll.dwmapi
        light_mode = ctypes.c_int(0)
        dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(light_mode), ctypes.sizeof(light_mode))
        round_corner = ctypes.c_int(2)  # DWMWCP_ROUND
        dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(round_corner), ctypes.sizeof(round_corner))
        if no_activate:
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
    except Exception:
        pass
    return hwnd


# ============================================================================
# 2x-Supersampled Anti-Aliased Pillow Canvas UI Kit (Zero Retro Win32 Widgets!)
# ============================================================================

def _hex_rgba(hx: str, a: int = 255) -> tuple[int, int, int, int]:
    h = hx.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def _draw_vector_icon(draw: ImageDraw.ImageDraw, kind: str, cx: int, cy: int, sz: int, color: str) -> None:
    """Draw razor-sharp geometric vector icons at 2x resolution."""
    c = _hex_rgba(color)
    r = sz // 2
    sw = max(2, sz // 7)

    if kind == "extract":
        # Viewfinder brackets + downward capture arrow
        b = int(r * 0.48)
        draw.line([(cx - r, cy - r + b), (cx - r, cy - r), (cx - r + b, cy - r)], fill=c, width=sw)
        draw.line([(cx + r - b, cy - r), (cx + r, cy - r), (cx + r, cy - r + b)], fill=c, width=sw)
        draw.line([(cx - r, cy + r - b), (cx - r, cy + r), (cx - r + b, cy + r)], fill=c, width=sw)
        draw.line([(cx + r - b, cy + r), (cx + r, cy + r), (cx + r, cy + r - b)], fill=c, width=sw)
        draw.line([(cx, cy - int(r * 0.45)), (cx, cy + int(r * 0.45))], fill=c, width=sw)
        draw.line([(cx - int(r * 0.35), cy + int(r * 0.12)), (cx, cy + int(r * 0.48)), (cx + int(r * 0.35), cy + int(r * 0.12))], fill=c, width=sw)
    elif kind == "crop":
        # Clean crop frame with crosshair center
        draw.rounded_rectangle([cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2], radius=max(3, r // 3), outline=c, width=sw)
        ir = max(3, int(r * 0.34))
        draw.ellipse([cx - ir, cy - ir, cx + ir, cy + ir], fill=c)
    elif kind == "eye":
        # Minimalist patrol eye
        draw.arc([cx - r, cy - int(r * 0.65), cx + r, cy + int(r * 0.65)], 180, 360, fill=c, width=sw)
        draw.arc([cx - r, cy - int(r * 0.65), cx + r, cy + int(r * 0.65)], 0, 180, fill=c, width=sw)
        ir = max(3, int(r * 0.32))
        draw.ellipse([cx - ir, cy - ir, cx + ir, cy + ir], fill=c)
    elif kind == "pool":
        # Stacked cylinder database
        ry = max(3, int(r * 0.32))
        draw.ellipse([cx - r + 2, cy - r + 1, cx + r - 2, cy - r + 1 + ry * 2], outline=c, width=sw)
        draw.line([(cx - r + 2, cy - r + 1 + ry), (cx - r + 2, cy + r - ry)], fill=c, width=sw)
        draw.line([(cx + r - 2, cy - r + 1 + ry), (cx + r - 2, cy + r - ry)], fill=c, width=sw)
        draw.arc([cx - r + 2, cy - ry, cx + r - 2, cy + ry], 0, 180, fill=c, width=sw)
        draw.arc([cx - r + 2, cy + r - ry * 2, cx + r - 2, cy + r], 0, 180, fill=c, width=sw)
    elif kind == "phone":
        pw = int(r * 0.68)
        draw.rounded_rectangle([cx - pw, cy - r, cx + pw, cy + r], radius=max(4, sw * 2), outline=c, width=sw)
        draw.line([(cx - pw // 3, cy + r - sw * 2), (cx + pw // 3, cy + r - sw * 2)], fill=c, width=sw)
    elif kind == "undo":
        draw.arc([cx - r + 2, cy - int(r * 0.4), cx + r - 2, cy + r], 190, 360, fill=c, width=sw)
        draw.line([(cx - r + 2, cy - int(r * 0.1)), (cx - r + 2, cy - int(r * 0.65))], fill=c, width=sw)
        draw.line([(cx - r + 2, cy - int(r * 0.1)), (cx - r + int(r * 0.65), cy - int(r * 0.1))], fill=c, width=sw)
    elif kind == "pause":
        g = max(3, int(r * 0.34))
        draw.rounded_rectangle([cx - g - sw, cy - r + 2, cx - g + 1, cy + r - 2], radius=2, fill=c)
        draw.rounded_rectangle([cx + g - 1, cy - r + 2, cx + g + sw, cy + r - 2], radius=2, fill=c)
    elif kind == "play":
        pts = [(cx - int(r * 0.45), cy - int(r * 0.72)), (cx + int(r * 0.72), cy), (cx - int(r * 0.45), cy + int(r * 0.72))]
        draw.polygon(pts, fill=c)
    elif kind == "check":
        pts = [(cx - int(r * 0.72), cy + int(r * 0.05)), (cx - int(r * 0.15), cy + int(r * 0.6)), (cx + int(r * 0.78), cy - int(r * 0.52))]
        draw.line(pts, fill=c, width=sw + 1, joint="curve")
    elif kind == "stop":
        sr = int(r * 0.62)
        draw.rounded_rectangle([cx - sr, cy - sr, cx + sr, cy + sr], radius=max(3, sw), fill=c)
    elif kind == "globe":
        draw.ellipse([cx - r + 1, cy - r + 1, cx + r - 1, cy + r - 1], outline=c, width=sw)
        draw.ellipse([cx - int(r * 0.45), cy - r + 1, cx + int(r * 0.45), cy + r - 1], outline=c, width=sw)
        draw.line([(cx - r + 2, cy), (cx + r - 2, cy)], fill=c, width=sw)
    elif kind == "clip":
        pw = int(r * 0.72)
        draw.rounded_rectangle([cx - pw, cy - int(r * 0.72), cx + pw, cy + r], radius=4, outline=c, width=sw)
        draw.rounded_rectangle([cx - int(pw * 0.55), cy - r, cx + int(pw * 0.55), cy - int(r * 0.45)], radius=3, fill=c)
    elif kind == "spark":
        pts = [
            (cx, cy - r), (cx + int(r * 0.28), cy - int(r * 0.28)),
            (cx + r, cy), (cx + int(r * 0.28), cy + int(r * 0.28)),
            (cx, cy + r), (cx - int(r * 0.28), cy + int(r * 0.28)),
            (cx - r, cy), (cx - int(r * 0.28), cy - int(r * 0.28)),
        ]
        draw.polygon(pts, fill=c)
    elif kind == "loop":
        # Crisp rounded-cycle arrows icon
        draw.arc([cx - r, cy - int(r * 0.78), cx + r, cy + int(r * 0.78)], start=200, end=350, fill=c, width=sw)
        draw.arc([cx - r, cy - int(r * 0.78), cx + r, cy + int(r * 0.78)], start=20, end=170, fill=c, width=sw)
        aw = max(2, int(r * 0.34))
        draw.polygon([(cx + r, cy - int(r * 0.15)), (cx + r - aw * 2, cy - int(r * 0.15) - aw), (cx + r - aw, cy - int(r * 0.15) + aw)], fill=c)
        draw.polygon([(cx - r, cy + int(r * 0.15)), (cx - r + aw * 2, cy + int(r * 0.15) + aw), (cx - r + aw, cy + int(r * 0.15) - aw)], fill=c)
    elif kind == "close":
        d = int(r * 0.62)
        draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=c, width=sw)
        draw.line([(cx + d, cy - d), (cx - d, cy + d)], fill=c, width=sw)


def _render_pill_photo(
    w: int,
    h: int,
    radius: int,
    bg: str,
    border: str,
    parent_bg: str,
    icon: str = "",
    icon_color: str = C_INK,
    icon_x: int = 16,
) -> ImageTk.PhotoImage:
    """Create a 2x-supersampled anti-aliased rounded pill background + optional crisp icon."""
    s = 2
    img = Image.new("RGBA", (w * s, h * s), _hex_rgba(parent_bg, 255))
    draw = ImageDraw.Draw(img)
    pad = 1
    outline_col = _hex_rgba(border) if border else None
    draw.rounded_rectangle(
        [pad, pad, w * s - 1 - pad, h * s - 1 - pad],
        radius=radius * s,
        fill=_hex_rgba(bg),
        outline=outline_col,
        width=s if outline_col else 0,
    )
    if icon:
        _draw_vector_icon(draw, icon, icon_x * s, (h * s) // 2, 13 * s, icon_color)
    out = img.resize((w, h), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(out)


class CanvasPillButton:
    """Anti-aliased Pillow Canvas Pill Button — ZERO retro Win32 bevels!"""

    def __init__(
        self,
        parent: Any,
        text: str,
        command: Callable[[], Any],
        icon: str = "",
        bg: str = C_BG,
        hover_bg: str = C_MUTED_BG,
        fg: str = C_INK,
        icon_color: Optional[str] = None,
        border: str = "",
        hover_border: Optional[str] = None,
        parent_bg: str = C_BG,
        height: int = 30,
        radius: int = 15,
        padx: int = 11,
        font_size: int = 8,
        bold: bool = False,
        min_width: int = 0,
    ) -> None:
        import tkinter as tk
        import tkinter.font as tkfont

        self.parent_bg = parent_bg
        self.command = command
        self.height = height
        self.radius = radius
        self.padx = padx
        self.font_size = font_size
        self.bold = bold
        self.min_width = min_width
        self._font = tkfont.Font(family=UI_FONT, size=font_size, weight="bold" if bold else "normal")

        self.canvas = tk.Canvas(
            parent,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._hover = False
        self._state_cfg: dict[str, Any] = {}
        self.configure_style(
            text=text,
            icon=icon,
            bg=bg,
            hover_bg=hover_bg,
            fg=fg,
            icon_color=icon_color or fg,
            border=border,
            hover_border=hover_border if hover_border is not None else border,
        )

        self._last_click_ts = 0.0
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<ButtonPress-1>", self._on_click)

    def _compute_width(self, text: str, icon: str) -> int:
        tw = self._font.measure(text) if text else 0
        icon_part = 18 if icon else 0
        gap = 5 if (icon and text) else 0
        return max(self.min_width, self.padx * 2 + icon_part + gap + tw)

    def configure_style(
        self,
        text: Optional[str] = None,
        icon: Optional[str] = None,
        bg: Optional[str] = None,
        hover_bg: Optional[str] = None,
        fg: Optional[str] = None,
        icon_color: Optional[str] = None,
        border: Optional[str] = None,
        hover_border: Optional[str] = None,
        bold: Optional[bool] = None,
    ) -> None:
        cfg = self._state_cfg
        if text is not None:
            cfg["text"] = text
        if icon is not None:
            cfg["icon"] = icon
        if bg is not None:
            cfg["bg"] = bg
        if hover_bg is not None:
            cfg["hover_bg"] = hover_bg
        if fg is not None:
            cfg["fg"] = fg
        if icon_color is not None:
            cfg["icon_color"] = icon_color
        if border is not None:
            cfg["border"] = border
            if hover_border is None:
                cfg["hover_border"] = border
        if hover_border is not None:
            cfg["hover_border"] = hover_border
        if bold is not None and bool(bold) != self.bold:
            self.bold = bool(bold)
            self._font.configure(weight="bold" if self.bold else "normal")

        txt = cfg.get("text", "")
        ic = cfg.get("icon", "")
        w = self._compute_width(txt, ic)
        icon_x = self.padx + 7 if txt else w // 2
        self._w = w
        self.canvas.config(width=w, height=self.height)
        self._img_normal = _render_pill_photo(
            w, self.height, self.radius, cfg["bg"], cfg["border"], self.parent_bg, ic, cfg["icon_color"], icon_x
        )
        self._img_hover = _render_pill_photo(
            w, self.height, self.radius, cfg["hover_bg"], cfg["hover_border"], self.parent_bg, ic, cfg["icon_color"], icon_x
        )
        self._redraw()

    def _redraw(self) -> None:
        self.canvas.delete("all")
        img = self._img_hover if self._hover else self._img_normal
        self.canvas.create_image(0, 0, anchor="nw", image=img)
        txt = self._state_cfg.get("text", "")
        ic = self._state_cfg.get("icon", "")
        if txt:
            if ic:
                tx = self.padx + 20
                anchor = "w"
            else:
                tx = self._w // 2
                anchor = "center"
            self.canvas.create_text(
                tx,
                self.height // 2,
                text=txt,
                fill=self._state_cfg["fg"],
                font=self._font,
                anchor=anchor,
            )

    def _on_enter(self, _e: Any = None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e: Any = None) -> None:
        self._hover = False
        self._redraw()

    def _on_click(self, _e: Any = None) -> None:
        now = time.monotonic()
        if now - self._last_click_ts < 0.18:
            return
        self._last_click_ts = now
        if self.command:
            self.command()

    def pack(self, **kw: Any) -> "CanvasPillButton":
        self.canvas.pack(**kw)
        return self

    def pack_forget(self) -> None:
        self.canvas.pack_forget()


class CanvasToggleSwitch:
    """Silky 2x anti-aliased shadcn Toggle Switch (replaces 1998 Checkbutton!)."""

    def __init__(
        self,
        parent: Any,
        label: str,
        initial: bool = True,
        on_change: Optional[Callable[[bool], Any]] = None,
        bg: str = C_BG,
        fg: str = C_INK,
        font_size: int = 8,
    ) -> None:
        import tkinter as tk

        self._val = bool(initial)
        self._on_change = on_change
        self._bg = bg
        self.frame = tk.Frame(parent, bg=bg, cursor="hand2")
        self.sw = tk.Canvas(self.frame, width=36, height=20, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.sw.pack(side="left")
        self.lbl = tk.Label(self.frame, text=label, bg=bg, fg=fg, font=(UI_FONT, font_size), cursor="hand2")
        self.lbl.pack(side="left", padx=(8, 0))

        self._img_on = self._build_img(True)
        self._img_off = self._build_img(False)
        self._draw()

        for w in (self.frame, self.sw, self.lbl):
            w.bind("<ButtonRelease-1>", self._toggle)

    def _build_img(self, checked: bool) -> ImageTk.PhotoImage:
        w, h, s = 36, 20, 2
        img = Image.new("RGBA", (w * s, h * s), _hex_rgba(self._bg))
        d = ImageDraw.Draw(img)
        track = _hex_rgba(C_BLUE if checked else C_BORDER_STRONG)
        d.rounded_rectangle([1, 1, w * s - 2, h * s - 2], radius=(h * s) // 2, fill=track)
        knob_r = 14
        kx = (w * s - 4 - knob_r * 2) if checked else 4
        ky = 4
        d.ellipse([kx, ky, kx + knob_r * 2, ky + knob_r * 2], fill=_hex_rgba("#FFFFFF"))
        return ImageTk.PhotoImage(img.resize((w, h), Image.Resampling.LANCZOS))

    def _draw(self) -> None:
        self.sw.delete("all")
        self.sw.create_image(0, 0, anchor="nw", image=self._img_on if self._val else self._img_off)

    def _toggle(self, _e: Any = None) -> None:
        self._val = not self._val
        self._draw()
        if self._on_change:
            self._on_change(self._val)

    def get(self) -> bool:
        return self._val

    def set(self, val: bool) -> None:
        self._val = bool(val)
        self._draw()

    def pack(self, **kw: Any) -> "CanvasToggleSwitch":
        self.frame.pack(**kw)
        return self


class CanvasSegmentControl:
    """Clean shadcn Segmented Pill Control (replaces ugly Radiobutton circles!)."""

    def __init__(
        self,
        parent: Any,
        options: list[tuple[str, str]],
        initial: str,
        on_change: Optional[Callable[[str], Any]] = None,
        parent_bg: str = C_BG,
    ) -> None:
        import tkinter as tk

        self._value = initial
        self._on_change = on_change
        self.frame = tk.Frame(parent, bg=C_MUTED_BG, padx=3, pady=3)
        self._btns: dict[str, CanvasPillButton] = {}
        for key, label in options:
            btn = CanvasPillButton(
                self.frame,
                text=label,
                command=lambda k=key: self.set(k),
                bg=C_BG if key == initial else C_MUTED_BG,
                hover_bg=C_BG if key == initial else "#EBECEF",
                fg=C_INK if key == initial else C_SEC,
                border=C_BORDER if key == initial else "",
                parent_bg=C_MUTED_BG,
                height=26,
                radius=7,
                padx=10,
                bold=(key == initial),
            )
            btn.pack(side="left", padx=1)
            self._btns[key] = btn

    def set(self, key: str) -> None:
        self._value = key
        for k, b in self._btns.items():
            active = k == key
            b.configure_style(
                bg=C_BG if active else C_MUTED_BG,
                hover_bg=C_BG if active else "#EBECEF",
                fg=C_INK if active else C_SEC,
                border=C_BORDER if active else "",
            )
        if self._on_change:
            self._on_change(key)

    def get(self) -> str:
        return self._value

    def pack(self, **kw: Any) -> "CanvasSegmentControl":
        self.frame.pack(**kw)
        return self


class RoundedInput:
    """Clean shadcn-style rounded text input with optional placeholder (no ugly Win32 sunken border!)."""

    def __init__(
        self,
        parent: Any,
        initial: str = "",
        mono: bool = False,
        parent_bg: str = C_BG,
        placeholder: str = "",
    ) -> None:
        import tkinter as tk

        self._placeholder = placeholder
        self._showing_ph = bool(placeholder and not initial)
        self.var = tk.StringVar(value=placeholder if self._showing_ph else initial)
        self.frame = tk.Frame(parent, bg=C_BG, highlightbackground=C_BORDER, highlightcolor=C_BLUE, highlightthickness=1)
        self.entry = tk.Entry(
            self.frame,
            textvariable=self.var,
            bg=C_BG,
            fg=C_MUTED if self._showing_ph else C_INK,
            insertbackground=C_BLUE,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(MONO_FONT if mono else UI_FONT, 9),
        )
        self.entry.pack(fill="x", padx=9, pady=6)

        if placeholder:
            def _on_focus_in(_e: Any = None) -> None:
                if self._showing_ph:
                    self._showing_ph = False
                    self.var.set("")
                    self.entry.config(fg=C_INK)

            def _on_focus_out(_e: Any = None) -> None:
                if not self.var.get():
                    self._showing_ph = True
                    self.var.set(self._placeholder)
                    self.entry.config(fg=C_MUTED)

            self.entry.bind("<FocusIn>", _on_focus_in)
            self.entry.bind("<FocusOut>", _on_focus_out)

    def get(self) -> str:
        if self._showing_ph:
            return ""
        return self.var.get()

    def set(self, val: str) -> None:
        if val:
            self._showing_ph = False
            self.entry.config(fg=C_INK)
            self.var.set(val)
        elif self._placeholder:
            self._showing_ph = True
            self.entry.config(fg=C_MUTED)
            self.var.set(self._placeholder)
        else:
            self._showing_ph = False
            self.var.set("")

    def pack(self, **kw: Any) -> "RoundedInput":
        self.frame.pack(**kw)
        return self


def _clean_text_local(raw: str, mode: str) -> str:
    s = str(raw or "")
    if mode == "raw":
        return s
    if mode == "single_line":
        return " ".join(s.split()).strip()
    if mode == "digits":
        m = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
        return "".join(m) if len(m) == 1 else " ".join(m)
    if mode == "alnum":
        m = re.findall(r"[A-Za-z0-9_-]+", s)
        return " ".join(m).strip()
    return s.strip()


class _LocalHttp:
    """
    Ultra-fast persistent localhost HTTP client with `trust_env=False`!
    Eliminates Windows Clash/V2Ray proxy lookup latency (3,550ms -> 1.0ms = 3,500x speedup!).
    """

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._lock = threading.Lock()
        self._fast: Any = None
        self._long: Any = None

    def _get_client(self, long_timeout: bool = False):
        import httpx
        with self._lock:
            if long_timeout:
                if self._long is None:
                    self._long = httpx.Client(
                        base_url=self.base_url,
                        trust_env=False,
                        timeout=httpx.Timeout(320.0, connect=3.0),
                    )
                return self._long
            if self._fast is None:
                self._fast = httpx.Client(
                    base_url=self.base_url,
                    trust_env=False,
                    timeout=httpx.Timeout(8.0, connect=2.0),
                )
            return self._fast

    def get_json(self, path: str, timeout: float = 4.0) -> Any:
        c = self._get_client(long_timeout=timeout > 10.0)
        r = c.get(path, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def post_json(self, path: str, payload: Optional[dict] = None, timeout: float = 8.0) -> Any:
        c = self._get_client(long_timeout=timeout > 10.0)
        r = c.post(path, json=payload if payload is not None else {}, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def close(self) -> None:
        with self._lock:
            for c in (self._fast, self._long):
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
            self._fast = None
            self._long = None


# ============================================================================
# 0. Ultra-Fast In-Process Fullscreen Region Cropper & Point Picker (<40ms!)
#    - Zero subprocess cold-start lag!
#    - Bulletproof ESC exit via Win32 SetForegroundWindow + grab_set + VK_ESCAPE poll!
# ============================================================================

def _capture_virtual_screen_pil():
    import mss
    with mss.mss() as sct:
        mon = sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return img, int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])


def _open_inline_cropper(root: Any, on_done: Callable[[dict[str, Any]], None], save_name: str = "") -> None:
    """Instant (<40ms) in-process fullscreen region cropper with guaranteed ESC & Right-Click cancel."""
    import tkinter as tk
    from PIL import ImageEnhance
    from app.config import TEMPLATES_DIR

    # Let withdrawn bar disappear completely (1 frame)
    root.update()
    time.sleep(0.03)
    img, vx, vy, vw, vh = _capture_virtual_screen_pil()
    dimmed = ImageEnhance.Brightness(img).enhance(0.45)

    win = tk.Toplevel(root)
    win.title("Runfold 区域框选")
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{vw}x{vh}+{vx}+{vy}")
    win.configure(cursor="crosshair", bg="black")

    tk_dim = ImageTk.PhotoImage(dimmed)
    canvas = tk.Canvas(win, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_dim)

    banner_w = 500
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 18, bx + banner_w, 54, fill="#152144", outline="#3B82F6", width=1)
    canvas.create_text(
        bx + banner_w // 2,
        36,
        text="按住左键拖拽框选目标区域  ·  按 ESC 或右键取消",
        fill="#FFFFFF",
        font=(UI_FONT, 10, "bold"),
    )

    sel_img_id = canvas.create_image(0, 0, anchor="nw")
    sel_rect = canvas.create_rectangle(0, 0, 0, 0, outline="#3B82F6", width=2)
    dim_badge = canvas.create_text(-200, -200, anchor="nw", fill="#FFFFFF", font=(MONO_FONT, 10, "bold"), text="")

    drag: dict[str, Any] = {"active": False, "closed": False, "x0": 0, "y0": 0, "x1": 0, "y1": 0, "crop_ref": None, "dim_ref": tk_dim}

    def _finish(cancelled: bool):
        if drag["closed"]:
            return
        drag["closed"] = True
        try:
            win.grab_release()
        except Exception:
            pass
        try:
            win.destroy()
        except Exception:
            pass

        if cancelled:
            root.after(0, lambda: on_done({"cancelled": True}))
            return

        x0, x1 = sorted((drag["x0"], drag["x1"]))
        y0, y1 = sorted((drag["y0"], drag["y1"]))
        cropped = img.crop((x0, y0, x1, y1))
        w, h = cropped.size
        abs_left, abs_top = vx + x0, vy + y0
        filename = ""
        if save_name:
            safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in save_name).strip("_")
            if not safe:
                safe = f"tpl_{int(time.time())}"
            if not safe.lower().endswith(".png"):
                safe += ".png"
            TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
            cropped.save(str(TEMPLATES_DIR / safe), format="PNG")
            filename = safe

        res = {
            "cancelled": False,
            "region": {"left": abs_left, "top": abs_top, "width": w, "height": h},
            "width": w,
            "height": h,
            "filename": filename,
        }
        root.after(0, lambda: on_done(res))

    def on_down(e):
        drag["active"] = True
        drag["x0"], drag["y0"] = int(e.x), int(e.y)
        drag["x1"], drag["y1"] = int(e.x), int(e.y)

    def on_move(e):
        if not drag["active"]:
            return
        drag["x1"], drag["y1"] = int(e.x), int(e.y)
        x0, x1 = sorted((drag["x0"], drag["x1"]))
        y0, y1 = sorted((drag["y0"], drag["y1"]))
        w, h = x1 - x0, y1 - y0
        if w > 2 and h > 2:
            sub = img.crop((x0, y0, x1, y1))
            tk_sub = ImageTk.PhotoImage(sub)
            drag["crop_ref"] = tk_sub
            canvas.coords(sel_img_id, x0, y0)
            canvas.itemconfig(sel_img_id, image=tk_sub)
            canvas.coords(sel_rect, x0, y0, x1, y1)
            canvas.coords(dim_badge, x0, max(60, y0 - 22))
            canvas.itemconfig(dim_badge, text=f"{w} × {h}  ({vx+x0}, {vy+y0})")

    def on_up(e):
        if not drag["active"]:
            return
        drag["active"] = False
        drag["x1"], drag["y1"] = int(e.x), int(e.y)
        x0, x1 = sorted((drag["x0"], drag["x1"]))
        y0, y1 = sorted((drag["y0"], drag["y1"]))
        if (x1 - x0) >= 6 and (y1 - y0) >= 6:
            _finish(False)

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)
    canvas.bind("<Button-3>", lambda _e: _finish(True))
    win.bind("<Escape>", lambda _e: _finish(True))
    win.bind_all("<Escape>", lambda _e: _finish(True) if not drag["closed"] else None)

    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        win.grab_set()
    except Exception:
        pass
    win.focus_force()

    # Clear stale ESC press state before starting poll
    try:
        ctypes.windll.user32.GetAsyncKeyState(0x1B)
    except Exception:
        pass

    def _poll_esc():
        if drag["closed"]:
            return
        try:
            if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                _finish(True)
                return
        except Exception:
            pass
        win.after(35, _poll_esc)

    win.after(60, _poll_esc)


def _open_inline_point_picker(root: Any, on_done: Callable[[dict[str, Any]], None], hint: str = "左键点击任意网页或软件元素即可拾取  ·  ESC 或右键取消") -> None:
    """Instant (<40ms) in-process crosshair element picker (works on ANY Chrome/Edge/Desktop with ZERO CDP!)."""
    import tkinter as tk
    from PIL import ImageEnhance

    root.update()
    time.sleep(0.03)
    img, vx, vy, vw, vh = _capture_virtual_screen_pil()
    dimmed = ImageEnhance.Brightness(img).enhance(0.82)

    win = tk.Toplevel(root)
    win.title("Runfold 屏幕拾取")
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{vw}x{vh}+{vx}+{vy}")
    win.configure(cursor="crosshair", bg="black")

    tk_dim = ImageTk.PhotoImage(dimmed)
    canvas = tk.Canvas(win, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_dim)

    banner_w = 540
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 18, bx + banner_w, 54, fill="#152144", outline="#10B981", width=1)
    canvas.create_text(bx + banner_w // 2, 36, text=hint, fill="#FFFFFF", font=(UI_FONT, 10, "bold"))

    h_line = canvas.create_line(0, -10, vw, -10, fill="#10B981", width=1, dash=(4, 4))
    v_line = canvas.create_line(-10, 0, -10, vh, fill="#10B981", width=1, dash=(4, 4))
    coord_lbl = canvas.create_text(-200, -200, anchor="nw", fill="#FFFFFF", font=(MONO_FONT, 9, "bold"), text="")

    st: dict[str, Any] = {"closed": False, "dim_ref": tk_dim}

    def _finish(cancelled: bool, x: int = 0, y: int = 0):
        if st["closed"]:
            return
        st["closed"] = True
        try:
            win.grab_release()
        except Exception:
            pass
        try:
            win.destroy()
        except Exception:
            pass
        if cancelled:
            root.after(0, lambda: on_done({"cancelled": True}))
        else:
            # Wait 30ms so our overlay is fully gone before backend UIA inspects the underlying element
            root.after(35, lambda: on_done({"cancelled": False, "x": vx + x, "y": vy + y}))

    def on_move(e):
        canvas.coords(h_line, 0, e.y, vw, e.y)
        canvas.coords(v_line, e.x, 0, e.x, vh)
        canvas.coords(coord_lbl, min(vw - 140, e.x + 14), min(vh - 30, e.y + 14))
        canvas.itemconfig(coord_lbl, text=f"({vx + int(e.x)}, {vy + int(e.y)})")

    canvas.bind("<Motion>", on_move)
    canvas.bind("<ButtonPress-1>", lambda e: _finish(False, int(e.x), int(e.y)))
    canvas.bind("<Button-3>", lambda _e: _finish(True))
    win.bind("<Escape>", lambda _e: _finish(True))
    win.bind_all("<Escape>", lambda _e: _finish(True) if not st["closed"] else None)

    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        win.grab_set()
    except Exception:
        pass
    win.focus_force()

    try:
        ctypes.windll.user32.GetAsyncKeyState(0x1B)
    except Exception:
        pass

    def _poll_esc():
        if st["closed"]:
            return
        try:
            if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                _finish(True)
                return
        except Exception:
            pass
        win.after(35, _poll_esc)

    win.after(60, _poll_esc)


# ============================================================================
# 1. Runtime & Interactive Debug Floating Pill (Top-Center, WS_EX_NOACTIVATE)
# ============================================================================

def _snap_window_coords(
    x: int,
    y: int,
    w: int,
    h: int,
    sw: int,
    sh: int,
    margin: int = 14,
    snap_dist: int = 26,
    taskbar_h: int = 56,
) -> tuple[int, int, bool]:
    """
    Magnetic Edge & Center Snapping for floating bars:
    - Clamps cleanly inside visible screen bounds (never escapes off-screen or behind taskbar)
    - Magnetically snaps to top, bottom, left, right, and horizontal center within `snap_dist` px!
    """
    min_x = margin
    max_x = max(min_x, sw - w - margin)
    min_y = 12
    max_y = max(min_y, sh - h - taskbar_h)

    nx = max(min_x, min(max_x, int(x)))
    ny = max(min_y, min(max_y, int(y)))
    snapped = False

    cx = (sw - w) // 2
    if abs(nx - min_x) <= snap_dist:
        nx = min_x
        snapped = True
    elif abs(nx - max_x) <= snap_dist:
        nx = max_x
        snapped = True
    elif abs(nx - cx) <= snap_dist:
        nx = cx
        snapped = True

    if abs(ny - min_y) <= snap_dist:
        ny = min_y
        snapped = True
    elif abs(ny - max_y) <= snap_dist:
        ny = max_y
        snapped = True

    return nx, ny, snapped


def _hud_stream():
    """Windowed PyInstaller can leave sys.stdin unset even when Windows inherited a pipe."""
    if sys.stdin is not None:
        return getattr(sys.stdin, "buffer", sys.stdin)
    import msvcrt
    import os

    get_handle = ctypes.windll.kernel32.GetStdHandle
    get_handle.restype = ctypes.c_void_p
    handle = get_handle(-10)  # STD_INPUT_HANDLE
    if not handle or handle == ctypes.c_void_p(-1).value:
        return ()
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb")


def _hud_messages(stream):
    for raw in stream:
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    raw = raw.decode("gb18030")
                except UnicodeDecodeError:
                    continue  # Keep the last good status on a broken frame.
        if raw.strip() == "__CLOSE__":
            break
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        if isinstance(msg, dict):
            yield msg


def _fit_hud_text(font: Any, text: str, width: int) -> str:
    if width < font.measure("…"):
        return ""
    if font.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def main_hud_light(workflow_name: str, api_base: str, run_id: str) -> None:
    """Non-activating runtime strip. Tk work stays on the UI thread."""
    from collections import deque
    import tkinter as tk
    import tkinter.font as tkfont

    ensure_dpi_aware()
    root = tk.Tk()
    root.title("Runfold 运行中")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=C_BG)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    scale = min(1.8, max(1, root.winfo_fpixels("1i") / 96))

    def px(size):
        return round(size * scale)

    # The strip uses Chinese captions even on English Windows installations.
    families = set(tkfont.families(root))
    face = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC",
                              "DengXian", "SimSun") if f in families), UI_FONT)
    body_font = tkfont.Font(family=face, size=-px(14), weight="bold")
    small = tkfont.Font(family=face, size=-px(12))
    badge_font = tkfont.Font(family=face, size=-px(12), weight="bold")
    if run_id == "remote-desktop":
        # An independent, always-visible exit even when Studio is minimized.
        root.title("Runfold 远程桌面")
        root.configure(highlightthickness=1, highlightbackground=C_BORDER_STRONG)
        tk.Label(root, text="●  手机正在控制主屏幕", font=badge_font, bg=C_BG,
                 fg=C_BLUE_INK, padx=px(12), pady=px(8)).pack(side="left")
        tk.Button(root, text="断开并撤销", font=badge_font, bg=C_RED_TINT, fg=C_RED_INK,
                  relief="flat", command=root.quit, padx=px(8)).pack(side="left", padx=(0, px(6)))
        root.update_idletasks()
        root.geometry(f"+{max(0, sw-root.winfo_reqwidth()-px(16))}+{px(12)}")
        _apply_google_light_glass(root, no_activate=True)
        ended = threading.Event()

        def listen_for_exit():
            try:
                for _ in _hud_messages(_hud_stream()):
                    pass
            finally:
                ended.set()

        def check_connection():
            if ended.is_set():
                root.quit()
            else:
                root.after(300, check_connection)

        threading.Thread(target=listen_for_exit, daemon=True).start()
        check_connection()
        root.mainloop()
        root.destroy()
        return
    http = _LocalHttp(api_base)
    latest = deque(maxlen=1)
    replies = deque()
    pending = set()
    start = time.monotonic()
    current = {"step": "准备执行", "reason": "running"}
    expanded = False
    compact = False
    notice = ""
    notice_until = 0.0
    last_style = None

    outer = tk.Frame(root, bg=C_BG, highlightbackground=C_BORDER_STRONG, highlightthickness=1)
    outer.pack(fill="both", expand=True)
    rail = tk.Frame(outer, bg=C_BLUE, width=px(4))
    rail.pack(side="left", fill="y")
    bar = tk.Frame(outer, bg=C_BG, padx=px(12), pady=px(9))
    bar.pack(fill="x")
    grip = tk.Canvas(bar, width=px(10), height=px(24), bg=C_BG, highlightthickness=0)
    grip.pack(side="left", padx=(0, px(9)))
    for x in (2, 7):
        for y in (5, 11, 17):
            grip.create_oval(px(x), px(y), px(x+2), px(y+2), fill="#95A5C2", outline="")

    info = tk.Frame(bar, bg=C_BG)
    info.pack(side="left", fill="x", expand=True)
    heading = tk.Frame(info, bg=C_BG)
    heading.pack(anchor="w")
    badge = tk.Label(heading, font=badge_font, padx=px(6), pady=1, bd=0)
    badge.pack(side="left", padx=(0, px(7)))
    title = tk.Label(heading, anchor="w", bg=C_BG, fg=C_INK, font=body_font, padx=0, pady=0)
    title.pack(side="left")
    meta = tk.Label(info, anchor="w", bg=C_BG, fg=C_MUTED, font=small, padx=0, pady=0)
    meta.pack(anchor="w", pady=(px(3), 0))

    actions = tk.Frame(bar, bg=C_BG)
    actions.pack(side="right", before=info)
    timer = tk.Label(actions, bg=C_BG, fg=C_SEC, font=(MONO_FONT, -px(13), "bold"), width=6, padx=0)
    timer.pack(side="left")
    divider = tk.Frame(actions, bg=C_BORDER, width=1, height=px(24))
    divider.pack(side="left", padx=(px(7), px(4)))
    progress = tk.Canvas(outer, height=px(3), bg=C_BORDER, highlightthickness=0)
    progress.pack(side="bottom", fill="x")

    drawer = tk.Frame(outer, bg=C_BG, padx=px(14), pady=px(7))
    tk.Frame(drawer, bg=C_BORDER, height=1).pack(fill="x", pady=(0, px(7)))
    full_name = tk.Label(drawer, anchor="w", justify="left", fg=C_INK, bg=C_BG, font=small, padx=0)
    full_name.pack(fill="x")
    detail = tk.Label(drawer, anchor="w", justify="left", fg=C_SEC, bg=C_BG, font=small, padx=0)
    detail.pack(fill="x", pady=(0, px(7)))
    tools = tk.Frame(drawer, bg=C_BG)
    tools.pack(fill="x")
    drag = {}

    def begin(e):
        drag.update(x=e.x_root - root.winfo_x(), y=e.y_root - root.winfo_y())

    def move(e):
        if drag:
            x, y, _ = _snap_window_coords(e.x_root - drag["x"], e.y_root - drag["y"],
                                          root.winfo_width(), root.winfo_height(), sw, sh)
            root.geometry(f"+{x}+{y}")

    for widget in (bar, info, grip, badge, heading, title, meta, timer, full_name, detail):
        widget.configure(cursor="fleur")
        widget.bind("<Button-1>", begin)
        widget.bind("<B1-Motion>", move)

    def send(action):
        if action in pending or ("stop" in pending and action != "stop"):
            return
        if pending and action != "stop":
            return
        pending.add(action)

        def request():
            try:
                response = http.post_json(f"/api/runs/{run_id}/{action}", timeout=4)
                ok = bool(response.get("ok"))
            except Exception:
                ok = False
            replies.append((action, ok))

        threading.Thread(target=request, daemon=True).start()

    def toggle():
        nonlocal expanded, compact
        if compact:
            compact = False
        else:
            expanded = not expanded
        render()

    def minimize():
        nonlocal expanded, compact
        expanded, compact = False, True
        render()

    grip.bind("<Double-Button-1>", lambda _: toggle() if compact else minimize())

    def primary_action():
        if current.get("reason") == "error":
            send("retry-step")
        elif current.get("reason") in ("approval", "assistance"):
            send("restore-studio")
        else:
            send("resume" if current.get("paused") else "pause")

    def button(parent, text, command, **style):
        return CanvasPillButton(parent, text, command, height=px(31), radius=px(15),
                                padx=px(10), font_size=9, **style)

    more = button(actions, "更多", toggle, fg=C_SEC, border=C_BORDER)
    more.pack(side="left", padx=px(4))
    primary = button(actions, "暂停", primary_action, icon="pause", bg=C_BLUE, fg="#FFFFFF",
                     hover_bg=C_BLUE_HOVER, border=C_BLUE, min_width=px(78), bold=True)
    primary.pack(side="left", padx=px(3))
    button(actions, "停止", lambda: send("stop"), icon="stop", fg=C_RED_INK, border=C_RED_BORDER,
           bg=C_RED_TINT, hover_bg="#FEE2E2", bold=True).pack(side="left", padx=(px(4), 0))

    studio = button(tools, "返回主窗", lambda: send("restore-studio"), fg=C_SEC, border=C_BORDER)
    step = button(tools, "单步", lambda: send("step-over"), fg=C_BLUE_INK, border=C_BLUE_BORDER, bg=C_BLUE_TINT)
    skip = button(tools, "跳过本步", lambda: send("skip-step"), fg=C_AMBER_INK, border=C_AMBER_BORDER, bg=C_AMBER_TINT)
    takeover = button(tools, "接管续录", lambda: send("takeover-record"), fg=C_INK, border=C_BORDER)
    mini = button(tools, "精简", minimize, fg=C_SEC, border=C_BORDER)
    mini.pack(side="right")
    hint = tk.Label(tools, text="F12  紧急停止", font=small, bg=C_BG, fg=C_MUTED, padx=px(9))
    hint.pack(side="right")

    root.update_idletasks()
    width = min(sw - 28, px(716))
    root.geometry(f"{width}x{px(66)}+{(sw - width)//2}+12")
    hwnd = _apply_google_light_glass(root, alpha=0.95, no_activate=True)
    if hwnd:
        try:
            # Native transient backdrop where supported. Retain the tinted overlay on older systems.
            backdrop = ctypes.c_int(3)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 38, ctypes.byref(backdrop), 4)
        except OSError:
            pass

    def render():
        nonlocal last_style, width
        reason = current.get("reason") or ("manual" if current.get("paused") else "running")
        paused = bool(current.get("paused"))
        status = {
            "error": "执行出错", "manual": "已暂停", "human_intervention": "人工介入",
            "breakpoint": "断点暂停", "step_over": "单步暂停", "approval": "等待审批",
            "waiting": "等待就绪", "assistance": "等待协助",
        }.get(reason, "已暂停" if paused else "运行中")
        ink, tint, accent = (C_BLUE_INK, C_SUB, C_BLUE)
        if reason == "error":
            ink, tint, accent = C_RED_INK, C_RED_TINT, C_RED
        elif paused or reason == "approval":
            ink, tint, accent = C_AMBER_INK, C_AMBER_TINT, "#D97706"
        elif reason == "waiting":
            ink, tint, accent = C_VIOLET_INK, C_VIOLET_TINT, "#8B5CF6"

        style = (reason, paused, expanded, compact)
        if style != last_style:
            last_style = style
            badge.configure(text=status, fg=ink, bg=tint)
            rail.configure(bg=accent)
            more.configure_style(text="展开" if compact else "收起" if expanded else "更多")
            if compact:
                meta.pack_forget()
                timer.pack_forget()
            else:
                meta.pack(anchor="w", pady=(px(3), 0))
                timer.pack(side="left", before=divider)
            width = min(sw - 28, px(490 if compact else 716))
            caption, icon = ("继续", "play") if paused else ("暂停", "pause")
            if reason == "error":
                caption, icon = "重试", "undo"
            elif reason in ("approval", "assistance"):
                caption, icon = "主窗", ""
            primary.configure_style(text=caption, icon=icon)
            for control in (studio, step, skip, takeover):
                control.pack_forget()
            if reason in ("error", "breakpoint", "step_over"):
                skip.pack(side="left", padx=(0, px(6)))
            if paused and reason not in ("approval", "error", "assistance"):
                step.pack(side="left", padx=(0, px(6)))
            if paused and reason not in ("approval", "assistance"):
                takeover.pack(side="left", padx=(0, px(6)))
            if reason not in ("approval", "assistance"):
                studio.pack(side="left")
            if expanded:
                drawer.pack(fill="x")
            else:
                drawer.pack_forget()
            root.update_idletasks()

        text = _hud_text(current.get("step") or current.get("text") or workflow_name)
        budget = width - actions.winfo_reqwidth() - grip.winfo_reqwidth() - px(50)
        title.configure(text=_fit_hud_text(body_font, text, budget - badge.winfo_reqwidth() - px(8)))
        prog = _hud_text(current.get("progress"))
        context = _hud_text(current.get("context"))
        note = _hud_text(current.get("detail"))
        parts = [f"步骤 {prog}" if prog else "", note if reason == "waiting" else "", context, _hud_text(workflow_name)]
        subtitle = notice or "   ·   ".join(part for part in parts if part)
        meta.configure(text=_fit_hud_text(small, subtitle, budget), fg=C_RED_INK if notice else C_MUTED)
        fraction = 0
        if re.fullmatch(r"\d+/\d+", prog):
            idx, total = map(int, prog.split("/"))
            fraction = min(1, idx / max(1, total))
        progress.delete("all")
        progress.create_rectangle(0, 0, round(width * fraction), px(3), fill=accent, outline="")
        if expanded:
            wrap = width - px(42)
            full_name.configure(text=_fit_hud_text(small, text, wrap * 2), wraplength=wrap)
            detail.configure(text=_fit_hud_text(small, note or subtitle, wrap * 3), wraplength=wrap,
                             fg=ink if note else C_SEC)
        root.update_idletasks()
        height = outer.winfo_reqheight()
        if height != root.winfo_height() or width != root.winfo_width():
            x = root.winfo_x() + (root.winfo_width() - width) // 2
            x, y, _ = _snap_window_coords(x, root.winfo_y(), width, height, sw, sh)
            root.geometry(f"{width}x{height}+{x}+{y}")

    def receive():
        try:
            for msg in _hud_messages(_hud_stream()):
                latest.append(msg)
        finally:
            latest.append(None)

    def tick():
        nonlocal current, expanded, compact, notice, notice_until
        now = time.monotonic()
        dirty = False
        if latest:
            msg = latest.popleft()
            if msg is None:
                root.quit()
                return
            if msg.get("reason") == "error" and current.get("reason") != "error":
                expanded, compact = True, False
            current = msg
            dirty = True
        while replies:
            action, ok = replies.popleft()
            pending.discard(action)
            if not ok:
                compact = False
                notice, notice_until = "操作未完成，请检查运行状态后重试", now + 3
                dirty = True
        if notice and now >= notice_until:
            notice = ""
            dirty = True
        if dirty:
            render()
        seconds = int(now - start)
        label = f"{seconds // 60:02d}:{seconds % 60:02d}"
        if timer.cget("text") != label:
            timer.configure(text=label)
        root.after(60, tick)

    render()
    threading.Thread(target=receive, daemon=True).start()
    root.after(60, tick)
    try:
        root.mainloop()
    finally:
        http.close()
        root.destroy()


# ============================================================================
# 2. Floating Recording Director Bar (Anti-Aliased Capsule + Extract Result!)
# ============================================================================

def main_recorder_pill_light(api_base: str) -> None:
    """
    Modern Anti-Aliased Capsule Recording Bar:
    - True WS_EX_NOACTIVATE: never steals focus or closes target dropdowns/menus!
    - 100% custom Pillow 2x anti-aliased pill buttons & icons (zero retro Win32 chrome!)
    - First-class `提取结果` tool: OCR region / CDP web element / clipboard with instant
      live preview, cleaning chips, auto Ctrl+V binding & Data Pool push!
    - Branch-aware Vision Patrol & 1-click seamless `找图点`!
    """
    ensure_dpi_aware()
    import tkinter as tk

    def tr(zh, en):
        return en if ENGLISH else zh

    def status_text(paused, count):
        if ENGLISH:
            return f"{'Paused' if paused else 'Recording'} · {count} {'step' if count == 1 else 'steps'}"
        return f"{'已暂停' if paused else '录制中'} · {count} 步"

    root = tk.Tk()
    root.title("Runfold 录制悬浮条")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=C_BG)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    # Width adapts dynamically as pills appear/update
    root.geometry(f"+{max(12, (sw - 860) // 2)}+12")

    outer = tk.Frame(root, bg=C_BG, highlightbackground=C_BORDER, highlightthickness=1)
    outer.pack(fill="both", expand=True)

    bar = tk.Frame(outer, bg=C_BG, padx=13, pady=10)
    bar.pack(fill="x")
    tk.Frame(outer, height=1, bg=C_BORDER).pack(fill="x", padx=10)
    tools = tk.Frame(outer, bg=C_BG, padx=9, pady=7)
    tools.pack(fill="x")

    # Magnetic edge-snapping drag handle (glides attached docked tab drawer smoothly along with toolbar!)
    drag = {"x": 0, "y": 0}
    active_drawer: dict[str, Any] = {"kind": None, "win": None, "close_fn": None, "width": 520, "height": 340}
    tab_buttons: dict[str, tuple[Any, dict[str, Any]]] = {}

    def sync_drawer_pos():
        dw = active_drawer.get("win")
        if not dw:
            return
        try:
            if not dw.winfo_exists():
                return
            root.update_idletasks()
            bx = root.winfo_x()
            by_top = root.winfo_y()
            bw = root.winfo_width()
            bh = root.winfo_height()
            w = int(active_drawer.get("width") or 520)
            dh = int(active_drawer.get("height") or dw.winfo_height() or 320)
            px = max(14, min(sw - w - 14, bx + (bw - w) // 2))
            # Flip flush ABOVE bar if bar is docked near bottom of screen; flush BELOW when at top!
            if by_top + bh + dh > sh - 52 and by_top - dh >= 12:
                py = by_top - dh + 1
            else:
                py = min(sh - dh - 48, by_top + bh - 1)
            dw.geometry(f"+{px}+{max(12, py)}")
        except Exception:
            pass

    def start_drag(e):
        drag["x"], drag["y"] = e.x, e.y

    def do_drag(e):
        nx, ny, snapped = _snap_window_coords(
            root.winfo_x() + e.x - drag["x"],
            root.winfo_y() + e.y - drag["y"],
            root.winfo_width(),
            root.winfo_height(),
            sw,
            sh,
        )
        outer.config(highlightbackground=C_BLUE if snapped else C_BORDER)
        root.geometry(f"+{nx}+{ny}")
        sync_drawer_pos()

    def end_drag(_e):
        outer.config(highlightbackground=C_BORDER)

    brand = tk.Label(bar, text="Runfold", font=(UI_FONT, 11, "bold"), fg=C_BLUE_INK, bg=C_BG, cursor="fleur")
    brand.pack(side="left", padx=(2, 12))
    for event, handler in [("<Button-1>", start_drag), ("<B1-Motion>", do_drag), ("<ButtonRelease-1>", end_drag)]:
        brand.bind(event, handler)
    tk.Frame(bar, bg=C_BORDER, width=1, height=18).pack(side="left", padx=(0, 9))

    # Left status cluster: recording dot + step counter + live step preview
    left_box = tk.Frame(bar, bg=C_BG, cursor="fleur")
    left_box.pack(side="left")
    left_box.bind("<Button-1>", start_drag)
    left_box.bind("<B1-Motion>", do_drag)
    left_box.bind("<ButtonRelease-1>", end_drag)

    # Smooth 2x recording indicator dot
    dot_canvas = tk.Canvas(left_box, width=16, height=16, bg=C_BG, highlightthickness=0, bd=0, cursor="fleur")
    dot_canvas.pack(side="left", padx=(2, 4))
    dot_canvas.bind("<Button-1>", start_drag)
    dot_canvas.bind("<B1-Motion>", do_drag)
    dot_canvas.bind("<ButtonRelease-1>", end_drag)

    def _make_dot_img(inner_hex: str, halo_hex: str) -> ImageTk.PhotoImage:
        img = Image.new("RGBA", (32, 32), _hex_rgba(C_BG))
        d = ImageDraw.Draw(img)
        d.ellipse([2, 2, 30, 30], fill=_hex_rgba(halo_hex))
        d.ellipse([8, 8, 24, 24], fill=_hex_rgba(inner_hex))
        return ImageTk.PhotoImage(img.resize((16, 16), Image.Resampling.LANCZOS))

    dot_imgs = {
        "rec_on": _make_dot_img("#DC2626", "#FEE2E2"),
        "rec_dim": _make_dot_img("#EF4444", "#FEF2F2"),
        "paused": _make_dot_img("#D97706", "#FEF3C7"),
    }
    dot_canvas.create_image(0, 0, anchor="nw", image=dot_imgs["rec_on"])

    count_lbl = tk.Label(left_box, text=status_text(False, 0), fg=C_INK, bg=C_BG, font=(UI_FONT, 9, "bold"), cursor="fleur")
    count_lbl.pack(side="left", padx=(0, 6))
    count_lbl.bind("<Button-1>", start_drag)
    count_lbl.bind("<B1-Motion>", do_drag)
    count_lbl.bind("<ButtonRelease-1>", end_drag)

    step_lbl = tk.Label(left_box, text=tr("请操作目标窗口", "Switch to target app"), fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), width=23, anchor="w", cursor="fleur")
    step_lbl.pack(side="left")
    step_lbl.bind("<Button-1>", start_drag)
    step_lbl.bind("<B1-Motion>", do_drag)
    step_lbl.bind("<ButtonRelease-1>", end_drag)

    http = _LocalHttp(api_base)

    state: dict[str, Any] = {
        "paused": False,
        "modal_open": False,
        "stopping": False,
        "polling": False,
        "blink": True,
        "last_pause_icon": "pause",
        "last_branch_key": "",
        "last_switch_key": "",
        "last_var_cnt": 0,
        "active_scope": None,
        "scope_stack": [],
        "live_vars": {},
        "extract_seq": 0,
    }

    def notice(message):
        state["notice_until"] = time.monotonic() + 4
        step_lbl.config(text=message, fg=C_RED_INK)

    def post_bg(path: str, payload=None, cb=None, timeout=15.0):
        cancel = path.endswith("/cancel-live-approval")
        if not cancel:
            if state.get("busy"):
                return
            state["busy"] = True

        def complete(result):
            if cancel or state["stopping"]:
                return
            state["busy"] = False
            if result is None:
                if not active_drawer["win"]:
                    state["modal_open"] = False
                notice("操作失败，请核对步骤")
            elif cb:
                cb(result)

        def send():
            try:
                result = http.post_json(path, payload or {}, timeout=timeout)
            except Exception:
                result = None
            if not state["stopping"]:
                root.after(0, complete, result)
        threading.Thread(target=send, daemon=True).start()

    def open_tool(command):
        if state.get("busy") or state["stopping"] or state.get("save_failed"):
            return
        if state["modal_open"]:
            if active_drawer["win"]:
                command()
            return

        def ready(status):
            if not status.get("paused"):
                notice("未能暂停录制")
                return
            state.update(modal_open=True, paused=True, branch_count=status.get("branch_count", 0), restore_pause=status.get("was_paused", False),
                         recent_steps=status.get("recent_steps", []), scope_stack=status.get("scope_stack", []),
                         active_scope=status.get("active_scope"), live_vars=status.get("live_vars", {}))
            step_lbl.config(text="正在编辑步骤", fg=C_MUTED)
            command()
        post_bg("/api/tools/recorder/pause", cb=ready)

    def resume_after_modal():
        if not state["modal_open"] or active_drawer.get("win"):
            return
        state["modal_open"] = False
        if not state["stopping"] and not state.get("restore_pause"):
            post_bg("/api/tools/recorder/resume", cb=lambda st: state.update(paused=st["paused"]))

    def finish_recording():
        if state["stopping"] or state.get("busy"):
            return
        if state["modal_open"]:
            notice("请先关闭工具面板")
            return
        state["stopping"] = True
        step_lbl.config(text="正在保存…", fg=C_MUTED)

        def retry():
            state["stopping"] = False
            notice("保存未确认，请重试")
            poll_status()

        def stop():
            try:
                http.post_json("/api/tools/recorder/stop", timeout=20)
            except Exception:
                root.after(0, retry)
                return
            root.after(0, root.quit)

        threading.Thread(target=stop, daemon=True).start()

    def exit_branch():
        if state["modal_open"]:
            notice("请先关闭工具面板")
            return
        def _after_pop(res):
            depth_now = len((res or {}).get("scope_stack") or [])
            msg = f"已返回第 {depth_now} 层" if depth_now > 0 else "已退回主流程"
            step_lbl.config(text=msg, fg=C_GREEN_INK)
        post_bg("/api/tools/recorder/scope", {"action": "pop"}, _after_pop)

    def switch_if_branch():
        if state["modal_open"]:
            notice("请先关闭工具面板")
            return
        def _after_sw(res):
            sc = (res or {}).get("active_scope") or {}
            br = sc.get("branch", "")
            step_lbl.config(text=("已切到「否则」分支" if br == "else" else "已切到「满足」分支"), fg=C_AMBER_INK if br == "else" else C_BLUE_INK)
        post_bg("/api/tools/recorder/scope", {"action": "switch_branch"}, _after_sw)

    # Dynamic nested scope exit pill (pops 1 layer at a time for nested Loop / If!)
    branch_pill = CanvasPillButton(
        bar,
        text="L1·循环 · 退出本层",
        command=exit_branch,
        bg=C_GREEN_TINT,
        hover_bg="#DCFCE7",
        fg=C_GREEN_INK,
        border=C_GREEN_BORDER,
        height=28,
        radius=14,
        padx=10,
        bold=True,
    )

    # Dynamic THEN <-> ELSE toggle pill (appears ONLY when top of scope_stack is condition_if!)
    switch_branch_pill = CanvasPillButton(
        bar,
        text="切否则",
        command=switch_if_branch,
        bg=C_AMBER_TINT,
        hover_bg="#FEF3C7",
        fg=C_AMBER_INK,
        border=C_AMBER_BORDER,
        height=28,
        radius=14,
        padx=9,
        bold=True,
    )

    # ---- Tab-Docked Auto-Switching Topmost Popover Drawer Factory ----
    def _highlight_tab(active_kind: Optional[str]):
        for k, (btn, rest_style) in tab_buttons.items():
            if k == active_kind:
                btn.configure_style(
                    bg=C_BLUE_TINT,
                    hover_bg="#DBEAFE",
                    fg=C_BLUE_INK,
                    border=C_BLUE,
                    bold=True,
                )
            else:
                btn.configure_style(**rest_style)

    def close_active_drawer(resume: bool = True):
        prev_fn = active_drawer.get("close_fn")
        prev_win = active_drawer.get("win")
        active_drawer["kind"] = None
        active_drawer["win"] = None
        active_drawer["close_fn"] = None
        _highlight_tab(None)
        if prev_fn:
            try:
                prev_fn(resume=False)
            except Exception:
                pass
        elif prev_win:
            try:
                if prev_win.winfo_exists():
                    prev_win.destroy()
            except Exception:
                pass
        if resume:
            resume_after_modal()

    def create_popover_sheet(kind: str, title: str, subtitle: str, width: int = 520, accent_color: str = C_BLUE):
        """
        Creates a topmost Tab-Docked Drawer attached FLUSH beneath the floating toolbar:
        - Automatically closes any previously open tool drawer (seamless 1-click switching!)
        - Moves synchronously when dragging the toolbar
        - Highlights its parent toolbar button as an active tab!
        """
        close_active_drawer(resume=False)

        dlg = tk.Toplevel(root)
        dlg.title(f"Runfold 调试面板 · {title}")
        dlg.overrideredirect(True)
        dlg.attributes("-topmost", True)
        dlg.configure(bg=C_BG)

        root.update_idletasks()
        bx = root.winfo_x()
        bw = root.winfo_width()
        by = root.winfo_y() + root.winfo_height() - 1
        px = max(12, min(sw - width - 12, bx + (bw - width) // 2))
        dlg.geometry(f"{width}x420+{px}+{by}")

        card = tk.Frame(dlg, bg=C_BG, highlightbackground=C_BORDER_STRONG, highlightthickness=1)
        card.pack(fill="both", expand=True)

        # Seamless 2px colored top tab connector line flush with toolbar
        tk.Frame(card, bg=accent_color, height=2).pack(fill="x")

        # Clean compact header (dragging moves BOTH bar + docked drawer together!)
        hdr = tk.Frame(card, bg=C_SUB, padx=16, pady=8)
        hdr.pack(fill="x")

        tcol = tk.Frame(hdr, bg=C_SUB)
        tcol.pack(side="left", fill="x", expand=True)
        tk.Label(tcol, text=title, fg=C_INK, bg=C_SUB, font=(UI_FONT, 10, "bold"), anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(tcol, text=subtitle, fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8), anchor="w").pack(fill="x", pady=(1, 0))

        close_holder = {"fn": None}
        CanvasPillButton(
            hdr,
            text="",
            icon="close",
            command=lambda: close_holder["fn"]() if close_holder["fn"] else close_active_drawer(resume=True),
            bg=C_SUB,
            hover_bg=C_HOVER,
            fg=C_SEC,
            parent_bg=C_SUB,
            height=24,
            radius=12,
            padx=4,
            min_width=24,
        ).pack(side="right")

        tk.Frame(card, bg=C_BORDER, height=1).pack(fill="x")
        body = tk.Frame(card, bg=C_BG, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        tk.Frame(card, bg=C_BORDER, height=1).pack(fill="x")
        footer = tk.Frame(card, bg=C_SUB, padx=16, pady=9)
        footer.pack(fill="x")

        active_drawer["kind"] = kind
        active_drawer["win"] = dlg
        active_drawer["width"] = width
        _highlight_tab(kind)

        def finalize_size():
            if not dlg.winfo_exists():
                return
            dlg.update_idletasks()
            req_h = min(640, max(210, card.winfo_reqheight() + 4))
            active_drawer["height"] = req_h
            root.update_idletasks()
            bx_now = root.winfo_x()
            by_top = root.winfo_y()
            bw_now = root.winfo_width()
            bh_now = root.winfo_height()
            px_now = max(14, min(sw - width - 14, bx_now + (bw_now - width) // 2))
            if by_top + bh_now + req_h > sh - 52 and by_top - req_h >= 12:
                fy = by_top - req_h + 1
            else:
                fy = min(sh - req_h - 48, by_top + bh_now - 1)
            dlg.geometry(f"{width}x{req_h}+{px_now}+{max(12, fy)}")
            _apply_google_light_glass(dlg, alpha=0.99, no_activate=False)
            dlg.lift()
            dlg.focus_force()

        return dlg, body, footer, close_holder, finalize_size

    # ========================================================================
    # TOOL 1 (HERO): 提取结果并复用 (In-Process Fast OCR / Zero-CDP UIA Web / Clipboard)
    # ========================================================================
    def open_extract_popover():
        if active_drawer["kind"] == "extract":
            close_active_drawer(resume=True)
            return
        state["extract_seq"] += 1
        default_var = f"result_{state['extract_seq']}"

        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "extract",
            "提取结果",
            "选择来源，预览后保存为变量",
            width=530,
            accent_color=C_CYAN_INK,
        )

        ext: dict[str, Any] = {
            "mode": "ocr_region",
            "raw_text": "",
            "clean_mode": "trim",
            "region": None,
            "window_title": "",
            "process_name": "",
            "control_name": "",
            "automation_id": "",
            "control_type": "",
            "selector": "",
            "extract_type": "inner_text",
            "send_copy": False,
            "pools": [],
            "extracted": False,
        }

        def close_me(resume: bool = True):
            if dlg.winfo_exists():
                dlg.destroy()
            if active_drawer.get("win") is dlg:
                active_drawer["kind"] = None
                active_drawer["win"] = None
                active_drawer["close_fn"] = None
                _highlight_tab(None)
            if resume:
                resume_after_modal()

        active_drawer["close_fn"] = close_me
        close_holder["fn"] = lambda: close_me(resume=True)
        dlg.bind("<Escape>", lambda _e: close_me(resume=True))

        # Step A: 3 Clean Clickable Source Cards
        tk.Label(body, text="1. 选择来源", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 6))
        cards_row = tk.Frame(body, bg=C_BG)
        cards_row.pack(fill="x", pady=(0, 10))

        preview_status = tk.Label(body, text="选择来源后可预览", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w")

        # Live preview panel
        preview_box = tk.Frame(body, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        preview_val_lbl = tk.Label(preview_box, text="（尚未抓取）", fg=C_MUTED, bg=C_SUB, font=(MONO_FONT, 10, "bold"), anchor="w", justify="left", wraplength=470)
        preview_val_lbl.pack(fill="x")

        def refresh_preview():
            cleaned = _clean_text_local(ext["raw_text"], ext["clean_mode"])
            if ext["extracted"]:
                if cleaned:
                    preview_val_lbl.config(text=cleaned[:260], fg=C_INK, bg=C_BLUE_TINT)
                    preview_box.config(highlightbackground=C_BLUE_BORDER, bg=C_BLUE_TINT)
                else:
                    preview_val_lbl.config(text="内容为空，请重选范围或更换规则", fg=C_AMBER_INK, bg=C_AMBER_TINT)
                    preview_box.config(highlightbackground=C_AMBER_BORDER, bg=C_AMBER_TINT)

        def run_ocr_crop():
            ext["mode"] = "ocr_region"
            dlg.withdraw()
            root.withdraw()

            def _on_cropped(c_res: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if c_res.get("cancelled") or not c_res.get("region"):
                    return
                rg = c_res["region"]
                ext["region"] = rg
                if dlg.winfo_exists():
                    preview_status.config(text=f"正在识别框选区域 ({rg['width']}×{rg['height']})...", fg=C_BLUE_INK)

                def _ocr():
                    try:
                        ex_res = http.post_json(
                            "/api/tools/recorder/live-extract",
                            {"mode": "ocr_region", "region": rg, "clean_mode": "raw"},
                            timeout=30.0,
                        )
                        ext["raw_text"] = ex_res.get("text", "")
                        ext["extracted"] = True
                        root.after(0, lambda: dlg.winfo_exists() and (
                            preview_status.config(text=f"✓ 框选识字成功 ({rg['width']}×{rg['height']}) · 可按需切换下方清洗规则", fg=C_GREEN_INK),
                            refresh_preview(),
                            finalize_size(),
                        ))
                    except Exception as err:
                        root.after(0, lambda e=str(err): dlg.winfo_exists() and preview_status.config(text=f"识字失败: {e[:60]}", fg=C_RED_INK))

                threading.Thread(target=_ocr, daemon=True).start()

            _open_inline_cropper(root, _on_cropped)

        def run_web_pick():
            dlg.withdraw()
            root.withdraw()

            def _check_and_pick():
                # 1ms check if CDP is already active; if not, seamlessly use instant Zero-CDP UIA Element Picker!
                cdp_live = False
                try:
                    st = http.get_json("/api/tools/browser/cdp-status?cdp_url=http://127.0.0.1:9222", timeout=1.5)
                    cdp_live = bool(st.get("connected"))
                except Exception:
                    cdp_live = False

                if cdp_live:
                    try:
                        ex_res = http.post_json(
                            "/api/tools/recorder/live-extract",
                            {"mode": "web_element", "cdp_url": "http://127.0.0.1:9222", "clean_mode": "raw"},
                            timeout=90.0,
                        )
                        def _done_cdp():
                            root.deiconify()
                            if dlg.winfo_exists():
                                dlg.deiconify()
                                dlg.lift()
                            if ex_res.get("cancelled") or not ex_res.get("ok"):
                                return
                            ext["mode"] = "web_element"
                            ext["selector"] = ex_res.get("selector", "")
                            ext["extract_type"] = ex_res.get("extract_type", "inner_text")
                            ext["raw_text"] = ex_res.get("text", "")
                            ext["extracted"] = True
                            if dlg.winfo_exists():
                                preview_status.config(text=f"✓ 已通过 CDP 拾取网页元素 {ext['selector'][:36]}", fg=C_GREEN_INK)
                                refresh_preview()
                                finalize_size()
                        root.after(0, _done_cdp)
                        return
                    except Exception:
                        pass

                # Zero-CDP instant in-process point picker (works on ANY regular Chrome/Edge/Desktop!)
                def _launch_picker():
                    def _on_picked(pt_res: dict[str, Any]):
                        root.deiconify()
                        if dlg.winfo_exists():
                            dlg.deiconify()
                            dlg.lift()
                        if pt_res.get("cancelled"):
                            return
                        if dlg.winfo_exists():
                            preview_status.config(text="正在免 CDP 智能解析网页元素...", fg=C_BLUE_INK)

                        def _resolve():
                            try:
                                ex_res = http.post_json(
                                    "/api/tools/recorder/live-extract",
                                    {"mode": "uia_element", "point": {"x": pt_res["x"], "y": pt_res["y"]}, "clean_mode": "raw"},
                                    timeout=20.0,
                                )
                                ext["mode"] = ex_res.get("mode", "ocr_region")
                                ext["region"] = ex_res.get("region")
                                ext["window_title"] = ex_res.get("window_title", "")
                                ext["process_name"] = ex_res.get("process_name", "")
                                ext["control_name"] = ex_res.get("control_name", "")
                                ext["automation_id"] = ex_res.get("automation_id", "")
                                ext["control_type"] = ex_res.get("control_type", "")
                                ext["raw_text"] = ex_res.get("text", "")
                                ext["extracted"] = True
                                via_lbl = "原生元素直取" if ext["mode"] == "uia_element" else "元素定位+识字"
                                lbl = str(ex_res.get("label") or "网页元素")[:22]
                                root.after(0, lambda: dlg.winfo_exists() and (
                                    preview_status.config(text=f"✓ 免 CDP 拾取成功（{via_lbl}：{lbl}）", fg=C_GREEN_INK),
                                    refresh_preview(),
                                    finalize_size(),
                                ))
                            except Exception as err:
                                root.after(0, lambda e=str(err): dlg.winfo_exists() and preview_status.config(text=f"元素解析失败: {e[:50]}", fg=C_RED_INK))

                        threading.Thread(target=_resolve, daemon=True).start()

                    _open_inline_point_picker(root, _on_picked, "免 CDP 通用拾取：点击任意浏览器/软件元素提取文本 · ESC 取消")

                root.after(0, _launch_picker)

            threading.Thread(target=_check_and_pick, daemon=True).start()

        def run_clipboard_read(send_copy: bool):
            ext["mode"] = "clipboard"
            ext["send_copy"] = send_copy
            if send_copy:
                dlg.withdraw()

            def _work():
                try:
                    ex_res = http.post_json(
                        "/api/tools/recorder/live-extract",
                        {"mode": "clipboard", "send_copy": send_copy, "clean_mode": "raw"},
                        timeout=10.0,
                    )
                    ext["raw_text"] = ex_res.get("text", "")
                    ext["extracted"] = True
                    root.after(0, lambda: (
                        dlg.deiconify() if send_copy else None,
                        dlg.lift(),
                        preview_status.config(text="✓ 已读取剪贴板", fg=C_GREEN_INK),
                        refresh_preview(),
                        finalize_size(),
                    ))
                except Exception as err:
                    root.after(0, lambda e=str(err): (
                        dlg.deiconify() if send_copy else None,
                        preview_status.config(text=f"读取失败: {e[:50]}", fg=C_RED_INK),
                    ))

            threading.Thread(target=_work, daemon=True).start()

        CanvasPillButton(
            cards_row,
            text="框选识字",
            icon="extract",
            command=run_ocr_crop,
            bg=C_BLUE_TINT,
            hover_bg="#DBEAFE",
            fg=C_BLUE_INK,
            border=C_BLUE_BORDER,
            height=34,
            radius=10,
            padx=11,
            bold=True,
        ).pack(side="left", padx=(0, 6))

        CanvasPillButton(
            cards_row,
            text="点选网页元素",
            icon="globe",
            command=run_web_pick,
            bg=C_BG,
            hover_bg=C_MUTED_BG,
            fg=C_INK,
            border=C_BORDER,
            height=34,
            radius=10,
            padx=10,
        ).pack(side="left", padx=(0, 6))

        CanvasPillButton(
            cards_row,
            text="读取剪贴板",
            icon="clip",
            command=lambda: run_clipboard_read(False),
            bg=C_BG,
            hover_bg=C_MUTED_BG,
            fg=C_INK,
            border=C_BORDER,
            height=34,
            radius=10,
            padx=10,
        ).pack(side="left")

        preview_status.pack(fill="x", pady=(0, 4))
        preview_box.pack(fill="x", pady=(0, 10))

        # Step B: Live Clean-Mode Segmented Pill
        tk.Label(body, text="2. 保留内容", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 5))
        clean_seg = CanvasSegmentControl(
            body,
            options=[
                ("trim", "去空格"),
                ("single_line", "单行"),
                ("digits", "仅数字"),
                ("alnum", "仅编号"),
                ("raw", "原文"),
            ],
            initial="trim",
            on_change=lambda m: (ext.update(clean_mode=m), refresh_preview()),
        )
        clean_seg.pack(anchor="w", pady=(0, 10))

        # Step C: Variable name + Copy to Clipboard Toggle + Optional Pool Push
        row_var = tk.Frame(body, bg=C_BG)
        row_var.pack(fill="x", pady=(0, 8))
        tk.Label(row_var, text="存入变量名：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        var_input = RoundedInput(row_var, initial=default_var, mono=True)
        var_input.pack(side="left", fill="x", expand=True, padx=(4, 12))

        tk.Label(row_var, text="同时存池：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8)).pack(side="left")
        pool_var = tk.StringVar(value="")
        pool_menu_btn = tk.Menubutton(
            row_var,
            text="不存数据池 ▾",
            bg=C_SUB,
            fg=C_SEC,
            activebackground=C_MUTED_BG,
            relief="flat",
            highlightbackground=C_BORDER,
            highlightthickness=1,
            font=(UI_FONT, 8),
            padx=8,
            pady=4,
            cursor="hand2",
        )
        pool_menu = tk.Menu(pool_menu_btn, tearoff=0, bg=C_BG, fg=C_INK, font=(UI_FONT, 8))
        pool_menu.add_command(label="不存入数据池", command=lambda: (pool_var.set(""), pool_menu_btn.config(text="不存数据池 ▾")))
        pool_menu_btn.config(menu=pool_menu)
        pool_menu_btn.pack(side="left")

        def _load_pools():
            try:
                cd = http.get_json("/api/tools/recorder/context-data", timeout=4.0)
                pls = cd.get("pools") or []
                def _fill():
                    if not dlg.winfo_exists():
                        return
                    for pl in pls:
                        pname = pl["name"]
                        pool_menu.add_command(
                            label=f"写入「{pname}」",
                            command=lambda n=pname: (pool_var.set(n), pool_menu_btn.config(text=f"{n[:10]} ▾")),
                        )
                root.after(0, _fill)
            except Exception:
                pass

        threading.Thread(target=_load_pools, daemon=True).start()

        copy_toggle = CanvasToggleSwitch(
            body,
            label="同步复制到剪贴板（接下来在任意输入框直接按 Ctrl+V，自动生成动态变量！）",
            initial=True,
        )
        copy_toggle.pack(fill="x", pady=(2, 2))

        def commit_extract():
            if not ext["extracted"]:
                preview_status.config(text="请先点击上方「框选屏幕识字 / 网页元素 / 剪贴板」完成抓取", fg=C_AMBER_INK)
                return
            vname = var_input.get().strip() or default_var
            cleaned = _clean_text_local(ext["raw_text"], ext["clean_mode"])
            payload = {
                "mode": ext["mode"],
                "var_name": vname,
                "live_text": cleaned,
                "clean_mode": ext["clean_mode"],
                "region": ext["region"],
                "window_title": ext["window_title"],
                "process_name": ext["process_name"],
                "control_name": ext["control_name"],
                "automation_id": ext["automation_id"],
                "control_type": ext["control_type"],
                "selector": ext["selector"],
                "extract_type": ext["extract_type"],
                "send_copy": ext["send_copy"],
                "copy_to_clipboard": copy_toggle.get(),
                "push_pool_name": pool_var.get(),
                "live_push_to_pool": bool(pool_var.get()),
            }
            close_me(resume=False)

            def _done(_r):
                step_lbl.config(text=f"已存 {{{{{vname}}}}} · 可 Ctrl+V", fg=C_BLUE_INK)
                resume_after_modal()

            post_bg("/api/tools/recorder/commit-extract", payload, _done)

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        CanvasPillButton(
            footer,
            "保存变量并继续录",
            commit_extract,
            icon="check",
            bg=C_BLUE,
            hover_bg=C_BLUE_HOVER,
            fg="#FFFFFF",
            parent_bg=C_SUB,
            height=30,
            radius=15,
            padx=16,
            bold=True,
        ).pack(side="right")

        finalize_size()

    # ========================================================================
    # TOOL 1.5: 万能循环设计器（数据池遍历 / 页面卡片遍历 / 文本清单 / 次数条件 · 支持任意多层嵌套！）
    # ========================================================================
    def open_loop_list_popover():
        if active_drawer["kind"] == "loop_list":
            close_active_drawer(resume=True)
            return
        cur_depth = len(state.get("scope_stack") or [])
        subtitle = (
            f"嵌套在第 {cur_depth} 层中"
            if cur_depth > 0
            else "选择要重复处理的数据或页面元素"
        )
        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "loop_list",
            f"新建循环（第 {cur_depth + 1} 层）" if cur_depth > 0 else "添加循环",
            subtitle,
            width=556,
            accent_color=C_GREEN_INK,
        )

        def close_me(resume: bool = True):
            if dlg.winfo_exists():
                dlg.destroy()
            if active_drawer.get("win") is dlg:
                active_drawer["kind"] = None
                active_drawer["win"] = None
                active_drawer["close_fn"] = None
                _highlight_tab(None)
            if resume:
                resume_after_modal()

        active_drawer["close_fn"] = close_me
        close_holder["fn"] = lambda: close_me(resume=True)
        dlg.bind("<Escape>", lambda _e: close_me(resume=True))

        # Smart default tab: if already inside a data_pool/outer loop, default to `cards` (inner card loop); else `cards` or `data_pool`
        has_outer_pool_loop = any(f.get("step_type") == "loop" for f in (state.get("scope_stack") or []))
        initial_top = "cards" if has_outer_pool_loop else "data_pool"

        ls: dict[str, Any] = {
            "top_tab": initial_top,  # data_pool | cards | text_lines | times_while
            "card_mode": "web_cards",  # web_cards | ocr_items | image_items | grid_step
            "card_action": "open_card",  # open_card (click_before=True) | in_card (click_before=False, card_relative=True)
            "selector": "",
            "template": "",
            "region": None,
            "pt1": None,
            "pt2": None,
            "first_xy": None,
            "count": 0,
            "return_mode": "none",
            "selected_pool": None,  # dict from /context-data
            "pools": [],
            "tw_sub": "times",  # times | while_text
        }

        tab_pool = tk.Frame(body, bg=C_BG)
        tab_cards = tk.Frame(body, bg=C_BG)
        tab_lines = tk.Frame(body, bg=C_BG)
        tab_tw = tk.Frame(body, bg=C_BG)
        top_map = {"data_pool": tab_pool, "cards": tab_cards, "text_lines": tab_lines, "times_while": tab_tw}

        status_lbl = tk.Label(body, text="", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8), anchor="w", justify="left", wraplength=510)

        def switch_top(t: str):
            ls["top_tab"] = t
            for f in top_map.values():
                f.pack_forget()
            top_map[t].pack(fill="x", pady=(8, 4), before=status_lbl)
            finalize_size()

        CanvasSegmentControl(
            body,
            options=[
                ("data_pool", "遍历数据池"),
                ("cards", "遍历页面卡片"),
                ("text_lines", "文本清单"),
                ("times_while", "次数 / 条件"),
            ],
            initial=initial_top,
            on_change=switch_top,
        ).pack(anchor="w")

        # ==================== TOP TAB 1: DATA POOL LOOP (Batch Search / Multi-Field Form!) ====================
        pool_list_box = tk.Frame(tab_pool, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=8, pady=6)
        pool_list_box.pack(fill="x", pady=(0, 8))
        pool_loading_lbl = tk.Label(pool_list_box, text="正在读取已配置的动态数据池...", fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        pool_loading_lbl.pack(fill="x")

        pool_cfg_row = tk.Frame(tab_pool, bg=C_BG)
        pool_cfg_row.pack(fill="x", pady=(0, 6))
        tk.Label(pool_cfg_row, text="当前行变量：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        pool_var_in = RoundedInput(pool_cfg_row, initial="row", mono=True)
        pool_var_in.pack(side="left", fill="x", expand=True, padx=(4, 12))
        tk.Label(pool_cfg_row, text="最大循环次数：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        pool_max_in = RoundedInput(pool_cfg_row, initial="50", mono=True)
        pool_max_in.frame.config(width=76)
        pool_max_in.pack(side="left")

        pool_preview_lbl = tk.Label(
            tab_pool,
            text="点击输入框，从「变量」填入 {{row.字段}}",
            fg=C_BLUE_INK,
            bg=C_BLUE_TINT,
            font=(UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=500,
            padx=10,
            pady=6,
        )
        pool_preview_lbl.pack(fill="x")

        def _render_pool_choices():
            if not dlg.winfo_exists():
                return
            for w in pool_list_box.winfo_children():
                w.destroy()
            pls = ls["pools"]
            if not pls:
                tk.Label(
                    pool_list_box,
                    text="暂无数据池，可切到「文本清单」粘贴内容",
                    fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8), anchor="w", wraplength=490, justify="left",
                ).pack(fill="x", pady=4)
                finalize_size()
                return
            if ls["selected_pool"] is None:
                ls["selected_pool"] = pls[0]
            for pl in pls[:6]:
                is_sel = ls["selected_pool"] and ls["selected_pool"]["name"] == pl["name"]
                row_f = tk.Frame(
                    pool_list_box,
                    bg=C_BLUE_TINT if is_sel else C_BG,
                    highlightbackground=C_BLUE_BORDER if is_sel else C_BORDER,
                    highlightthickness=1,
                    padx=9,
                    pady=5,
                    cursor="hand2",
                )
                row_f.pack(fill="x", pady=2)
                flds = pl.get("fields") or []
                f_hint = f" · 字段: {', '.join(flds[:4])}" if flds else ""
                l1 = tk.Label(
                    row_f,
                    text=f"{'● ' if is_sel else '○ '}{pl['name']}（余 {pl.get('available_count', 0)} 条{f_hint}）",
                    fg=C_BLUE_INK if is_sel else C_INK,
                    bg=C_BLUE_TINT if is_sel else C_BG,
                    font=(UI_FONT, 8, "bold" if is_sel else "normal"),
                    anchor="w",
                    cursor="hand2",
                )
                l1.pack(fill="x")

                def _pick_pl(_e: Any = None, p_obj=pl):
                    ls["selected_pool"] = p_obj
                    _render_pool_choices()

                row_f.bind("<Button-1>", _pick_pl)
                l1.bind("<Button-1>", _pick_pl)

            sel_p = ls["selected_pool"]
            if sel_p:
                vname = pool_var_in.get().strip() or "row"
                flds = sel_p.get("fields") or []
                if flds:
                    ex = "  ".join(f"{{{{{vname}.{f}}}}}" for f in flds[:3])
                    pool_preview_lbl.config(text=f"✓ 已选「{sel_p['name']}」· 循环内点「用变量」可直接填入：{ex}")
                else:
                    s_txt = str(sel_p.get("sample_value") or "")[:24]
                    pool_preview_lbl.config(text=f"✓ 已选「{sel_p['name']}」· 首条样本「{s_txt}」将自动载入 {{{{{vname}}}}}")
            finalize_size()

        def _load_pools_bg():
            try:
                cd = http.get_json("/api/tools/recorder/context-data", timeout=4.0)
                ls["pools"] = cd.get("pools") or []
            except Exception:
                ls["pools"] = []
            root.after(0, _render_pool_choices)

        threading.Thread(target=_load_pools_bg, daemon=True).start()

        # ==================== TOP TAB 2: PAGE DYNAMIC CARDS / ELEMENTS LOOP ====================
        sub_web = tk.Frame(tab_cards, bg=C_BG)
        sub_ocr = tk.Frame(tab_cards, bg=C_BG)
        sub_img = tk.Frame(tab_cards, bg=C_BG)
        sub_grid = tk.Frame(tab_cards, bg=C_BG)
        card_subs = {"web_cards": sub_web, "ocr_items": sub_ocr, "image_items": sub_img, "grid_step": sub_grid}

        def switch_card_sub(m: str):
            ls["card_mode"] = m
            for f in card_subs.values():
                f.pack_forget()
            card_subs[m].pack(fill="x", pady=(6, 4), before=card_behavior_box)
            finalize_size()

        card_mode_seg = CanvasSegmentControl(
            tab_cards,
            options=[
                ("web_cards", "智能点2张识别"),
                ("ocr_items", "找字遍历"),
                ("image_items", "找图遍历"),
                ("grid_step", "步进/不等高"),
            ],
            initial="web_cards",
            on_change=switch_card_sub,
        )
        card_mode_seg.pack(anchor="w")

        # Sub-tab 2.1: Smart 2-Click Card Picker (Auto CDP / Zero-CDP!)
        web_card = tk.Frame(sub_web, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        web_card.pack(fill="x", pady=(0, 5))
        web_info = tk.Label(
            web_card,
            text="依次点击前两张卡片",
            fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w", wraplength=355, justify="left",
        )
        web_info.pack(side="left", fill="x", expand=True)

        def do_pick_web_similar():
            dlg.withdraw()
            root.withdraw()

            def _check_and_pick():
                cdp_live = False
                try:
                    st = http.get_json("/api/tools/browser/cdp-status?cdp_url=http://127.0.0.1:9222", timeout=1.2)
                    cdp_live = bool(st.get("connected"))
                except Exception:
                    cdp_live = False

                if cdp_live:
                    res = {}
                    err = ""
                    try:
                        res = http.post_json("/api/tools/browser/pick-similar", {"cdp_url": "http://127.0.0.1:9222"}, timeout=120.0)
                    except Exception as exc:
                        err = str(exc)

                    def _done_cdp():
                        root.deiconify()
                        if dlg.winfo_exists():
                            dlg.deiconify()
                            dlg.lift()
                        if not err and not res.get("cancelled") and res.get("selector"):
                            ls["card_mode"] = "web_cards"
                            ls["selector"] = res["selector"]
                            ls["count"] = int(res.get("count", 0))
                            fr = res.get("first_rect") or {}
                            if fr.get("width"):
                                ls["first_xy"] = [int(fr["left"]) + int(fr["width"]) // 2, int(fr["top"]) + int(fr["height"]) // 2]
                            samples = " / ".join(s[:12] for s in (res.get("sample_texts") or [])[:3] if s)
                            if dlg.winfo_exists():
                                web_sel_in.set(res["selector"])
                                web_info.config(text=f"✓ CDP 识别 {ls['count']} 张同类卡片" + (f"：{samples}" if samples else ""), fg=C_GREEN_INK)
                                finalize_size()
                        elif err and dlg.winfo_exists():
                            web_info.config(text="CDP 未响应，请重按按钮走免 CDP 识别", fg=C_AMBER_INK)

                    root.after(0, _done_cdp)
                    return

                def _launch_zero_cdp():
                    def _on_p1(r1: dict[str, Any]):
                        if r1.get("cancelled"):
                            root.deiconify()
                            if dlg.winfo_exists():
                                dlg.deiconify()
                                dlg.lift()
                            return
                        p1 = (int(r1["x"]), int(r1["y"]))

                        def _on_p2(r2: dict[str, Any]):
                            root.deiconify()
                            if dlg.winfo_exists():
                                dlg.deiconify()
                                dlg.lift()
                            if r2.get("cancelled"):
                                return
                            p2 = (int(r2["x"]), int(r2["y"]))
                            if dlg.winfo_exists():
                                web_info.config(text="正在免 CDP 智能分析两张卡片结构...", fg=C_BLUE_INK)

                            def _resolve_two():
                                try:
                                    res2 = http.post_json(
                                        "/api/tools/list/resolve-two-points",
                                        {"p1": [p1[0], p1[1]], "p2": [p2[0], p2[1]], "region": ls["region"]},
                                        timeout=20.0,
                                    )
                                except Exception as exc:
                                    res2 = {"ok": False, "detail": str(exc)}

                                def _apply():
                                    if not dlg.winfo_exists():
                                        return
                                    if not res2.get("ok"):
                                        web_info.config(text=f"识别失败：{res2.get('detail', '')[:50]}", fg=C_RED_INK)
                                        return
                                    rmode = res2.get("resolved_mode", "grid_step")
                                    ls["count"] = int(res2.get("count", 0))
                                    ls["first_xy"] = res2.get("first_xy") or [p1[0], p1[1]]
                                    if rmode == "ocr_items":
                                        ocr_q_in.set(res2.get("query", ""))
                                        card_mode_seg.set("ocr_items")
                                        status_lbl.config(text=f"✓ {res2.get('summary', '')}", fg=C_GREEN_INK)
                                    else:
                                        ls["pt1"] = p1
                                        ls["pt2"] = p2
                                        grid_info.config(text=f"✓ {res2.get('summary', '')}", fg=C_GREEN_INK)
                                        card_mode_seg.set("grid_step")
                                        status_lbl.config(text="✓ 已启用不等高卡片自适应聚类 + 对齐滚屏", fg=C_GREEN_INK)
                                    finalize_size()

                                root.after(0, _apply)

                            threading.Thread(target=_resolve_two, daemon=True).start()

                        _open_inline_point_picker(root, _on_p2, hint="免 CDP 识别 (2/2)：点击【第 2 张同类卡片】位置  ·  ESC 取消")

                    _open_inline_point_picker(root, _on_p1, hint="免 CDP 识别 (1/2)：点击【第 1 张卡片】位置  ·  ESC 取消")

                root.after(0, _launch_zero_cdp)

            threading.Thread(target=_check_and_pick, daemon=True).start()

        CanvasPillButton(
            web_card, "点2张识别", do_pick_web_similar, icon="spark",
            bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=28, radius=9, padx=11, bold=True,
        ).pack(side="right", padx=(8, 0))
        web_sel_in = RoundedInput(sub_web, initial="", mono=True, placeholder="CSS 选择器（免 CDP 时点上方「点2张识别」自动适配）")
        web_sel_in.pack(fill="x")

        # Sub-tab 2.2: OCR items
        ocr_row = tk.Frame(sub_ocr, bg=C_BG)
        ocr_row.pack(fill="x")
        ocr_q_in = RoundedInput(ocr_row, initial="", placeholder="每张卡片共有的按钮文字（如：立即沟通、打招呼、查看）")
        ocr_q_in.pack(side="left", fill="x", expand=True)

        def preview_ocr_list():
            q = ocr_q_in.get().strip()
            if not q:
                status_lbl.config(text="请先输入按钮文字再扫描", fg=C_AMBER_INK)
                return
            dlg.withdraw()

            def _go():
                try:
                    res = http.post_json("/api/tools/list/preview", {"source_mode": "ocr_items", "query": q, "region": ls["region"]}, timeout=20.0)
                except Exception as exc:
                    res = {"ok": False, "detail": str(exc)}

                def _apply():
                    if dlg.winfo_exists():
                        dlg.deiconify()
                        dlg.lift()
                        if res.get("ok"):
                            ls["count"] = int(res.get("count", 0))
                            ls["first_xy"] = res.get("first_xy")
                            status_lbl.config(text=f"✓ 当前屏识别到 {ls['count']} 张卡片", fg=C_GREEN_INK if ls["count"] else C_AMBER_INK)
                        else:
                            status_lbl.config(text=f"扫描失败：{res.get('detail', '')[:45]}", fg=C_RED_INK)
                        finalize_size()

                root.after(0, _apply)

            threading.Thread(target=_go, daemon=True).start()

        CanvasPillButton(ocr_row, "扫描", preview_ocr_list, icon="eye", bg=C_SUB, hover_bg=C_MUTED_BG, fg=C_BLUE_INK, border=C_BLUE_BORDER, height=30, radius=9, padx=10).pack(side="right", padx=(6, 0))

        # Sub-tab 2.3: Image items
        img_card = tk.Frame(sub_img, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        img_card.pack(fill="x")
        img_info = tk.Label(img_card, text="框选每张卡片上重复出现的按钮或图标", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        img_info.pack(side="left", fill="x", expand=True)

        def crop_card_icon():
            dlg.withdraw()
            root.withdraw()

            def _on_c(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("filename"):
                    ls["template"] = r["filename"]
                    rg = r.get("region") or {}
                    ls["first_xy"] = [int(rg.get("left", 0)) + int(rg.get("width", 0)) // 2, int(rg.get("top", 0)) + int(rg.get("height", 0)) // 2]
                    if dlg.winfo_exists():
                        img_info.config(text=f"✓ 已捕获卡片模板：{r['filename']}", fg=C_GREEN_INK)
                        finalize_size()

            _open_inline_cropper(root, _on_c, save_name=f"card_{int(time.time()) % 10000}")

        CanvasPillButton(img_card, "框选模板", crop_card_icon, icon="crop", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=28, radius=9, padx=10, bold=True).pack(side="right", padx=(8, 0))

        # Sub-tab 2.4: Irregular/Grid step
        grid_card = tk.Frame(sub_grid, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        grid_card.pack(fill="x")
        grid_info = tk.Label(grid_card, text="依次点选前两张卡片", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        grid_info.pack(side="left", fill="x", expand=True)

        def pick_two_grid_pts():
            dlg.withdraw()
            root.withdraw()

            def _on_p1(r1: dict[str, Any]):
                if r1.get("cancelled"):
                    root.deiconify()
                    if dlg.winfo_exists():
                        dlg.deiconify()
                    return
                ls["pt1"] = (int(r1["x"]), int(r1["y"]))
                ls["first_xy"] = [int(r1["x"]), int(r1["y"])]

                def _on_p2(r2: dict[str, Any]):
                    root.deiconify()
                    if dlg.winfo_exists():
                        dlg.deiconify()
                        dlg.lift()
                    if not r2.get("cancelled"):
                        ls["pt2"] = (int(r2["x"]), int(r2["y"]))
                        dx = ls["pt2"][0] - ls["pt1"][0]
                        dy = ls["pt2"][1] - ls["pt1"][1]
                        if dlg.winfo_exists():
                            grid_info.config(text=f"✓ 首卡 {ls['pt1']} · 间距 Δ=({dx:+d}, {dy:+d})px（支持不等高）", fg=C_GREEN_INK)
                            finalize_size()

                _open_inline_point_picker(root, _on_p2, hint="步骤 2/2：左键点击【第 2 张同类卡片】位置  ·  ESC 取消")

            _open_inline_point_picker(root, _on_p1, hint="步骤 1/2：左键点击【第 1 张卡片】位置  ·  ESC 取消")

        CanvasPillButton(grid_card, "点选两张卡", pick_two_grid_pts, icon="crop", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=28, radius=9, padx=10, bold=True).pack(side="right", padx=(8, 0))

        # --- Card Action Mode (Click to Open vs Direct In-Card Multi-Field Fill!) + Max Limit ---
        card_behavior_box = tk.Frame(tab_cards, bg=C_BG)
        card_behavior_box.pack(fill="x", pady=(4, 0))

        beh_row = tk.Frame(card_behavior_box, bg=C_BG)
        beh_row.pack(fill="x", pady=(2, 6))
        CanvasSegmentControl(
            beh_row,
            options=[
                ("open_card", "点开每张卡（进详情）"),
                ("in_card", "卡片内直接操作 / 多处填值"),
            ],
            initial="open_card",
            on_change=lambda v: ls.update(card_action=v),
        ).pack(side="left")

        max_wrap = tk.Frame(beh_row, bg=C_BG)
        max_wrap.pack(side="right")
        tk.Label(max_wrap, text="最多(张)：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        card_max_in = RoundedInput(max_wrap, initial="30", mono=True)
        card_max_in.frame.config(width=62)
        card_max_in.pack(side="left")

        # Collapsible Advanced Options for Cards (clean progressive disclosure!)
        adv_open = {"v": False}
        adv_hdr = tk.Frame(card_behavior_box, bg=C_BG, cursor="hand2")
        adv_hdr.pack(fill="x", pady=(2, 2))
        adv_lbl = tk.Label(
            adv_hdr,
            text="▸ 更多选项（已默认开启：防重去重 · 对齐滚屏 · 防鼠标误触停泊）",
            fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w", cursor="hand2",
        )
        adv_lbl.pack(side="left", fill="x", expand=True)

        adv_body = tk.Frame(card_behavior_box, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        reg_row = tk.Frame(adv_body, bg=C_SUB)
        reg_row.pack(fill="x", pady=(0, 6))
        reg_lbl = tk.Label(reg_row, text="限定区域：全屏（推荐框选列表区更精准）", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        reg_lbl.pack(side="left", fill="x", expand=True)

        def pick_list_region():
            dlg.withdraw()
            root.withdraw()

            def _on_rg(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("region"):
                    ls["region"] = r["region"]
                    rg = r["region"]
                    if dlg.winfo_exists():
                        reg_lbl.config(text=f"✓ 已限定列表区 ({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg=C_GREEN_INK)

            _open_inline_cropper(root, _on_rg)

        CanvasPillButton(reg_row, "框选列表区", pick_list_region, icon="crop", bg=C_BG, hover_bg=C_MUTED_BG, fg=C_BLUE_INK, border=C_BLUE_BORDER, parent_bg=C_SUB, height=25, radius=8, padx=8).pack(side="right")

        ret_row = tk.Frame(adv_body, bg=C_SUB)
        ret_row.pack(fill="x", pady=(0, 6))
        tk.Label(ret_row, text="网页返回：", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8)).pack(side="left", padx=(0, 6))
        CanvasSegmentControl(
            ret_row,
            options=[("none", "自己录返回"), ("close_new_tab", "自动关新页签"), ("browser_back", "自动后退")],
            initial="none",
            on_change=lambda v: ls.update(return_mode=v),
            parent_bg=C_SUB,
        ).pack(side="left")

        dedupe_sw = CanvasToggleSwitch(adv_body, "防重复处理去重（模糊指纹，返回刷新绝不重复）", initial=True, bg=C_SUB)
        dedupe_sw.pack(fill="x", pady=(2, 2))
        scroll_sw = CanvasToggleSwitch(adv_body, "当前屏完成后自动重叠滚屏，触底自动结束", initial=True, bg=C_SUB)
        scroll_sw.pack(fill="x", pady=(2, 0))

        def _toggle_adv(_e: Any = None):
            adv_open["v"] = not adv_open["v"]
            if adv_open["v"]:
                adv_lbl.config(text="▾ 收起更多选项", fg=C_BLUE_INK)
                adv_body.pack(fill="x", pady=(4, 4), after=adv_hdr)
            else:
                adv_lbl.config(text="▸ 更多选项（已默认开启：防重去重 · 对齐滚屏 · 防鼠标误触停泊）", fg=C_MUTED)
                adv_body.pack_forget()
            finalize_size()

        adv_hdr.bind("<Button-1>", _toggle_adv)
        adv_lbl.bind("<Button-1>", _toggle_adv)

        sub_web.pack(fill="x", pady=(6, 4), before=card_behavior_box)

        # ==================== TOP TAB 3: QUICK TEXT LINES LIST LOOP ====================
        tk.Label(tab_lines, text="粘贴清单，每行一条", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        lines_frame = tk.Frame(tab_lines, bg=C_BG, highlightbackground=C_BORDER, highlightthickness=1)
        lines_frame.pack(fill="x", pady=(0, 8))
        lines_text = tk.Text(lines_frame, height=4, bg=C_BG, fg=C_INK, insertbackground=C_BLUE, relief="flat", bd=0, font=(MONO_FONT, 9), padx=8, pady=6)
        lines_text.pack(fill="x")

        lines_cfg = tk.Frame(tab_lines, bg=C_BG)
        lines_cfg.pack(fill="x")
        tk.Label(lines_cfg, text="当前项变量：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        lines_var_in = RoundedInput(lines_cfg, initial="kw", mono=True)
        lines_var_in.pack(side="left", fill="x", expand=True, padx=(4, 12))
        tk.Label(lines_cfg, text="最大次数：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        lines_max_in = RoundedInput(lines_cfg, initial="50", mono=True)
        lines_max_in.frame.config(width=70)
        lines_max_in.pack(side="left")

        # ==================== TOP TAB 4: FIXED TIMES / WHILE CONDITION ====================
        tw_times_box = tk.Frame(tab_tw, bg=C_BG)
        tw_while_box = tk.Frame(tab_tw, bg=C_BG)

        def _sw_tw(m: str):
            ls["tw_sub"] = m
            tw_times_box.pack_forget()
            tw_while_box.pack_forget()
            (tw_times_box if m == "times" else tw_while_box).pack(fill="x", pady=(8, 0))
            finalize_size()

        CanvasSegmentControl(tab_tw, options=[("times", "固定重复次数"), ("while_text", "满足屏幕文字时循环 (While)")], initial="times", on_change=_sw_tw).pack(anchor="w")
        tk.Label(tw_times_box, text="重复执行次数：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        times_in = RoundedInput(tw_times_box, initial="5", mono=True)
        times_in.pack(fill="x")

        tk.Label(tw_while_box, text="当屏幕持续出现以下文字时继续循环（如：下一页、加载更多）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        while_q_in = RoundedInput(tw_while_box, initial="下一页")
        while_q_in.pack(fill="x", pady=(0, 6))
        wmax_row = tk.Frame(tw_while_box, bg=C_BG)
        wmax_row.pack(fill="x")
        tk.Label(wmax_row, text="最大保护轮数：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        while_max_in = RoundedInput(wmax_row, initial="30", mono=True)
        while_max_in.frame.config(width=80)
        while_max_in.pack(side="left", padx=(4, 0))

        tw_times_box.pack(fill="x", pady=(8, 0))

        status_lbl.pack(fill="x", pady=(4, 0))
        top_map[initial_top].pack(fill="x", pady=(8, 4), before=status_lbl)

        def _safe_int(val_s: str, default: int) -> int:
            try:
                return int(val_s.strip())
            except Exception:
                return default

        def on_enter_loop():
            tt = ls["top_tab"]
            live_vars_upd: dict[str, str] = {}
            payload: dict[str, Any] = {"enter_branch": "loop"}

            if tt == "data_pool":
                pl = ls["selected_pool"]
                if not pl:
                    status_lbl.config(text="请先选择一个动态数据池，或切换到「文本清单」直接输入", fg=C_AMBER_INK)
                    return
                vname = pool_var_in.get().strip() or "row"
                mcap = max(0, _safe_int(pool_max_in.get(), 50))
                pname = pl["name"]
                sample = pl.get("sample_value")
                if isinstance(sample, dict):
                    live_vars_upd[vname] = json.dumps(sample, ensure_ascii=False)
                    for fk, fv in sample.items():
                        live_vars_upd[f"{vname}.{fk}"] = str(fv)
                elif sample not in (None, ""):
                    live_vars_upd[vname] = str(sample)
                step_obj = {
                    "name": f"遍历数据池「{pname[:14]}」→ {{{{{vname}}}}}",
                    "type": "loop",
                    "comment": f"动态数据池外层/嵌套循环（最多 {mcap or '不限'} 轮），循环内可直接用 {{{{{vname}}}}} 或其字段搜索",
                    "params": {
                        "loop_mode": "data_pool",
                        "pool_name": pname,
                        "item_var": vname,
                        "max_items": mcap,
                        "on_item_error": "continue_item",
                    },
                    "children": [],
                }
                payload["steps"] = [step_obj]
                payload["branch_label"] = f"池:{pname[:8]}"
                if live_vars_upd:
                    payload["live_vars_update"] = live_vars_upd

            elif tt == "text_lines":
                raw_txt = lines_text.get("1.0", "end").strip()
                items_l = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
                if not items_l:
                    status_lbl.config(text="请至少输入一行待遍历的内容", fg=C_AMBER_INK)
                    return
                vname = lines_var_in.get().strip() or "kw"
                mcap = max(0, _safe_int(lines_max_in.get(), 50))
                live_vars_upd[vname] = items_l[0]
                step_obj = {
                    "name": f"遍历清单 ({len(items_l)}项) → {{{{{vname}}}}}",
                    "type": "loop",
                    "params": {
                        "loop_mode": "text_lines",
                        "items_text": "\n".join(items_l),
                        "item_var": vname,
                        "max_items": mcap,
                        "on_item_error": "continue_item",
                    },
                    "children": [],
                }
                payload["steps"] = [step_obj]
                payload["branch_label"] = f"清单({len(items_l)})"
                payload["live_vars_update"] = live_vars_upd

            elif tt == "times_while":
                if ls["tw_sub"] == "times":
                    n = max(1, min(500, _safe_int(times_in.get(), 5)))
                    step_obj = {
                        "name": f"重复循环 {n} 次",
                        "type": "loop",
                        "params": {"loop_mode": "times", "times": n, "on_item_error": "continue_item"},
                        "children": [],
                    }
                    payload["steps"] = [step_obj]
                    payload["branch_label"] = f"循环{n}次"
                else:
                    wq = while_q_in.get().strip()
                    if not wq:
                        status_lbl.config(text="请填写 While 循环检测的屏幕文字", fg=C_AMBER_INK)
                        return
                    mcap = max(1, min(500, _safe_int(while_max_in.get(), 30)))
                    step_obj = {
                        "name": f"出现「{wq[:10]}」时循环",
                        "type": "loop",
                        "params": {
                            "loop_mode": "while",
                            "cond_type": "screen_text",
                            "query": wq,
                            "match_mode": "exists",
                            "max_items": mcap,
                            "max_iterations": mcap,
                            "on_item_error": "continue_item",
                        },
                        "children": [],
                    }
                    payload["steps"] = [step_obj]
                    payload["branch_label"] = f"While:{wq[:6]}"

            else:
                # Dynamic Page Cards / Elements Loop (`loop_list`)
                m = ls["card_mode"]
                is_in_card = ls["card_action"] == "in_card"
                mcap = max(0, _safe_int(card_max_in.get(), 30))
                params: dict[str, Any] = {
                    "source_mode": m,
                    "item_var": "card_text",
                    "click_before_children": not is_in_card,
                    "after_click_wait_ms": 600,
                    "after_click_mode": "fixed" if m == "web_cards" else "smart",
                    "dedupe": dedupe_sw.get(),
                    "auto_scroll": scroll_sw.get(),
                    "scroll_clicks": -4,
                    "max_items": mcap,
                    "on_item_error": "continue_item",
                    "return_mode": ls["return_mode"] if (m == "web_cards" and not is_in_card) else "none",
                    "region": ls["region"],
                }
                step_name = "遍历列表卡片"
                live_web_sel = ""
                live_xy = None

                if m == "web_cards":
                    sel = web_sel_in.get().strip() or ls["selector"]
                    if not sel:
                        status_lbl.config(text="请先点击「点2张识别」或填写同类卡片选择器", fg=C_AMBER_INK)
                        return
                    params["selector"] = sel
                    step_name = f"遍历网页卡片（限{mcap or '不限'} · {sel[:16]}）"
                    live_web_sel = sel if not is_in_card else ""
                elif m == "ocr_items":
                    q = ocr_q_in.get().strip()
                    if not q:
                        status_lbl.config(text="请填写卡片入口按钮文字（如：立即沟通）", fg=C_AMBER_INK)
                        return
                    params["query"] = q
                    params["exact"] = False
                    step_name = f"遍历找字卡片「{q[:12]}」"
                    live_xy = ls["first_xy"] if not is_in_card else None
                elif m == "image_items":
                    if not ls["template"]:
                        status_lbl.config(text="请先点击「框选模板」截取卡片特征图标/按钮", fg=C_AMBER_INK)
                        return
                    params["template"] = ls["template"]
                    params["confidence"] = 0.82
                    step_name = f"遍历找图卡片「{ls['template'].replace('.png', '')[:12]}」"
                    live_xy = ls["first_xy"] if not is_in_card else None
                else:
                    if not ls["pt1"] or not ls["pt2"]:
                        status_lbl.config(text="请先点击「点选两张卡」标定第 1、2 张卡片位置", fg=C_AMBER_INK)
                        return
                    params["start_x"] = ls["pt1"][0]
                    params["start_y"] = ls["pt1"][1]
                    params["step_x"] = ls["pt2"][0] - ls["pt1"][0]
                    params["step_y"] = ls["pt2"][1] - ls["pt1"][1]
                    params["count"] = 6
                    step_name = f"自适应遍历卡片 Δ({params['step_x']:+d},{params['step_y']:+d})"
                    live_xy = list(ls["pt1"]) if not is_in_card else None

                step_obj = {
                    "name": step_name,
                    "type": "loop_list",
                    "comment": (
                        "卡片内直接操作模式：循环体内点击自动记录相对第1张卡的偏移，适配不等高与滚屏！"
                        if is_in_card
                        else "点开卡片详情模式：自动逐张点开、去重防重发、防误触停泊与对齐滚屏"
                    ),
                    "params": params,
                    "children": [],
                }
                payload["steps"] = [step_obj]
                payload["branch_label"] = "卡片内循环" if is_in_card else "卡片循环"
                payload["live_vars_update"] = {"card_text": "（当前卡片文字摘要）"}
                if is_in_card and ls["first_xy"] and len(ls["first_xy"]) == 2:
                    payload["card_relative"] = True
                    payload["card_anchor"] = [int(ls["first_xy"][0]), int(ls["first_xy"][1])]
                elif live_web_sel:
                    payload["live_click_web_selector"] = live_web_sel
                elif live_xy and len(live_xy) == 2:
                    payload["live_click_only"] = True
                    payload["live_click_x"] = int(live_xy[0])
                    payload["live_click_y"] = int(live_xy[1])

            close_me(resume=False)
            post_bg(
                "/api/tools/recorder/insert-step",
                payload,
                lambda _r: (
                    step_lbl.config(
                        text=(
                            f"已进入循环，可填入变量"
                            if tt in ("data_pool", "text_lines")
                            else ("卡片内录制：请在第1张卡内操作" if (tt == "cards" and ls["card_action"] == "in_card") else "循环中：请示范处理第1项")
                        ),
                        fg=C_GREEN_INK,
                    ),
                    resume_after_modal(),
                ),
            )

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        CanvasPillButton(footer, "进入循环体录制", on_enter_loop, icon="loop", bg=C_GREEN_INK, hover_bg="#166534", fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
        finalize_size()

    # ========================================================================
    # TOOL 2: Instant (<40ms) 1-Click Seamless `找图点` (In-Process Cropper + Live Click!)
    # ========================================================================
    def quick_image_click():
        close_active_drawer(resume=False)
        root.withdraw()

        def _on_cropped(res: dict[str, Any]):
            if res.get("cancelled") or not res.get("filename"):
                root.deiconify()
                resume_after_modal()
                return
            fname = res["filename"]
            rg = res.get("region") or {}
            cx = int(rg.get("left", 0)) + int(rg.get("width", 0)) // 2
            cy = int(rg.get("top", 0)) + int(rg.get("height", 0)) // 2
            step = {
                "name": f"找图点击「{fname.replace('.png', '')}」",
                "type": "image_click",
                "params": {"template": fname, "confidence": 0.82, "timeout_sec": 8, "button": "left", "clicks": 1},
            }

            def _commit():
                try:
                    http.post_json(
                        "/api/tools/recorder/insert-step",
                        {"steps": [step], "live_click_only": True, "live_click_x": cx, "live_click_y": cy},
                        timeout=10.0,
                    )
                    root.after(0, lambda fn=fname: step_lbl.config(text=f"已点「{fn[:12]}」", fg=C_GREEN_INK))
                except Exception as err:
                    root.after(0, lambda e=str(err): step_lbl.config(text=f"找图失败: {e[:14]}", fg=C_RED_INK))
                finally:
                    root.after(0, lambda: (root.deiconify(), resume_after_modal()))

            threading.Thread(target=_commit, daemon=True).start()

        _open_inline_cropper(root, _on_cropped, save_name=f"btn_{int(time.time()) % 10000}")

    # ========================================================================
    # TOOL 3: 条件判断与分支录制（支持在循环内判断当前卡片 · 跳过/跳出/分支/手机协助 + 找字点）
    # ========================================================================
    def open_vision_popover():
        if active_drawer["kind"] == "vision":
            close_active_drawer(resume=True)
            return
        in_card_loop = any(f.get("step_type") == "loop_list" for f in (state.get("scope_stack") or []))
        in_any_loop = any(f.get("branch") == "loop" for f in (state.get("scope_stack") or []))

        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "vision",
            "添加条件",
            (
                "按当前项的文字或画面判断"
                if in_any_loop
                else "选择判断依据，再录制分支动作"
            ),
            width=548,
            accent_color=C_BLUE,
        )

        def close_me(resume: bool = True):
            if dlg.winfo_exists():
                dlg.destroy()
            if active_drawer.get("win") is dlg:
                active_drawer["kind"] = None
                active_drawer["win"] = None
                active_drawer["close_fn"] = None
                _highlight_tab(None)
            if resume:
                resume_after_modal()

        active_drawer["close_fn"] = close_me
        close_holder["fn"] = lambda: close_me(resume=True)
        dlg.bind("<Escape>", lambda _e: close_me(resume=True))

        cs: dict[str, Any] = {
            "tab": "var_check" if in_card_loop else "screen_text",
            "var_op": "contains",
            "text_mm": "exists",
            "img_mm": "exists",
            "region": None,
            "template": "",
            "action": "enter_then",  # enter_then | continue | break | phone_help
        }

        tab_var = tk.Frame(body, bg=C_BG)
        tab_txt = tk.Frame(body, bg=C_BG)
        tab_img = tk.Frame(body, bg=C_BG)
        tab_ocr_click = tk.Frame(body, bg=C_BG)
        c_tabs = {"var_check": tab_var, "screen_text": tab_txt, "screen_image": tab_img, "ocr_click": tab_ocr_click}

        action_box = tk.Frame(body, bg=C_BG)
        c_status = tk.Label(body, text="", fg=C_AMBER_INK, bg=C_BG, font=(UI_FONT, 8), anchor="w")

        def switch_ctab(t: str):
            cs["tab"] = t
            for f in c_tabs.values():
                f.pack_forget()
            c_tabs[t].pack(fill="x", pady=(8, 6), before=action_box)
            if t == "ocr_click":
                action_box.pack_forget()
                confirm_btn.configure_style(text="找字并点击")
            else:
                if not action_box.winfo_ismapped():
                    action_box.pack(fill="x", pady=(2, 2), before=c_status)
                _refresh_confirm_lbl()
            finalize_size()

        CanvasSegmentControl(
            body,
            options=[
                ("var_check", "变量 / 卡片文字"),
                ("screen_text", "屏幕出现文字"),
                ("screen_image", "屏幕出现图片"),
                ("ocr_click", "找字点"),
            ],
            initial=cs["tab"],
            on_change=switch_ctab,
        ).pack(anchor="w")

        # --- Cond Tab 1: Variable / Card Text ---
        vrow = tk.Frame(tab_var, bg=C_BG)
        vrow.pack(fill="x", pady=(0, 6))
        tk.Label(vrow, text="检查变量：", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold")).pack(side="left")
        c_var_in = RoundedInput(vrow, initial="card_text" if in_card_loop else "result_1", mono=True)
        c_var_in.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # Quick variable pills (card_text + live extracted/loop vars)
        qvars = ["card_text"] + [k for k in (state.get("live_vars") or {}).keys() if k != "card_text"]
        if qvars:
            chip_r = tk.Frame(tab_var, bg=C_BG)
            chip_r.pack(fill="x", pady=(0, 6))
            for qk in qvars[:5]:
                CanvasPillButton(
                    chip_r, text=qk[:14], command=lambda k=qk: c_var_in.set(k),
                    bg=C_SUB, hover_bg=C_BLUE_TINT, fg=C_BLUE_INK, border=C_BORDER, height=22, radius=7, padx=7,
                ).pack(side="left", padx=(0, 4))

        CanvasSegmentControl(
            tab_var,
            options=[
                ("contains", "包含"),
                ("not_contains", "不包含"),
                ("contains_any", "含任一词"),
                ("equals", "等于"),
                ("not_empty", "非空"),
            ],
            initial="contains",
            on_change=lambda o: cs.update(var_op=o),
        ).pack(anchor="w", pady=(0, 6))

        c_var_tgt = RoundedInput(tab_var, initial="", placeholder="目标关键词（如：在线 / 已沟通，多个词用逗号隔开）")
        c_var_tgt.pack(fill="x")

        # --- Cond Tab 2: Live Screen / Card OCR Text ---
        c_txt_in = RoundedInput(tab_txt, initial="", placeholder="输入要检测的文字（如：已沟通, 验证码, 失败，逗号隔开）")
        c_txt_in.pack(fill="x", pady=(0, 6))

        txt_opt_row = tk.Frame(tab_txt, bg=C_BG)
        txt_opt_row.pack(fill="x", pady=(0, 4))
        CanvasSegmentControl(
            txt_opt_row,
            options=[("exists", "出现该文字"), ("not_exists", "未出现该文字")],
            initial="exists",
            on_change=lambda m: cs.update(text_mm=m),
        ).pack(side="left")

        rg_btn_lbl = tk.StringVar(value="限定区域")
        def _pick_cond_reg():
            dlg.withdraw()
            root.withdraw()
            def _on_r(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("region"):
                    cs["region"] = r["region"]
                    txt_card_sw.set(False)
                    rg_btn_lbl.set(f"✓ {r['region']['width']}×{r['region']['height']}")
                    reg_pick_btn.configure_style(text=rg_btn_lbl.get(), fg=C_GREEN_INK, border=C_GREEN_BORDER)
            _open_inline_cropper(root, _on_r)

        reg_pick_btn = CanvasPillButton(txt_opt_row, "框选区域", _pick_cond_reg, icon="crop", bg=C_SUB, hover_bg=C_MUTED_BG, fg=C_BLUE_INK, border=C_BLUE_BORDER, height=28, radius=8, padx=9)
        reg_pick_btn.pack(side="right")

        txt_card_sw = CanvasToggleSwitch(tab_txt, "仅检测当前循环卡片范围内（防误扫其他卡片）", initial=in_card_loop)
        txt_card_sw.pack(fill="x", pady=(4, 0))

        # --- Cond Tab 3: Live Screen / Card Image ---
        img_row = tk.Frame(tab_img, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
        img_row.pack(fill="x", pady=(0, 6))
        c_img_lbl = tk.Label(img_row, text="框选识别目标", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        c_img_lbl.pack(side="left", fill="x", expand=True)

        def _crop_cond_img():
            dlg.withdraw()
            root.withdraw()
            def _on_c(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("filename"):
                    cs["template"] = r["filename"]
                    if dlg.winfo_exists():
                        c_img_lbl.config(text=f"✓ 已捕获判断图：{r['filename']}", fg=C_GREEN_INK)
                        finalize_size()
            _open_inline_cropper(root, _on_c, save_name=f"cond_{int(time.time()) % 10000}")

        CanvasPillButton(img_row, "框选图片", _crop_cond_img, icon="crop", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=28, radius=9, padx=10, bold=True).pack(side="right", padx=(8, 0))

        img_opt_r = tk.Frame(tab_img, bg=C_BG)
        img_opt_r.pack(fill="x")
        CanvasSegmentControl(img_opt_r, options=[("exists", "出现该图"), ("not_exists", "未出现该图")], initial="exists", on_change=lambda m: cs.update(img_mm=m)).pack(side="left")
        img_card_sw = CanvasToggleSwitch(tab_img, "仅检测当前循环卡片范围内", initial=in_card_loop)
        img_card_sw.pack(fill="x", pady=(6, 0))

        # --- Cond Tab 4: Quick OCR Click ---
        tk.Label(tab_ocr_click, text="要点击的文字", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        ocr_in = RoundedInput(tab_ocr_click, initial="")
        ocr_in.pack(fill="x", pady=(0, 6))
        ocr_live_toggle = CanvasToggleSwitch(tab_ocr_click, "插入后立即识别并点击它，无缝进入下一步", initial=True)
        ocr_live_toggle.pack(fill="x")

        # --- Shared "When Condition Matches, What Should Happen?" Action Selector ---
        tk.Frame(action_box, bg=C_BORDER, height=1).pack(fill="x", pady=(4, 7))
        tk.Label(action_box, text="满足条件时", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

        def _refresh_confirm_lbl():
            lbl_map = {
                "enter_then": "进入「满足」分支录制",
                "continue": "插入判断并继续录",
                "break": "插入判断并继续录",
                "phone_help": "插入手机协助判断",
            }
            confirm_btn.configure_style(text=lbl_map.get(cs["action"], "确认插入"))

        act_opts = [
            ("enter_then", "录满足分支"),
            ("continue", "跳过本项"),
            ("break", "跳出循环"),
            ("phone_help", "发手机协助"),
        ]
        CanvasSegmentControl(
            action_box,
            options=act_opts,
            initial="enter_then",
            on_change=lambda a: (cs.update(action=a), _refresh_confirm_lbl()),
        ).pack(anchor="w")

        action_box.pack(fill="x", pady=(2, 2))
        c_status.pack(fill="x", pady=(2, 0))
        c_tabs[cs["tab"]].pack(fill="x", pady=(8, 6), before=action_box)

        def on_confirm():
            t = cs["tab"]
            if t == "ocr_click":
                q = ocr_in.get().strip()
                if not q:
                    c_status.config(text="请填写要查找点击的文字")
                    return
                step = {"name": f"找字点击「{q[:14]}」", "type": "ocr_click", "params": {"query": q, "timeout_sec": 8, "exact": False}}
                do_live = ocr_live_toggle.get()
                close_me(resume=False)

                def _run_ocr():
                    try:
                        if do_live:
                            scan = http.post_json("/api/tools/vision/ocr-scan", {}, timeout=20.0)
                            hit = next((it for it in (scan.get("items") or []) if q.lower() in str(it.get("text", "")).lower()), None)
                            if hit:
                                http.post_json(
                                    "/api/tools/recorder/insert-step",
                                    {"steps": [step], "live_click_only": True, "live_click_x": hit["cx"], "live_click_y": hit["cy"]},
                                    timeout=10.0,
                                )
                                root.after(0, resume_after_modal)
                                return
                        http.post_json("/api/tools/recorder/insert-step", {"steps": [step]}, timeout=10.0)
                    finally:
                        root.after(0, resume_after_modal)

                threading.Thread(target=_run_ocr, daemon=True).start()
                return

            cond_params: dict[str, Any] = {}
            cond_name = "条件判断"
            if t == "var_check":
                vn = c_var_in.get().strip() or "card_text"
                op = cs["var_op"]
                tgt = c_var_tgt.get().strip()
                if op not in ("not_empty", "is_empty") and not tgt:
                    c_status.config(text="请填写目标关键词或数值")
                    return
                cond_params = {"cond_type": "var_check", "var_name": vn, "op": op, "target": tgt}
                cond_name = f"若 {vn} {op}「{tgt[:10]}」"
            elif t == "screen_text":
                q = c_txt_in.get().strip()
                if not q:
                    c_status.config(text="请填写要检测的屏幕文字")
                    return
                cond_params = {
                    "cond_type": "screen_text",
                    "query": q,
                    "match_mode": cs["text_mm"],
                    "use_current_card_region": txt_card_sw.get(),
                    "region": None if txt_card_sw.get() else cs["region"],
                }
                cond_name = f"若{'未见' if cs['text_mm'] == 'not_exists' else '见'}「{q[:10]}」"
            else:
                if not cs["template"]:
                    c_status.config(text="请先点击「框选图片」截取判断模板")
                    return
                cond_params = {
                    "cond_type": "screen_image",
                    "template": cs["template"],
                    "confidence": 0.82,
                    "match_mode": cs["img_mm"],
                    "use_current_card_region": img_card_sw.get(),
                }
                cond_name = f"若{'未见' if cs['img_mm'] == 'not_exists' else '见'}图「{cs['template'].replace('.png', '')[:10]}」"

            act = cs["action"]
            children: list[dict[str, Any]] = []
            enter_br = ""
            if act == "enter_then":
                enter_br = "then"
            elif act == "continue":
                children.append({"name": "跳过本项继续下一轮 (continue)", "type": "loop_control", "params": {"action": "continue"}})
            elif act == "break":
                children.append({"name": "提前跳出当前循环 (break)", "type": "loop_control", "params": {"action": "break"}})
            elif act == "phone_help":
                children.append(
                    {
                        "name": "条件命中推送手机决策",
                        "type": "human_approval",
                        "params": {
                            "title": f"命中条件：{cond_name}",
                            "prompt": "请查看截图并决定是否继续",
                            "approval_type": "confirm",
                            "capture_mode": "region" if cs["region"] else "full_screen",
                            "region": cs["region"],
                            "save_to": "patrol_decision",
                            "on_reject": "fail",
                        },
                    }
                )

            step_obj = {
                "name": cond_name,
                "type": "condition_if",
                "params": cond_params,
                "children": children,
                "else_children": [],
            }
            close_me(resume=False)
            post_bg(
                "/api/tools/recorder/insert-step",
                {
                    "steps": [step_obj],
                    "enter_branch": enter_br,
                    "branch_label": cond_name[:12],
                },
                lambda _r: (
                    step_lbl.config(
                        text=("已进「满足」分支（可点顶栏切否则）" if enter_br else f"已插入：{cond_name[:12]}"),
                        fg=C_BLUE_INK,
                    ),
                    resume_after_modal(),
                ),
            )

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        confirm_btn = CanvasPillButton(footer, "进入「满足」分支录制", on_confirm, icon="check", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True)
        confirm_btn.pack(side="right")
        finalize_size()

    # ========================================================================
    # TOOL 4: 用变量 / 数据池填入 (Scalable Searchable Picker for 1 ~ 500+ Vars & Pools)
    # ========================================================================
    def open_data_var_popover(prefer_extracted: bool = False):
        if active_drawer["kind"] == "vars":
            close_active_drawer(resume=True)
            return
        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "vars",
            "插入数据",
            "点击一行，填入当前输入框",
            width=540,
            accent_color=C_GREEN_INK,
        )

        def close_me(resume: bool = True):
            if dlg.winfo_exists():
                dlg.destroy()
            if active_drawer.get("win") is dlg:
                active_drawer["kind"] = None
                active_drawer["win"] = None
                active_drawer["close_fn"] = None
                _highlight_tab(None)
            if resume:
                resume_after_modal()

        active_drawer["close_fn"] = close_me
        close_holder["fn"] = lambda: close_me(resume=True)
        dlg.bind("<Escape>", lambda _e: close_me(resume=True))

        # 1. Clean Top Search Bar + Category Filter Tabs
        search_in = RoundedInput(body, initial="", placeholder="搜索变量名、数据池、字段或预览值...")
        search_in.pack(fill="x", pady=(0, 8))

        cat_bar = tk.Frame(body, bg=C_BG)
        cat_bar.pack(fill="x", pady=(0, 8))

        # 2. Scrollable Fixed-Height Card List Viewport (handles 500+ variables without overflowing screen!)
        list_outer = tk.Frame(body, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1)
        list_outer.pack(fill="x", pady=(0, 8))

        list_canvas = tk.Canvas(list_outer, bg=C_SUB, height=232, highlightthickness=0, bd=0)
        list_scroll = tk.Scrollbar(list_outer, orient="vertical", command=list_canvas.yview, width=10)
        list_inner = tk.Frame(list_canvas, bg=C_SUB)
        list_inner_id = list_canvas.create_window((0, 0), window=list_inner, anchor="nw")
        list_canvas.configure(yscrollcommand=list_scroll.set)
        list_canvas.pack(side="left", fill="both", expand=True)
        list_scroll.pack(side="right", fill="y")

        def _sync_scroll(_e: Any = None):
            list_canvas.configure(scrollregion=list_canvas.bbox("all"))

        def _sync_width(e: Any):
            list_canvas.itemconfigure(list_inner_id, width=e.width)

        list_inner.bind("<Configure>", _sync_scroll)
        list_canvas.bind("<Configure>", _sync_width)

        def _on_wheel(e: Any):
            if list_canvas.winfo_exists():
                list_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")

        list_canvas.bind("<MouseWheel>", _on_wheel)
        list_inner.bind("<MouseWheel>", _on_wheel)

        loading_lbl = tk.Label(list_inner, text="正在加载变量与数据池...", fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8), pady=24)
        loading_lbl.pack(fill="x")

        # 3. Compact Single-Row Input Options Strip (clean, zero clutter)
        opts_row = tk.Frame(body, bg=C_BG)
        opts_row.pack(fill="x")
        clear_toggle = CanvasToggleSwitch(opts_row, "填入前清空 (Ctrl+A)", initial=False)
        clear_toggle.pack(side="left", padx=(0, 18))
        enter_toggle = CanvasToggleSwitch(opts_row, "填入后按回车", initial=False)
        enter_toggle.pack(side="left")

        count_lbl = tk.Label(footer, text="", fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8))
        count_lbl.pack(side="left")

        picker_state: dict[str, Any] = {
            "all_items": [],
            "category": "all",
            "cat_btns": {},
        }

        def inject_var_now(expr: str, live_val: str, label: str, extra_steps: Optional[list[dict]] = None):
            steps = list(extra_steps or [])
            steps.append(
                {
                    "name": f"动态填入 {label}",
                    "type": "text_input",
                    "params": {
                        "text": expr,
                        "mode": "auto",
                        "clear_before": clear_toggle.get(),
                        "press_enter": enter_toggle.get(),
                        "char_delay_ms": 18,
                    },
                }
            )
            close_me(resume=False)
            post_bg(
                "/api/tools/recorder/insert-step",
                {
                    "steps": steps,
                    "live_type_text": live_val,
                    "live_clear_before": clear_toggle.get(),
                    "live_press_enter": enter_toggle.get(),
                },
                lambda _r: (step_lbl.config(text=f"已填入 {label}", fg=C_GREEN_INK), resume_after_modal()),
            )

        def _render_list():
            if not dlg.winfo_exists():
                return
            for w in list_inner.winfo_children():
                w.destroy()

            q = search_in.get().strip().lower()
            cat = picker_state["category"]
            filtered = []
            for it in picker_state["all_items"]:
                if cat != "all" and it["cat"] != cat:
                    continue
                if q:
                    hay = f"{it['title']} {it['expr']} {it['preview']} {it['badge']}".lower()
                    if q not in hay:
                        continue
                filtered.append(it)

            total = len(filtered)
            count_lbl.config(text=f"显示 {min(total, 80)} / {total} 项" if total > 80 else f"共 {total} 项可用")

            if not filtered:
                empty_txt = "没有匹配的变量，试试换个关键词" if q else "暂无可用项 · 可先点悬浮条「提取结果」抓取数据"
                tk.Label(list_inner, text=empty_txt, fg=C_MUTED, bg=C_SUB, font=(UI_FONT, 8), pady=30).pack(fill="x")
                list_canvas.yview_moveto(0)
                return

            # Render up to 80 clean rows at a time (search filters the full unlimited list!)
            for it in filtered[:80]:
                row = tk.Frame(list_inner, bg=C_BG, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=7, cursor="hand2")
                row.pack(fill="x", padx=6, pady=(5, 0))

                left_col = tk.Frame(row, bg=C_BG, cursor="hand2")
                left_col.pack(side="left", fill="x", expand=True)

                top_line = tk.Frame(left_col, bg=C_BG, cursor="hand2")
                top_line.pack(fill="x")

                badge_lbl = tk.Label(
                    top_line,
                    text=it["badge"],
                    fg=it["badge_fg"],
                    bg=it["badge_bg"],
                    font=(UI_FONT, 7, "bold"),
                    padx=5,
                    pady=1,
                    cursor="hand2",
                )
                badge_lbl.pack(side="left", padx=(0, 6))

                title_lbl = tk.Label(
                    top_line,
                    text=it["title"],
                    fg=C_INK,
                    bg=C_BG,
                    font=(MONO_FONT, 9, "bold"),
                    anchor="w",
                    cursor="hand2",
                )
                title_lbl.pack(side="left", fill="x", expand=True)

                sub_lbl = tk.Label(
                    left_col,
                    text=it["preview"] or "（空值）",
                    fg=C_MUTED,
                    bg=C_BG,
                    font=(UI_FONT, 8),
                    anchor="w",
                    cursor="hand2",
                )
                sub_lbl.pack(fill="x", pady=(2, 0))

                act_lbl = tk.Label(
                    row,
                    text="填入 →",
                    fg=C_BLUE_INK,
                    bg=C_BLUE_TINT,
                    font=(UI_FONT, 8, "bold"),
                    padx=9,
                    pady=4,
                    cursor="hand2",
                )
                act_lbl.pack(side="right", padx=(8, 0))

                def _fire(_e: Any = None, item=it):
                    inject_var_now(item["expr"], item["live_val"], item["label"], item.get("extra_steps"))

                def _enter(_e: Any = None, r=row, lc=left_col, tl=top_line, ttl=title_lbl, sl=sub_lbl):
                    for w in (r, lc, tl, ttl, sl):
                        w.config(bg="#F8FAFC")
                    r.config(highlightbackground=C_BLUE_BORDER)

                def _leave(_e: Any = None, r=row, lc=left_col, tl=top_line, ttl=title_lbl, sl=sub_lbl):
                    for w in (r, lc, tl, ttl, sl):
                        w.config(bg=C_BG)
                    r.config(highlightbackground=C_BORDER)

                for w in (row, left_col, top_line, badge_lbl, title_lbl, sub_lbl, act_lbl):
                    w.bind("<Button-1>", _fire)
                    w.bind("<Enter>", _enter)
                    w.bind("<Leave>", _leave)
                    w.bind("<MouseWheel>", _on_wheel)

            tk.Frame(list_inner, bg=C_SUB, height=6).pack(fill="x")
            list_canvas.yview_moveto(0)

        def _build_cat_tabs(counts: dict[str, int]):
            for w in cat_bar.winfo_children():
                w.destroy()
            opts = [
                ("all", f"全部 ({counts['all']})"),
                ("live", f"本次提取 ({counts['live']})"),
                ("pool", f"数据池 ({counts['pool']})"),
                ("global", f"全局变量 ({counts['global']})"),
            ]
            default_cat = "live" if (prefer_extracted and counts["live"] > 0) else "all"
            picker_state["category"] = default_cat
            seg = CanvasSegmentControl(
                cat_bar,
                options=opts,
                initial=default_cat,
                on_change=lambda c: (picker_state.update(category=c), _render_list()),
            )
            seg.pack(anchor="w")

        search_in.var.trace_add("write", lambda *_a: _render_list())

        def _fetch():
            err_msg = ""
            try:
                cd = http.get_json("/api/tools/recorder/context-data", timeout=5.0)
            except Exception as exc:
                err_msg = str(exc)
                cd = {"pools": [], "variables": [], "live_vars": {}, "preview_values": {}}

            def _hydrate():
                if not dlg.winfo_exists():
                    return
                if err_msg:
                    for w in list_inner.winfo_children():
                        w.destroy()
                    tk.Label(list_inner, text=f"读取失败（{err_msg[:50]}），请关闭后重试", fg=C_RED_INK, bg=C_SUB, font=(UI_FONT, 8), pady=24).pack(fill="x")
                    finalize_size()
                    return

                lvars = cd.get("live_vars") or {}
                pools = cd.get("pools") or []
                gvars = cd.get("variables") or []
                previews = cd.get("preview_values") or {}

                items: list[dict[str, Any]] = []
                # 1. Live extracted results (NO hard [:8] cap!)
                for k, v in lvars.items():
                    sv = str(v)
                    short = sv.replace("\n", " ").strip()
                    if len(short) > 44:
                        short = short[:44] + "…"
                    items.append({
                        "cat": "live",
                        "badge": "提取",
                        "badge_bg": C_CYAN_TINT,
                        "badge_fg": C_CYAN_INK,
                        "title": f"{{{{{k}}}}}",
                        "preview": f"实时值：{short}" if short else "（空）",
                        "expr": f"{{{{{k}}}}}",
                        "live_val": sv,
                        "label": f"{{{{{k}}}}}",
                        "extra_steps": None,
                    })

                # 2. Data Pools (NO hard [:6] cap, supports multi-field pools!)
                for pl in pools:
                    pname = pl["name"]
                    avail = pl.get("available_count", 0)
                    sample = pl.get("sample_value")
                    fields = pl.get("fields") or []
                    pop_step = {"name": f"从数据池「{pname}」取一条", "type": "pool_pop", "params": {"pool_name": pname, "save_to": "pool_item", "on_empty": "skip_remaining"}}
                    current = pl.get("loop_var") if pl.get("mode") == "consume_once" else None
                    variable = current or "pool_item"
                    if fields and isinstance(sample, dict):
                        for f in fields:
                            sval = str(sample.get(f, ""))
                            s_short = sval.replace("\n", " ")[:32]
                            items.append({
                                "cat": "pool",
                                "badge": "本轮" if current else "数据池",
                                "badge_bg": C_GREEN_TINT,
                                "badge_fg": C_GREEN_INK,
                                "title": f"{pname}.{f}",
                                "preview": f"余 {avail} 条 · 首条：{s_short}" if s_short else f"余 {avail} 条",
                                "expr": f"{{{{{variable}.{f}}}}}",
                                "live_val": sval,
                                "label": f"{variable}.{f}",
                                "extra_steps": None if current else [pop_step],
                            })
                    else:
                        sval = str(sample or "")
                        s_short = sval.replace("\n", " ")[:32]
                        items.append({
                            "cat": "pool",
                            "badge": "本轮" if current else "数据池",
                            "badge_bg": C_GREEN_TINT,
                            "badge_fg": C_GREEN_INK,
                            "title": f"{pname}",
                            "preview": f"余 {avail} 条 · 首条：{s_short}" if s_short else f"余 {avail} 条",
                            "expr": "{{" + variable + "}}",
                            "live_val": sval,
                            "label": pname,
                            "extra_steps": None if current else [pop_step],
                        })

                # 3. Global Variables & Secrets (NO hard [:8] cap!)
                for gv in gvars:
                    k = gv["key"]
                    is_sec = bool(gv.get("is_secret"))
                    expr = f"{{{{secret.{k}}}}}" if is_sec else f"{{{{{k}}}}}"
                    val = str(previews.get(f"secret.{k}" if is_sec else k, ""))
                    short = "••••••（加密凭据，运行时自动解密）" if is_sec else (val.replace("\n", " ")[:40] or "（未设默认值）")
                    items.append({
                        "cat": "global",
                        "badge": "密钥" if is_sec else "变量",
                        "badge_bg": C_AMBER_TINT if is_sec else C_BLUE_TINT,
                        "badge_fg": C_AMBER_INK if is_sec else C_BLUE_INK,
                        "title": expr,
                        "preview": short,
                        "expr": expr,
                        "live_val": val,
                        "label": k,
                        "extra_steps": None,
                    })

                picker_state["all_items"] = items
                counts = {
                    "all": len(items),
                    "live": sum(1 for x in items if x["cat"] == "live"),
                    "pool": sum(1 for x in items if x["cat"] == "pool"),
                    "global": sum(1 for x in items if x["cat"] == "global"),
                }
                _build_cat_tabs(counts)
                _render_list()
                finalize_size()

            root.after(0, _hydrate)

        threading.Thread(target=_fetch, daemon=True).start()
        CanvasPillButton(footer, "关闭", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=28, radius=14, padx=14).pack(side="right")
        finalize_size()

    # ========================================================================
    # TOOL 5: 手机协助 (Send Cropped Region to Mobile App & Write Back Live!)
    # ========================================================================
    def open_mobile_popover():
        if active_drawer["kind"] == "mobile":
            close_active_drawer(resume=True)
            return
        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "mobile",
            "手机协助",
            "发送截图，自动回填手机回复",
            width=490,
            accent_color=C_VIOLET_INK,
        )

        apr_state: dict[str, Any] = {"region": None, "waiting": False}

        def close_me(resume: bool = True):
            if apr_state["waiting"]:
                apr_state["waiting"] = False
                post_bg("/api/tools/recorder/cancel-live-approval")
            if dlg.winfo_exists():
                dlg.destroy()
            if active_drawer.get("win") is dlg:
                active_drawer["kind"] = None
                active_drawer["win"] = None
                active_drawer["close_fn"] = None
                _highlight_tab(None)
            if resume:
                resume_after_modal()

        active_drawer["close_fn"] = close_me
        close_holder["fn"] = lambda: close_me(resume=True)
        dlg.bind("<Escape>", lambda _e: close_me(resume=True))

        tk.Label(body, text="手机通知标题", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        title_in = RoundedInput(body, initial="请查看截图并回复验证码/意见")
        title_in.pack(fill="x", pady=(0, 8))

        rg_row = tk.Frame(body, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=7)
        rg_row.pack(fill="x", pady=(0, 8))
        rg_lbl = tk.Label(rg_row, text="截图范围 · 全屏", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        rg_lbl.pack(side="left", fill="x", expand=True)

        def crop_apr():
            dlg.withdraw()
            root.withdraw()

            def _on_c(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("region"):
                    apr_state["region"] = r["region"]
                    rg = r["region"]
                    if dlg.winfo_exists():
                        rg_lbl.config(text=f"✓ 已框选 ({rg['width']}×{rg['height']})", fg=C_GREEN_INK)

            _open_inline_cropper(root, _on_c)

        CanvasPillButton(rg_row, "框选区域", crop_apr, icon="crop", bg=C_BG, hover_bg=C_MUTED_BG, fg=C_VIOLET_INK, border=C_VIOLET_BORDER, parent_bg=C_SUB, height=26, radius=8, padx=9).pack(side="right")

        apr_mode_seg = CanvasSegmentControl(
            body,
            options=[("text_input", "手机回复文本反写"), ("click_point", "手机点图回传点击"), ("confirm", "仅批准/拒绝")],
            initial="text_input",
        )
        apr_mode_seg.pack(anchor="w", pady=(0, 8))

        status_lbl = tk.Label(body, text="发送前请检查截图范围", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w")
        status_lbl.pack(fill="x")

        def send_live():
            if apr_state["waiting"]:
                return
            apr_state["waiting"] = True
            status_lbl.config(text="已推送到手机，等待手机端回复中...", fg=C_VIOLET_INK)
            t = apr_mode_seg.get()
            payload = {
                "title": title_in.get().strip() or "请查看截图并反馈",
                "prompt": "手机回复后将自动写入桌面并继续录制",
                "approval_type": t,
                "capture_mode": "region" if apr_state["region"] else "full_screen",
                "region": apr_state["region"],
                "save_to": "client_feedback",
                "auto_type_desktop": t == "text_input",
                "auto_click_point": t == "click_point",
                "defer_apply": True,
            }

            def _go():
                try:
                    res = http.post_json("/api/tools/recorder/live-approval", payload, timeout=315.0)
                    apr = res.get("approval") or {}
                    def _finish():
                        apr_state["waiting"] = False
                        if active_drawer["win"] is not dlg:
                            return
                        close_me(resume=False)
                        if apr.get("approved"):
                            post_bg(
                                "/api/tools/recorder/apply-feedback",
                                {
                                    "approval_type": t,
                                    "text": apr.get("text", ""),
                                    "point": apr.get("point"),
                                    "auto_type_desktop": t == "text_input",
                                    "auto_click_point": t == "click_point",
                                    "target_x": res.get("target_x"),
                                    "target_y": res.get("target_y"),
                                },
                                lambda _r: resume_after_modal(),
                            )
                        else:
                            notice("手机已拒绝，未插入")
                            resume_after_modal()
                    root.after(0, _finish)
                except Exception:
                    def failed():
                        if active_drawer["win"] is dlg:
                            apr_state["waiting"] = False
                            status_lbl.config(text="未收到手机回复，请检查连接后重试", fg=C_RED_INK)
                    root.after(0, failed)

            threading.Thread(target=_go, daemon=True).start()

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        CanvasPillButton(footer, "发手机并等待回填", send_live, icon="phone", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
        finalize_size()

    def open_steps():
        if active_drawer["kind"] == "steps":
            close_active_drawer()
            return
        stack = state["scope_stack"]
        branch = {"loop": "循环内", "then": "条件满足", "else": "否则"}
        path = "  /  ".join(["主流程"] + [branch.get(f["branch"], "子步骤") for f in stack])
        dlg, body, footer, close, resize = create_popover_sheet(
            "steps", "最近步骤", path, width=480)
        close["fn"] = close_active_drawer
        dlg.bind("<Escape>", lambda _: close_active_drawer())
        recent = state["recent_steps"]
        if not recent:
            tk.Label(body, bg=C_BG, fg=C_MUTED, text="切到目标窗口，点击或输入即可录制", pady=14).pack()
        for index, step in enumerate(recent, max(1, state["branch_count"] - len(recent) + 1)):
            selected = step is recent[-1]
            bg = C_BLUE_TINT if selected else C_BG
            row = tk.Frame(body, bg=bg, padx=8, pady=4)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=f"{index:02}", font=("Consolas", 10), fg=C_BLUE_INK if selected else C_MUTED, bg=bg).pack(side="left")
            tk.Label(row, text=step["name"].replace("\n", " ")[:31], font=(UI_FONT, 9),
                     bg=bg, fg=C_INK, anchor="w").pack(side="left", padx=12)

        def insert(name, kind, params):
            close_active_drawer(resume=False)
            if kind == "wait":
                name = f"等待 {name}"
            post_bg("/api/tools/recorder/insert-step",
                    {"steps": [{"name": name, "type": kind, "params": params}]},
                    lambda _: resume_after_modal())

        def choices(label, options):
            row = tk.Frame(body, bg=C_BG)
            row.pack(fill="x", pady=(10, 0))
            tk.Label(row, text=label, font=(UI_FONT, 8), fg=C_SEC, bg=C_BG, width=9, anchor="w").pack(side="left")
            for name, kind, params in options:
                CanvasPillButton(row, text=name, bg=C_SUB, border=C_BORDER, radius=8,
                                 command=lambda n=name, k=kind, p=params: insert(n, k, p)).pack(side="left", padx=3)

        tk.Frame(body, bg=C_BORDER, height=1).pack(fill="x", pady=(10, 0))
        choices("插入等待", [(f"{ms / 1000:g} 秒", "wait", {"ms": ms, "smart_wait": False})
                             for ms in (500, 1000, 2000, 5000)])
        if any(f["branch"] == "loop" for f in stack):
            choices("循环控制", [("跳过本轮", "loop_control", {"action": "continue"}),
                                 ("结束循环", "loop_control", {"action": "break"})])
        tk.Label(footer, text="插入后仅在回放时执行", bg=C_SUB, fg=C_MUTED, font=(UI_FONT, 8)).pack(side="left")
        if state["live_vars"]:
            suggest, action = "填入变量", lambda: open_data_var_popover(True)
        elif recent and recent[-1]["type"] == "mouse_click":
            suggest, action = "提取结果", open_extract_popover
        else:
            suggest, action = "添加条件", open_vision_popover
        CanvasPillButton(footer, text=suggest, icon="spark", command=action, bg=C_BLUE_TINT,
                         fg=C_BLUE_INK, parent_bg=C_SUB, radius=8).pack(side="right")
        resize()

    def toggle_pause():
        if state.get("save_failed"):
            return
        if state["modal_open"]:
            notice("请先关闭工具面板")
            return
        path = "resume" if state["paused"] else "pause"
        post_bg("/api/tools/recorder/" + path, cb=lambda st: state.update(paused=st["paused"]))

    def undo():
        if state["modal_open"]:
            notice("请先关闭工具面板")
            return
        post_bg("/api/tools/recorder/undo")

    CanvasPillButton(bar, text=tr("完成", "Finish"), icon="check", command=finish_recording, radius=15,
                     bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", bold=True).pack(side="right")
    pause_btn = CanvasPillButton(bar, text=tr("暂停", "Pause"), icon="pause", command=toggle_pause,
                                 fg=C_SEC, radius=15, padx=12)
    pause_btn.pack(side="right", padx=3)
    CanvasPillButton(bar, text=tr("撤销", "Undo"), icon="undo", command=undo, radius=8,
                     fg=C_SEC, padx=9).pack(side="right")

    def tool(kind, text, icon, command):
        style = dict(bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BG, bold=False)
        btn = CanvasPillButton(tools, text=text, icon=icon, command=lambda: open_tool(command),
                               icon_color=C_BLUE_INK, radius=11, padx=9, **style)
        btn.pack(side="left", expand=True)
        tab_buttons[kind] = (btn, style)
        return btn

    tool("steps", tr("步骤", "Steps"), "spark", open_steps)
    tk.Frame(tools, height=17, width=1, bg=C_BORDER).pack(side="left", padx=4)
    tool("extract", tr("提取", "Extract"), "extract", open_extract_popover)
    vars_btn = tool("vars", tr("变量", "Variables"), "pool", lambda: open_data_var_popover(bool(state["live_vars"])))
    tool("crop", tr("找图点击", "Image click"), "crop", quick_image_click)
    tool("loop_list", tr("循环", "Loop"), "loop", open_loop_list_popover)
    tool("vision", tr("条件", "Condition"), "eye", open_vision_popover)
    tool("mobile", tr("手机协助", "Phone"), "phone", open_mobile_popover)

    # Apply Win11 rounded shadow + true WS_EX_NOACTIVATE (never closes target popups!)
    root.update_idletasks()
    pill_h = outer.winfo_reqheight()
    w0 = outer.winfo_reqwidth()
    root.geometry(f"{w0}x{pill_h}+{max(12, (sw - w0) // 2)}+12")
    _apply_google_light_glass(root, alpha=0.96, no_activate=True)

    # Keep only one status request in flight.
    def poll_status():
        if state["stopping"]:
            return
        if not state["polling"]:
            state["polling"] = True

            def _fetch():
                try:
                    st = http.get_json("/api/tools/recorder/status?compact=true", timeout=2.5)
                    if not st.get("recording"):
                        state["stopping"] = True
                        root.after(0, root.quit)
                        return

                    def _apply():
                        if state["stopping"]:
                            return
                        if st.get("save_failed"):
                            count_lbl.config(text=f"待保存 · {st['step_count']} 步")
                            notice(tr("保存失败，点完成重试", "Save failed. Retry Finish."))
                            state["save_failed"] = True
                            return
                        p = bool(st.get("paused"))
                        state["paused"] = p
                        state["blink"] = not state["blink"]
                        cnt = int(st.get("step_count", 0))
                        last = str(st.get("last_step", "") or tr("请操作目标窗口", "Switch to target app"))
                        scope = st.get("active_scope")
                        sstack = st.get("scope_stack") or ([] if not scope else [scope])
                        lvars = st.get("live_vars") or {}
                        state["active_scope"] = scope
                        state["scope_stack"] = sstack
                        state["live_vars"] = lvars

                        count_lbl.config(text=status_text(p, cnt))
                        if not state["modal_open"] and time.monotonic() >= state.get("notice_until", 0):
                            step_lbl.config(text=last[:21 if ENGLISH else 14], fg=C_AMBER_INK if p else C_MUTED)

                        dot_canvas.delete("all")
                        if p:
                            dot_canvas.create_image(0, 0, anchor="nw", image=dot_imgs["paused"])
                        else:
                            dot_canvas.create_image(0, 0, anchor="nw", image=dot_imgs["rec_on" if state["blink"] else "rec_dim"])

                        want_icon = "play" if p else "pause"
                        if state["last_pause_icon"] != want_icon:
                            state["last_pause_icon"] = want_icon
                            pause_btn.configure_style(icon=want_icon, text=tr("继续", "Resume") if p else tr("暂停", "Pause"))

                        # Dynamic nested scope breadcrumb + exit-1-layer pill (redraw ONLY when changed!)
                        sdepth = len(sstack)
                        top_br = str(scope.get("branch", "")) if scope else ""
                        top_lbl = str(scope.get("label", ""))[:10] if scope else ""
                        bkey = f"{sdepth}:{top_br}:{top_lbl}" if sdepth > 0 else ""
                        if bkey != state["last_branch_key"]:
                            state["last_branch_key"] = bkey
                            if bkey:
                                exit_word = "退出本层" if sdepth > 1 else "退出"
                                if top_br == "loop":
                                    branch_pill.configure_style(
                                        text=f"L{sdepth}·{top_lbl or '循环'} {exit_word}",
                                        bg=C_GREEN_TINT,
                                        hover_bg="#DCFCE7",
                                        fg=C_GREEN_INK,
                                        border=C_GREEN_BORDER,
                                    )
                                else:
                                    is_else = top_br == "else"
                                    branch_pill.configure_style(
                                        text=f"L{sdepth}·{'否则' if is_else else '满足'} {exit_word}",
                                        bg=C_AMBER_TINT if is_else else C_BLUE_TINT,
                                        hover_bg="#FEF3C7" if is_else else "#DBEAFE",
                                        fg=C_AMBER_INK if is_else else C_BLUE_INK,
                                        border=C_AMBER_BORDER if is_else else C_BLUE_BORDER,
                                    )
                                if not branch_pill.canvas.winfo_ismapped():
                                    branch_pill.pack(side="left", after=left_box, padx=(4, 0))
                            elif branch_pill.canvas.winfo_ismapped():
                                branch_pill.pack_forget()

                        # Dynamic THEN <-> ELSE 1-click toggle pill when top frame is `condition_if`!
                        sw_key = top_br if top_br in ("then", "else") else ""
                        if sw_key != state["last_switch_key"]:
                            state["last_switch_key"] = sw_key
                            if sw_key:
                                switch_branch_pill.configure_style(
                                    text=("切满足" if sw_key == "else" else "切否则"),
                                    bg=C_BLUE_TINT if sw_key == "else" else C_AMBER_TINT,
                                    hover_bg="#DBEAFE" if sw_key == "else" else "#FEF3C7",
                                    fg=C_BLUE_INK if sw_key == "else" else C_AMBER_INK,
                                    border=C_BLUE_BORDER if sw_key == "else" else C_AMBER_BORDER,
                                )
                                if not switch_branch_pill.canvas.winfo_ismapped():
                                    anchor_w = branch_pill.canvas if branch_pill.canvas.winfo_ismapped() else left_box
                                    switch_branch_pill.pack(side="left", after=anchor_w, padx=(3, 0))
                            elif switch_branch_pill.canvas.winfo_ismapped():
                                switch_branch_pill.pack_forget()

                        # Dynamic extracted-vars pill (redraw ONLY when count changed!)
                        vcnt = len(lvars)
                        if vcnt != state["last_var_cnt"]:
                            state["last_var_cnt"] = vcnt
                            vars_btn.configure_style(text=tr("变量", "Variables") + (f" {vcnt}" if vcnt else ""))

                        root.update_idletasks()
                        nw = outer.winfo_reqwidth()
                        if nw != root.winfo_width():
                            nx = min(root.winfo_x(), max(0, sw - nw - 8))
                            root.geometry(f"{nw}x{pill_h}+{nx}+{max(0, root.winfo_y())}")
                            sync_drawer_pos()

                    root.after(0, _apply)
                except Exception:
                    pass
                finally:
                    state["polling"] = False

            threading.Thread(target=_fetch, daemon=True).start()
        if not state["stopping"]:
            state["poll_timer"] = root.after(450, poll_status)

    state["poll_timer"] = root.after(300, poll_status)
    try:
        root.mainloop()
    finally:
        state["stopping"] = True
        try:
            root.after_cancel(state["poll_timer"])
        except (tk.TclError, ValueError):
            pass
        http.close()
    try:
        root.destroy()
    except Exception:
        pass


# ============================================================================
# 3. Always-On-Top Floating Debug Toolbox (Anti-Aliased White Card)
# ============================================================================

def main_toolbox_light(api_base: str, initial_workflow_id: str = "") -> None:
    """Clean white anti-aliased floating debug & quick-record toolbox."""
    ensure_dpi_aware()
    import tkinter as tk

    root = tk.Tk()
    root.title("Runfold 悬浮工具")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=C_BG)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    tw, th = 316, 178
    root.geometry(f"{tw}x{th}+{sw - tw - 24}+{sh - th - 96}")

    outer = tk.Frame(root, bg=C_BG, highlightbackground=C_BORDER, highlightthickness=1)
    outer.pack(fill="both", expand=True)

    hdr = tk.Frame(outer, bg=C_SUB, padx=12, pady=8, cursor="fleur")
    hdr.pack(fill="x")
    drag = {"x": 0, "y": 0}
    hdr.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    hdr.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))

    tk.Label(hdr, text="Runfold 悬浮调试", fg=C_INK, bg=C_SUB, font=(UI_FONT, 9, "bold"), cursor="fleur").pack(side="left")
    CanvasPillButton(hdr, "", root.quit, icon="close", bg=C_SUB, hover_bg=C_HOVER, fg=C_SEC, parent_bg=C_SUB, height=22, radius=11, padx=4, min_width=22).pack(side="right")

    tk.Frame(outer, bg=C_BORDER, height=1).pack(fill="x")
    body = tk.Frame(outer, bg=C_BG, padx=12, pady=10)
    body.pack(fill="both", expand=True)

    st_lbl = tk.Label(body, text="状态：就绪", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8), anchor="w")
    st_lbl.pack(fill="x", pady=(0, 8))

    state = {"wf_id": initial_workflow_id, "run_id": "", "recording": False}

    http = _LocalHttp(api_base)

    def post_bg(path: str, payload: Optional[dict] = None):
        def _go():
            try:
                http.post_json(path, payload or {}, timeout=4.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    row1 = tk.Frame(body, bg=C_BG)
    row1.pack(fill="x", pady=(0, 6))

    CanvasPillButton(
        row1,
        "运行流程",
        icon="play",
        command=lambda: state["wf_id"] and post_bg(f"/api/workflows/{state['wf_id']}/run", {}),
        bg=C_BLUE,
        hover_bg=C_BLUE_HOVER,
        fg="#FFFFFF",
        height=30,
        radius=15,
        padx=14,
        bold=True,
    ).pack(side="left", padx=(0, 6))

    CanvasPillButton(
        row1,
        "急停 F12",
        icon="stop",
        command=lambda: post_bg("/api/runs/stop-all"),
        bg=C_RED_TINT,
        hover_bg="#FEE2E2",
        fg=C_RED_INK,
        border=C_RED_BORDER,
        height=30,
        radius=15,
        padx=12,
        bold=True,
    ).pack(side="left")

    row2 = tk.Frame(body, bg=C_BG)
    row2.pack(fill="x")

    rec_btn = CanvasPillButton(
        row2,
        "开始录制",
        command=lambda: post_bg(
            "/api/tools/recorder/stop" if state["recording"] else "/api/tools/recorder/start",
            {} if state["recording"] else {"target_workflow_id": state["wf_id"], "show_pill": True},
        ),
        bg=C_SUB,
        hover_bg=C_MUTED_BG,
        fg=C_INK,
        border=C_BORDER,
        height=28,
        radius=14,
        padx=12,
    )
    rec_btn.pack(side="left", padx=(0, 6))

    CanvasPillButton(
        row2,
        "单步",
        command=lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/step-over"),
        bg=C_SUB,
        hover_bg=C_MUTED_BG,
        fg=C_SEC,
        border=C_BORDER,
        height=28,
        radius=14,
        padx=12,
    ).pack(side="left")

    _apply_google_light_glass(root, alpha=0.97, no_activate=True)

    def poll():
        def _f():
            try:
                ws = http.get_json("/api/tools/widget-state", timeout=2.5)
                wfs = ws.get("workflows") or []
                if not state["wf_id"] and wfs:
                    state["wf_id"] = wfs[0]["id"]
                runs = ws.get("active_runs") or []
                rec = ws.get("recorder") or {}
                state["run_id"] = runs[0]["run_id"] if runs else ""
                state["recording"] = bool(rec.get("recording"))

                def _u():
                    if runs:
                        st_lbl.config(text=f"执行中：{runs[0].get('current_step_name', '')[:20]}", fg=C_BLUE_INK)
                    elif state["recording"]:
                        st_lbl.config(text=f"录制中：{rec.get('step_count', 0)} 步", fg=C_RED_INK)
                    else:
                        st_lbl.config(text="状态：就绪 · 随时运行或录制", fg=C_SEC)
                    rec_btn.configure_style(text="完成录制" if state["recording"] else "开始录制")

                root.after(0, _u)
            except Exception:
                pass

        threading.Thread(target=_f, daemon=True).start()
        root.after(650, poll)

    root.after(200, poll)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
