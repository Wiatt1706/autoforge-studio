"""
AutoForge Studio — Modern Anti-Aliased Canvas Floating UI (Zero Retro Win32 Widgets)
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
    5. 手机协助 : Send cropped region live to Mobile Companion App and write back.
"""
from __future__ import annotations

import ctypes
import json
import re
import sys
import threading
import time
from typing import Any, Callable, Optional

from PIL import Image, ImageDraw, ImageTk

from app.core.input_engine import ensure_dpi_aware

# ---- shadcn Daylight + Google Workspace Palette ----
C_BG = "#FFFFFF"
C_SUB = "#FAFAFA"
C_MUTED_BG = "#F4F4F5"
C_HOVER = "#E4E4E7"
C_BORDER = "#E4E4E7"
C_BORDER_STRONG = "#D4D4D8"

C_INK = "#18181B"
C_SEC = "#52525B"
C_MUTED = "#71717A"

C_BLUE = "#1A73E8"
C_BLUE_HOVER = "#1557B0"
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

UI_FONT = "Microsoft YaHei UI"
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
    """Clean shadcn-style rounded text input (no ugly Win32 sunken border!)."""

    def __init__(
        self,
        parent: Any,
        initial: str = "",
        mono: bool = False,
        parent_bg: str = C_BG,
    ) -> None:
        import tkinter as tk

        self.var = tk.StringVar(value=initial)
        self.frame = tk.Frame(parent, bg=C_BG, highlightbackground=C_BORDER, highlightcolor=C_BLUE, highlightthickness=1)
        self.entry = tk.Entry(
            self.frame,
            textvariable=self.var,
            bg=C_BG,
            fg=C_INK,
            insertbackground=C_BLUE,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(MONO_FONT if mono else UI_FONT, 9),
        )
        self.entry.pack(fill="x", padx=9, pady=6)

    def get(self) -> str:
        return self.var.get()

    def set(self, val: str) -> None:
        self.var.set(val)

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
    win.title("AutoForge 区域框选")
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
    canvas.create_rectangle(bx, 18, bx + banner_w, 54, fill="#18181B", outline="#3B82F6", width=1)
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
    win.title("AutoForge 屏幕拾取")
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
    canvas.create_rectangle(bx, 18, bx + banner_w, 54, fill="#18181B", outline="#10B981", width=1)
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


