"""Shared Tk controls, palette, fonts and native window styles."""
from __future__ import annotations

import ctypes
import locale
import time
from typing import Any, Callable, Optional

from PIL import Image, ImageDraw, ImageTk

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
    master: Any = None,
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
    return ImageTk.PhotoImage(out, master=master)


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
            w, self.height, self.radius, cfg["bg"], cfg["border"], self.parent_bg, ic, cfg["icon_color"], icon_x, master=self.canvas
        )
        self._img_hover = _render_pill_photo(
            w, self.height, self.radius, cfg["hover_bg"], cfg["hover_border"], self.parent_bg, ic, cfg["icon_color"], icon_x, master=self.canvas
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
        return ImageTk.PhotoImage(img.resize((w, h), Image.Resampling.LANCZOS), master=self.sw)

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
