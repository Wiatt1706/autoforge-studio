"""Screen selection inside a running recorder, without starting another Tk main loop."""
from __future__ import annotations

import ctypes
import time
from typing import Any, Callable

from PIL import ImageTk

from app.core.overlays.pickers import bind_crop_drag, capture_virtual_screen, crop_result
from app.core.overlays.widgets import MONO_FONT, UI_FONT


def open_inline_cropper(root: Any, on_done: Callable[[dict[str, Any]], None], save_name: str = "") -> None:
    """Instant (<40ms) in-process fullscreen region cropper with guaranteed ESC & Right-Click cancel."""
    import tkinter as tk
    from PIL import ImageEnhance

    # Let withdrawn bar disappear completely (1 frame)
    root.update()
    time.sleep(0.03)
    img, vx, vy, vw, vh = capture_virtual_screen()
    dimmed = ImageEnhance.Brightness(img).enhance(0.45)

    win = tk.Toplevel(root)
    win.title("Runfold 区域框选")
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{vw}x{vh}+{vx}+{vy}")
    win.configure(cursor="crosshair", bg="black")

    tk_dim = ImageTk.PhotoImage(dimmed, master=win)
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

        res = crop_result(img, (vx, vy), drag, save_name)
        root.after(0, lambda: on_done(res))

    bind_crop_drag(canvas, img, (vx, vy), drag, (sel_img_id, sel_rect, dim_badge),
                   lambda: _finish(False), badge_top=60)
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


def open_inline_point_picker(root: Any, on_done: Callable[[dict[str, Any]], None], hint: str = "左键点击任意网页或软件元素即可拾取  ·  ESC 或右键取消") -> None:
    """Instant (<40ms) in-process crosshair element picker (works on ANY Chrome/Edge/Desktop with ZERO CDP!)."""
    import tkinter as tk
    from PIL import ImageEnhance

    root.update()
    time.sleep(0.03)
    img, vx, vy, vw, vh = capture_virtual_screen()
    dimmed = ImageEnhance.Brightness(img).enhance(0.82)

    win = tk.Toplevel(root)
    win.title("Runfold 屏幕拾取")
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{vw}x{vh}+{vx}+{vy}")
    win.configure(cursor="crosshair", bg="black")

    tk_dim = ImageTk.PhotoImage(dimmed, master=win)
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