def main_hud_light(workflow_name: str, api_base: str, run_id: str) -> None:
    """
    Sleek Top-Center Floating Debug & Execution Pill:
    - Live step progress tracking ("第 3/12 步 · 点击提交按钮") + elapsed timer
    - Instant visual highlight when Human Intervention pauses execution
    - 1-click 「接管续录」 to seamlessly take over & continue recording from the paused step!
    """
    ensure_dpi_aware()
    import tkinter as tk

    root = tk.Tk()
    root.title("AutoForge 运行中")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=C_BG)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    pill_h = 52
    root.geometry(f"+{max(12, (sw - 780) // 2)}+12")

    outer = tk.Frame(root, bg=C_BG, highlightbackground=C_BORDER_STRONG, highlightthickness=1)
    outer.pack(fill="both", expand=True)

    bar = tk.Frame(outer, bg=C_BG, padx=12, pady=9)
    bar.pack(fill="both", expand=True)

    drag_pos = {"x": 0, "y": 0}

    def _sdrag(e):
        drag_pos.update(x=e.x, y=e.y)

    def _ddrag(e):
        nx, ny, snapped = _snap_window_coords(
            root.winfo_x() + e.x - drag_pos["x"],
            root.winfo_y() + e.y - drag_pos["y"],
            root.winfo_width(),
            root.winfo_height(),
            sw,
            sh,
        )
        outer.config(highlightbackground=C_BLUE if snapped else C_BORDER_STRONG)
        root.geometry(f"+{nx}+{ny}")

    def _edrag(_e):
        outer.config(highlightbackground=C_BORDER_STRONG)

    left = tk.Frame(bar, bg=C_BG, cursor="fleur")
    left.pack(side="left")
    for w_drag in (left,):
        w_drag.bind("<Button-1>", _sdrag)
        w_drag.bind("<B1-Motion>", _ddrag)
        w_drag.bind("<ButtonRelease-1>", _edrag)

    dot_lbl = tk.Label(left, text="●", fg=C_BLUE, bg=C_BG, font=("Segoe UI", 10, "bold"), cursor="fleur")
    dot_lbl.pack(side="left", padx=(0, 5))
    dot_lbl.bind("<Button-1>", _sdrag)
    dot_lbl.bind("<B1-Motion>", _ddrag)
    dot_lbl.bind("<ButtonRelease-1>", _edrag)

    prog_lbl = tk.Label(left, text="准备", fg=C_BLUE_INK, bg=C_BLUE_TINT, font=(MONO_FONT, 8, "bold"), padx=6, pady=2, cursor="fleur")
    prog_lbl.pack(side="left", padx=(0, 7))
    prog_lbl.bind("<Button-1>", _sdrag)
    prog_lbl.bind("<B1-Motion>", _ddrag)
    prog_lbl.bind("<ButtonRelease-1>", _edrag)

    step_lbl = tk.Label(left, text=f"{workflow_name[:18]} · 准备启动...", fg=C_INK, bg=C_BG, font=(UI_FONT, 9, "bold"), width=24, anchor="w", cursor="fleur")
    step_lbl.pack(side="left")
    step_lbl.bind("<Button-1>", _sdrag)
    step_lbl.bind("<B1-Motion>", _ddrag)
    step_lbl.bind("<ButtonRelease-1>", _edrag)

    timer_lbl = tk.Label(left, text="0.0s", fg=C_MUTED, bg=C_BG, font=(MONO_FONT, 8), padx=6, cursor="fleur")
    timer_lbl.pack(side="left")
    timer_lbl.bind("<Button-1>", _sdrag)
    timer_lbl.bind("<B1-Motion>", _ddrag)
    timer_lbl.bind("<ButtonRelease-1>", _edrag)

    tk.Frame(bar, bg=C_BORDER, width=1, height=22).pack(side="left", padx=7)

    state = {"paused": False, "reason": "running", "start": time.time()}
    http = _LocalHttp(api_base)

    def post_action(action: str, close_after: bool = False):
        def _go():
            try:
                http.post_json(f"/api/runs/{run_id}/{action}", timeout=4.0)
            except Exception:
                pass
            if close_after:
                try:
                    root.after(0, root.quit)
                except Exception:
                    pass
        threading.Thread(target=_go, daemon=True).start()

    pause_btn = CanvasPillButton(
        bar,
        "暂停",
        lambda: post_action("resume" if state["paused"] else "pause"),
        icon="pause",
        fg=C_INK,
        bg=C_SUB,
        hover_bg=C_MUTED_BG,
        border=C_BORDER,
        height=30,
        radius=15,
        padx=10,
    )
    pause_btn.pack(side="left", padx=(0, 5))

    CanvasPillButton(
        bar,
        "单步",
        lambda: post_action("step-over"),
        fg=C_BLUE_INK,
        bg=C_BLUE_TINT,
        hover_bg="#DBEAFE",
        border=C_BLUE_BORDER,
        height=30,
        radius=15,
        padx=9,
    ).pack(side="left", padx=(0, 5))

    takeover_btn = CanvasPillButton(
        bar,
        "接管续录",
        lambda: post_action("takeover-record", close_after=True),
        icon="spark",
        fg=C_INK,
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        border=C_BORDER,
        height=30,
        radius=15,
        padx=10,
        bold=True,
    )
    takeover_btn.pack(side="left", padx=(0, 5))

    CanvasPillButton(
        bar,
        "主窗",
        lambda: post_action("restore-studio"),
        fg=C_SEC,
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        border=C_BORDER,
        height=30,
        radius=15,
        padx=9,
    ).pack(side="left", padx=(0, 5))

    CanvasPillButton(
        bar,
        "停止",
        lambda: post_action("stop"),
        icon="stop",
        fg=C_RED_INK,
        bg=C_RED_TINT,
        hover_bg="#FEE2E2",
        border=C_RED_BORDER,
        height=30,
        radius=15,
        padx=10,
        bold=True,
    ).pack(side="left")

    root.update_idletasks()
    w0 = outer.winfo_reqwidth()
    root.geometry(f"{w0}x{pill_h}+{max(12, (sw - w0) // 2)}+12")
    _apply_google_light_glass(root, alpha=0.98, no_activate=True)

    def tick_timer():
        timer_lbl.config(text=f"{time.time() - state['start']:.1f}s")
        root.after(250, tick_timer)

    def read_stdin():
        for raw in sys.stdin:
            line = raw.strip()
            if line == "__CLOSE__":
                http.close()
                root.after(0, root.quit)
                return
            try:
                msg = json.loads(line)
                t = str(msg.get("step") or msg.get("text") or "")
                prog = str(msg.get("progress") or "")
                p = bool(msg.get("paused", False))
                reason = str(msg.get("reason") or ("manual" if p else "running"))
                state["paused"] = p
                state["reason"] = reason

                def _apply(tt=t, pr=prog, pp=p, rsn=reason):
                    step_lbl.config(text=tt[:28] if tt else workflow_name[:22])
                    if pr:
                        prog_lbl.config(text=f"第 {pr} 步")
                    if rsn == "error":
                        dot_lbl.config(fg=C_RED)
                        prog_lbl.config(fg=C_RED_INK, bg=C_RED_TINT)
                        outer.config(highlightbackground=C_RED_BORDER)
                    elif pp:
                        dot_lbl.config(fg=C_AMBER_INK)
                        prog_lbl.config(fg=C_AMBER_INK, bg=C_AMBER_TINT)
                        outer.config(highlightbackground=C_AMBER_BORDER)
                    else:
                        dot_lbl.config(fg=C_BLUE)
                        prog_lbl.config(fg=C_BLUE_INK, bg=C_BLUE_TINT)
                        outer.config(highlightbackground=C_BORDER_STRONG)
                    pause_btn.configure_style(
                        text="继续" if pp else "暂停",
                        icon="play" if pp else "pause",
                        bg=C_GREEN_TINT if pp else C_SUB,
                        hover_bg="#DCFCE7" if pp else C_MUTED_BG,
                        fg=C_GREEN_INK if pp else C_INK,
                        border=C_GREEN_BORDER if pp else C_BORDER,
                    )
                    # Highlight 「接管续录」 prominently whenever human intervenes or execution pauses!
                    if pp:
                        takeover_btn.configure_style(
                            text="接管续录",
                            bg=C_BLUE,
                            hover_bg=C_BLUE_HOVER,
                            fg="#FFFFFF",
                            border=C_BLUE,
                        )
                    else:
                        takeover_btn.configure_style(
                            text="接管续录",
                            bg=C_BG,
                            hover_bg=C_MUTED_BG,
                            fg=C_INK,
                            border=C_BORDER,
                        )
                    root.update_idletasks()
                    nw = outer.winfo_reqwidth()
                    if abs(nw - root.winfo_width()) > 8:
                        root.geometry(f"{nw}x{pill_h}")

                root.after(0, _apply)
            except Exception:
                pass

    threading.Thread(target=read_stdin, daemon=True).start()
    root.after(250, tick_timer)
    root.mainloop()
    http.close()
    try:
        root.destroy()
    except Exception:
        pass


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

    root = tk.Tk()
    root.title("AutoForge 录制悬浮条")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=C_BG)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    pill_h = 52
    # Width adapts dynamically as pills appear/update
    root.geometry(f"+{max(12, (sw - 860) // 2)}+12")

    outer = tk.Frame(root, bg=C_BG, highlightbackground=C_BORDER, highlightthickness=1)
    outer.pack(fill="both", expand=True)

    bar = tk.Frame(outer, bg=C_BG, padx=10, pady=9)
    bar.pack(fill="both", expand=True)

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

    count_lbl = tk.Label(left_box, text="0 步", fg=C_INK, bg=C_BG, font=(UI_FONT, 9, "bold"), cursor="fleur")
    count_lbl.pack(side="left", padx=(0, 6))
    count_lbl.bind("<Button-1>", start_drag)
    count_lbl.bind("<B1-Motion>", do_drag)
    count_lbl.bind("<ButtonRelease-1>", end_drag)

    step_lbl = tk.Label(left_box, text="请操作目标窗口", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), width=15, anchor="w", cursor="fleur")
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
        "last_var_cnt": 0,
        "active_scope": None,
        "live_vars": {},
        "extract_seq": 0,
    }

    def post_bg(path: str, payload: Optional[dict] = None, cb: Any = None, timeout: float = 15.0):
        def _go():
            res = None
            try:
                res = http.post_json(path, payload or {}, timeout=timeout)
            except Exception:
                pass
            if cb and not state["stopping"]:
                try:
                    root.after(0, lambda: cb(res))
                except Exception:
                    pass
        threading.Thread(target=_go, daemon=True).start()

    def pause_for_modal(sync: bool = False):
        state["modal_open"] = True
        if sync:
            try:
                http.post_json("/api/tools/recorder/pause", timeout=2.0)
            except Exception:
                pass
        else:
            post_bg("/api/tools/recorder/pause", timeout=3.0)

    def resume_after_modal():
        state["modal_open"] = False
        if not state["stopping"]:
            post_bg("/api/tools/recorder/resume", timeout=3.0)

    def finish_recording():
        if state["stopping"]:
            return
        state["stopping"] = True
        close_active_drawer(resume=False)
        try:
            root.withdraw()
        except Exception:
            pass

        def _stop():
            try:
                http.post_json("/api/tools/recorder/stop", timeout=5.0)
            except Exception:
                pass
            finally:
                http.close()
                try:
                    root.after(0, root.quit)
                except Exception:
                    pass

        threading.Thread(target=_stop, daemon=True).start()

    def exit_branch():
        post_bg("/api/tools/recorder/scope", {"branch": "main"}, lambda _r: step_lbl.config(text="已退回主流程", fg=C_GREEN_INK))

    # Dynamic branch exit pill (shown ONLY when inside THEN / ELSE branch!)
    branch_pill = CanvasPillButton(
        bar,
        text="正常分支 · 退出",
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

    # Dynamic live-extracted result quick badge (appears when >= 1 variable extracted!)
    def open_quick_vars():
        open_data_var_popover(prefer_extracted=True)

    var_quick_pill = CanvasPillButton(
        bar,
        text="已提 1 项",
        command=open_quick_vars,
        icon="spark",
        bg=C_BLUE_TINT,
        hover_bg="#DBEAFE",
        fg=C_BLUE_INK,
        border=C_BLUE_BORDER,
        height=28,
        radius=14,
        padx=9,
        bold=True,
    )

    def _sep():
        tk.Frame(bar, bg=C_BORDER, width=1, height=22).pack(side="left", padx=7)

    _sep()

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
        already_paused = state["modal_open"]
        close_active_drawer(resume=False)
        if not already_paused:
            pause_for_modal()

        dlg = tk.Toplevel(root)
        dlg.title(f"AutoForge 调试面板 · {title}")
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
        hdr = tk.Frame(card, bg=C_SUB, padx=16, pady=10)
        hdr.pack(fill="x")

        tcol = tk.Frame(hdr, bg=C_SUB)
        tcol.pack(side="left", fill="x", expand=True)
        tk.Label(tcol, text=title, fg=C_INK, bg=C_SUB, font=(UI_FONT, 9, "bold"), anchor="w").pack(fill="x")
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
            "提取操作结果并复用",
            "抓下当前屏幕/网页返回的数据存为变量，接下来按 Ctrl+V 或点变量胶囊即可动态填入",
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
        tk.Label(body, text="1. 选择怎么抓取当前结果（点一下立刻抓取预览）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 6))
        cards_row = tk.Frame(body, bg=C_BG)
        cards_row.pack(fill="x", pady=(0, 10))

        preview_status = tk.Label(body, text="点击上方任一方式，立即抓取并预览结果", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w")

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
                    preview_val_lbl.config(text="（已执行抓取，但内容为空，可重新框选或调整清洗规则）", fg=C_AMBER_INK, bg=C_AMBER_TINT)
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
                    st = http.get_json("/api/tools/web/cdp-status?cdp_url=http://127.0.0.1:9222", timeout=1.5)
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
                        preview_status.config(text="✓ 已读取剪贴板内容，可存入变量供后续使用", fg=C_GREEN_INK),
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
            text="框选屏幕识字（通用推荐）",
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
        tk.Label(body, text="2. 数据清洗（自动去掉多余空格或只留编号/数字）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 5))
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
    # TOOL 2: Instant (<40ms) 1-Click Seamless `找图点` (In-Process Cropper + Live Click!)
    # ========================================================================
    def quick_image_click():
        close_active_drawer(resume=False)
        pause_for_modal(sync=True)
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
    # TOOL 3: 视觉巡检 + 分支录制 / 找字点
    # ========================================================================
    def open_vision_popover():
        if active_drawer["kind"] == "vision":
            close_active_drawer(resume=True)
            return
        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "vision",
            "视觉巡检与找字点击",
            "自动识字判断异常并唤起手机决策；支持指定接下来录进哪条逻辑分支",
            width=520,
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

        mode_state = {"tab": "patrol", "region": None}
        tab_patrol = tk.Frame(body, bg=C_BG)
        tab_ocr = tk.Frame(body, bg=C_BG)

        def switch_tab(t: str):
            mode_state["tab"] = t
            tab_patrol.pack_forget()
            tab_ocr.pack_forget()
            (tab_patrol if t == "patrol" else tab_ocr).pack(fill="x", pady=(8, 0))
            finalize_size()

        CanvasSegmentControl(
            body,
            options=[("patrol", "异常巡检 + 手机决策"), ("ocr_click", "屏幕找字并立刻点击")],
            initial="patrol",
            on_change=switch_tab,
        ).pack(anchor="w")

        # --- Tab 1: Patrol ---
        rg_row = tk.Frame(tab_patrol, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=7)
        rg_row.pack(fill="x", pady=(4, 8))
        rg_lbl = tk.Label(rg_row, text="巡检范围：全屏（推荐点右侧框选重点区域）", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
        rg_lbl.pack(side="left", fill="x", expand=True)

        def pick_patrol_region():
            dlg.withdraw()
            root.withdraw()

            def _on_c(r: dict[str, Any]):
                root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                    dlg.lift()
                if not r.get("cancelled") and r.get("region"):
                    mode_state["region"] = r["region"]
                    rg = r["region"]
                    if dlg.winfo_exists():
                        rg_lbl.config(text=f"✓ 已框选 ({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg=C_GREEN_INK)

            _open_inline_cropper(root, _on_c)

        CanvasPillButton(rg_row, "框选区域", pick_patrol_region, icon="crop", bg=C_BG, hover_bg=C_MUTED_BG, fg=C_BLUE_INK, border=C_BLUE_BORDER, parent_bg=C_SUB, height=26, radius=8, padx=9).pack(side="right")

        tk.Label(tab_patrol, text="触发异常的关键词（逗号分隔，命中任意词即推送手机）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(2, 4))
        kw_in = RoundedInput(tab_patrol, initial="错误, 报错, 失败, 超时, 验证码, 异常")
        kw_in.pack(fill="x", pady=(0, 8))

        tk.Label(tab_patrol, text="插入巡检判断后，接下来录制的步骤放到哪条分支？", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(2, 5))
        branch_seg = CanvasSegmentControl(
            tab_patrol,
            options=[
                ("else", "录进正常分支 (推荐)"),
                ("then", "录进异常分支"),
                ("main", "继续录主流程"),
            ],
            initial="else",
        )
        branch_seg.pack(anchor="w", pady=(0, 4))

        # --- Tab 2: OCR Click ---
        tk.Label(tab_ocr, text="要查找并点击的屏幕文字（如：确认、下一步、提交）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(4, 4))
        ocr_in = RoundedInput(tab_ocr, initial="")
        ocr_in.pack(fill="x", pady=(0, 8))
        ocr_live_toggle = CanvasToggleSwitch(tab_ocr, "插入后立即识别并点击它，无缝进入下一步", initial=True)
        ocr_live_toggle.pack(fill="x", pady=(0, 4))

        tab_patrol.pack(fill="x", pady=(8, 0))

        def on_confirm():
            if mode_state["tab"] == "patrol":
                kws = [k.strip() for k in kw_in.get().replace("，", ",").split(",") if k.strip()] or ["错误", "失败", "验证码"]
                expr = f"any(k in str(vars.get('screen_text', '')) for k in {kws!r})"
                steps = [
                    {
                        "name": "视觉巡检识字 → {{screen_text}}",
                        "type": "ocr_read",
                        "params": {"region": mode_state["region"], "window_title": "", "save_to": "screen_text", "clean_mode": "trim"},
                    },
                    {
                        "name": f"异常检测（命中 {', '.join(kws[:3])}）",
                        "type": "condition_if",
                        "params": {"expression": expr},
                        "children": [
                            {
                                "name": "异常推送手机决策",
                                "type": "human_approval",
                                "params": {
                                    "title": "巡检发现界面异常，请决策",
                                    "prompt": "识别内容：{{screen_text}}",
                                    "approval_type": "confirm",
                                    "capture_mode": "region" if mode_state["region"] else "full_screen",
                                    "region": mode_state["region"],
                                    "save_to": "patrol_decision",
                                    "on_reject": "fail",
                                },
                            }
                        ],
                        "else_children": [],
                    },
                ]
                br = branch_seg.get()
                close_me(resume=False)
                post_bg(
                    "/api/tools/recorder/insert-step",
                    {
                        "steps": steps,
                        "enter_branch": "" if br == "main" else br,
                        "branch_label": "正常分支" if br == "else" else ("异常分支" if br == "then" else ""),
                    },
                    lambda _r: resume_after_modal(),
                )
            else:
                q = ocr_in.get().strip()
                if not q:
                    return
                step = {
                    "name": f"找字点击「{q[:14]}」",
                    "type": "ocr_click",
                    "params": {"query": q, "timeout_sec": 8, "exact": False},
                }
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

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        CanvasPillButton(footer, "插入并继续录", on_confirm, icon="check", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
        finalize_size()

    # ========================================================================
    # TOOL 4: 用变量 / 数据池填入 (Live Extracted Vars + Pools + Secrets)
    # ========================================================================
    def open_data_var_popover(prefer_extracted: bool = False):
        if active_drawer["kind"] == "vars":
            close_active_drawer(resume=True)
            return
        dlg, body, footer, close_holder, finalize_size = create_popover_sheet(
            "vars",
            "使用提取结果 / 数据池 / 变量",
            "点选任意已提取变量或数据池，立刻把真实值填入当前焦点框并生成动态步骤",
            width=510,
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

        list_box = tk.Frame(body, bg=C_BG)
        list_box.pack(fill="x", pady=(0, 8))
        loading_lbl = tk.Label(list_box, text="正在读取已提取变量与数据池...", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8))
        loading_lbl.pack(anchor="w")

        enter_toggle = CanvasToggleSwitch(body, "填入后自动按回车 (Enter)", initial=False)
        enter_toggle.pack(fill="x", pady=(4, 2))
        clear_toggle = CanvasToggleSwitch(body, "填入前先清空输入框 (Ctrl+A)", initial=False)
        clear_toggle.pack(fill="x", pady=(2, 2))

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

        def _pack_wrapped(container: Any, specs: list[tuple[str, str, Callable[[], Any], str, str, str, str, int, int, bool]]):
            """Wrap pill buttons cleanly across multiple rows so nothing clips off-screen."""
            row_f = tk.Frame(container, bg=C_BG)
            row_f.pack(fill="x", pady=2)
            cur_w = 0
            max_w = 456
            for text, icon, cmd, bg_c, hbg_c, fg_c, bd_c, h_px, rad, is_bold in specs:
                btn = CanvasPillButton(
                    row_f, text=text, icon=icon, command=cmd,
                    bg=bg_c, hover_bg=hbg_c, fg=fg_c, border=bd_c,
                    height=h_px, radius=rad, padx=9, bold=is_bold,
                )
                if cur_w > 0 and cur_w + btn._w + 6 > max_w:
                    btn.canvas.destroy()
                    row_f = tk.Frame(container, bg=C_BG)
                    row_f.pack(fill="x", pady=2)
                    cur_w = 0
                    btn = CanvasPillButton(
                        row_f, text=text, icon=icon, command=cmd,
                        bg=bg_c, hover_bg=hbg_c, fg=fg_c, border=bd_c,
                        height=h_px, radius=rad, padx=9, bold=is_bold,
                    )
                btn.pack(side="left", padx=(0, 6))
                cur_w += btn._w + 6

        def _fetch():
            err_msg = ""
            try:
                cd = http.get_json("/api/tools/recorder/context-data", timeout=5.0)
            except Exception as exc:
                err_msg = str(exc)
                cd = {"pools": [], "variables": [], "live_vars": {}, "preview_values": {}}

            def _render():
                if not dlg.winfo_exists():
                    return
                try:
                    loading_lbl.destroy()
                except Exception:
                    pass
                if err_msg:
                    tk.Label(list_box, text=f"读取失败（{err_msg[:50]}），请关闭后重试", fg=C_RED_INK, bg=C_BG, font=(UI_FONT, 8)).pack(anchor="w", pady=6)
                    finalize_size()
                    return

                lvars = cd.get("live_vars") or {}
                pools = cd.get("pools") or []
                gvars = cd.get("variables") or []
                previews = cd.get("preview_values") or {}

                # 1. Extracted Live Results (Hero section!)
                if lvars:
                    tk.Label(list_box, text="本次录制已提取的结果（点一下立刻填入）", fg=C_BLUE_INK, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
                    specs = []
                    for k, v in list(lvars.items())[:8]:
                        short_v = str(v).replace("\n", " ")[:18]
                        specs.append((f"{{{{{k}}}}} = {short_v}", "spark", lambda kk=k, vv=str(v): inject_var_now(f"{{{{{kk}}}}}", vv, f"{{{{{kk}}}}}"), C_BLUE_TINT, "#DBEAFE", C_BLUE_INK, C_BLUE_BORDER, 29, 9, True))
                    _pack_wrapped(list_box, specs)

                # 2. Data Pools
                if pools:
                    tk.Label(list_box, text="动态数据池（取下一条并填入）", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(6, 3))
                    pspecs = []
                    for pl in pools[:6]:
                        pname = pl["name"]
                        sample = pl.get("sample_value")
                        fields = pl.get("fields") or []
                        if fields and isinstance(sample, dict):
                            for f in fields[:3]:
                                sval = str(sample.get(f, ""))
                                pop_step = {"name": f"从数据池「{pname}」取一条", "type": "pool_pop", "params": {"pool_name": pname, "save_to": "pool_item", "on_empty": "skip_remaining"}}
                                pspecs.append((f"{pname}.{f}", "pool", lambda ps=pop_step, ff=f, sv=sval: inject_var_now(f"{{{{pool_item.{ff}}}}}", sv, f"pool_item.{ff}", [ps]), C_GREEN_TINT, "#DCFCE7", C_GREEN_INK, C_GREEN_BORDER, 27, 8, False))
                        else:
                            sval = str(sample or "")
                            pop_step = {"name": f"从数据池「{pname}」取一条", "type": "pool_pop", "params": {"pool_name": pname, "save_to": "pool_item", "on_empty": "skip_remaining"}}
                            pspecs.append((f"{pname} (余{pl.get('available_count', 0)})", "pool", lambda ps=pop_step, pn=pname, sv=sval: inject_var_now("{{pool_item}}", sv, pn, [ps]), C_GREEN_TINT, "#DCFCE7", C_GREEN_INK, C_GREEN_BORDER, 27, 8, False))
                    _pack_wrapped(list_box, pspecs)

                # 3. Global Variables / Secrets
                if gvars:
                    tk.Label(list_box, text="全局变量与加密凭据", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(6, 3))
                    vspecs = []
                    for gv in gvars[:8]:
                        k = gv["key"]
                        is_sec = bool(gv.get("is_secret"))
                        expr = f"{{{{secret.{k}}}}}" if is_sec else f"{{{{{k}}}}}"
                        val = str(previews.get(f"secret.{k}" if is_sec else k, ""))
                        vspecs.append((f"{'密钥 ' if is_sec else ''}{k}", "", lambda e=expr, v=val, kk=k: inject_var_now(e, v, kk), C_SUB, C_MUTED_BG, C_INK, C_BORDER, 26, 8, False))
                    _pack_wrapped(list_box, vspecs)

                if not lvars and not pools and not gvars:
                    tk.Label(list_box, text="暂无已提取结果或数据池：可先点悬浮条「提取结果」抓取屏幕数据！", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8)).pack(anchor="w", pady=8)

                finalize_size()

            root.after(0, _render)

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
            "远程手机协助 / 验证码回填",
            "截取屏幕区域发到手机伴侣端，手机回复后自动填入当前输入框并继续录",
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
        rg_lbl = tk.Label(rg_row, text="截图范围：全屏（推荐点右侧框选验证码区域）", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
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

        status_lbl = tk.Label(body, text="点击右下角「发手机并等待」后，手机端将立刻弹出截图卡片", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w")
        status_lbl.pack(fill="x")

        def send_live():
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
                            resume_after_modal()
                    root.after(0, _finish)
                except Exception:
                    root.after(0, lambda: close_me(resume=True))

            threading.Thread(target=_go, daemon=True).start()

        CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
        CanvasPillButton(footer, "发手机并等待回填", send_live, icon="phone", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
        finalize_size()

    # ---- Assemble the 5 First-Class Anti-Aliased Tool Tabs on the Bar ----
    extract_btn = CanvasPillButton(
        bar,
        text="提取结果",
        icon="extract",
        command=open_extract_popover,
        bg=C_CYAN_TINT,
        hover_bg="#CFFAFE",
        fg=C_CYAN_INK,
        border=C_CYAN_BORDER,
        height=32,
        radius=16,
        padx=11,
        bold=True,
    )
    extract_btn.pack(side="left", padx=(0, 5))
    tab_buttons["extract"] = (extract_btn, {"bg": C_CYAN_TINT, "hover_bg": "#CFFAFE", "fg": C_CYAN_INK, "border": C_CYAN_BORDER, "bold": True})

    CanvasPillButton(
        bar,
        text="找图点",
        icon="crop",
        command=quick_image_click,
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_INK,
        icon_color=C_AMBER_INK,
        border=C_BORDER,
        height=32,
        radius=16,
        padx=10,
    ).pack(side="left", padx=(0, 5))

    vision_btn = CanvasPillButton(
        bar,
        text="视觉巡检",
        icon="eye",
        command=open_vision_popover,
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_INK,
        icon_color=C_BLUE,
        border=C_BORDER,
        height=32,
        radius=16,
        padx=10,
    )
    vision_btn.pack(side="left", padx=(0, 5))
    tab_buttons["vision"] = (vision_btn, {"bg": C_BG, "hover_bg": C_MUTED_BG, "fg": C_INK, "border": C_BORDER, "bold": False})

    vars_btn = CanvasPillButton(
        bar,
        text="用变量",
        icon="pool",
        command=lambda: open_data_var_popover(False),
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_INK,
        icon_color=C_GREEN_INK,
        border=C_BORDER,
        height=32,
        radius=16,
        padx=10,
    )
    vars_btn.pack(side="left", padx=(0, 5))
    tab_buttons["vars"] = (vars_btn, {"bg": C_BG, "hover_bg": C_MUTED_BG, "fg": C_INK, "border": C_BORDER, "bold": False})

    mobile_btn = CanvasPillButton(
        bar,
        text="手机协助",
        icon="phone",
        command=open_mobile_popover,
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_INK,
        icon_color=C_VIOLET_INK,
        border=C_BORDER,
        height=32,
        radius=16,
        padx=10,
    )
    mobile_btn.pack(side="left")
    tab_buttons["mobile"] = (mobile_btn, {"bg": C_BG, "hover_bg": C_MUTED_BG, "fg": C_INK, "border": C_BORDER, "bold": False})

    _sep()

    # Right playback controls: Undo, Pause/Resume, Done!
    CanvasPillButton(
        bar,
        text="",
        icon="undo",
        command=lambda: post_bg("/api/tools/recorder/undo"),
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_SEC,
        height=32,
        radius=16,
        padx=7,
        min_width=32,
    ).pack(side="left", padx=(0, 4))

    pause_btn = CanvasPillButton(
        bar,
        text="",
        icon="pause",
        command=lambda: post_bg("/api/tools/recorder/resume" if state["paused"] else "/api/tools/recorder/pause"),
        bg=C_BG,
        hover_bg=C_MUTED_BG,
        fg=C_SEC,
        height=32,
        radius=16,
        padx=7,
        min_width=32,
    )
    pause_btn.pack(side="left", padx=(0, 6))

    CanvasPillButton(
        bar,
        text="完成 ESC",
        icon="check",
        command=finish_recording,
        bg=C_BLUE,
        hover_bg=C_BLUE_HOVER,
        fg="#FFFFFF",
        height=32,
        radius=16,
        padx=12,
        bold=True,
    ).pack(side="left")

    # Apply Win11 rounded shadow + true WS_EX_NOACTIVATE (never closes target popups!)
    root.update_idletasks()
    w0 = outer.winfo_reqwidth()
    root.geometry(f"{w0}x{pill_h}+{max(12, (sw - w0) // 2)}+12")
    _apply_google_light_glass(root, alpha=0.98, no_activate=True)

    # Single-flight ultra-fast (1ms!) background status polling
    def poll_status():
        if state["stopping"]:
            return
        if not state["polling"]:
            state["polling"] = True

            def _fetch():
                try:
                    st = http.get_json("/api/tools/recorder/status", timeout=2.5)
                    if not st.get("recording"):
                        state["stopping"] = True
                        root.after(0, root.quit)
                        return

                    def _apply():
                        if state["stopping"]:
                            return
                        p = bool(st.get("paused"))
                        state["paused"] = p
                        state["blink"] = not state["blink"]
                        cnt = int(st.get("step_count", 0))
                        last = str(st.get("last_step", "") or "请操作目标窗口")
                        scope = st.get("active_scope")
                        lvars = st.get("live_vars") or {}

                        count_lbl.config(text=f"{cnt} 步")
                        if not state["modal_open"]:
                            step_lbl.config(text=last[:16], fg=C_AMBER_INK if p else C_MUTED)

                        dot_canvas.delete("all")
                        if p:
                            dot_canvas.create_image(0, 0, anchor="nw", image=dot_imgs["paused"])
                        else:
                            dot_canvas.create_image(0, 0, anchor="nw", image=dot_imgs["rec_on" if state["blink"] else "rec_dim"])

                        want_icon = "play" if p else "pause"
                        if state["last_pause_icon"] != want_icon:
                            state["last_pause_icon"] = want_icon
                            pause_btn.configure_style(icon=want_icon)

                        # Dynamic branch pill (redraw ONLY when changed!)
                        bkey = f"{scope.get('branch', '')}" if scope and scope.get("branch") in ("then", "else") else ""
                        if bkey != state["last_branch_key"]:
                            state["last_branch_key"] = bkey
                            if bkey:
                                is_else = bkey == "else"
                                branch_pill.configure_style(
                                    text=("正常分支 · 退出" if is_else else "异常分支 · 退出"),
                                    bg=C_GREEN_TINT if is_else else C_AMBER_TINT,
                                    hover_bg="#DCFCE7" if is_else else "#FEF3C7",
                                    fg=C_GREEN_INK if is_else else C_AMBER_INK,
                                    border=C_GREEN_BORDER if is_else else C_AMBER_BORDER,
                                )
                                if not branch_pill.canvas.winfo_ismapped():
                                    branch_pill.pack(side="left", after=left_box, padx=(4, 0))
                            elif branch_pill.canvas.winfo_ismapped():
                                branch_pill.pack_forget()

                        # Dynamic extracted-vars pill (redraw ONLY when count changed!)
                        vcnt = len(lvars)
                        if vcnt != state["last_var_cnt"]:
                            state["last_var_cnt"] = vcnt
                            if vcnt > 0:
                                var_quick_pill.configure_style(text=f"已提 {vcnt} 项")
                                if not var_quick_pill.canvas.winfo_ismapped():
                                    var_quick_pill.pack(side="left", after=left_box, padx=(4, 0))
                            elif var_quick_pill.canvas.winfo_ismapped():
                                var_quick_pill.pack_forget()

                        root.update_idletasks()
                        nw = outer.winfo_reqwidth()
                        if abs(nw - root.winfo_width()) > 6:
                            root.geometry(f"{nw}x{pill_h}")

                    root.after(0, _apply)
                except Exception:
                    pass
                finally:
                    state["polling"] = False

            threading.Thread(target=_fetch, daemon=True).start()
        if not state["stopping"]:
            root.after(450, poll_status)

    root.after(300, poll_status)
    root.mainloop()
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
    root.title("AutoForge 悬浮工具")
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

    tk.Label(hdr, text="AutoForge 悬浮调试", fg=C_INK, bg=C_SUB, font=(UI_FONT, 9, "bold"), cursor="fleur").pack(side="left")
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
