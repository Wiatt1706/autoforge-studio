from __future__ import annotations
"""
Native Windows DPI-aware overlay & floating tools:
  - pick_point    : Crosshair + live pixel magnifier + RGB + Window/Relative coords + UIA picker
  - crop_region   : Drag-to-select region / image template capture tool
  - hud           : Compact always-on-top dark glass runtime monitor pill
  - recorder_pill : Top-center floating recording status pill (count, pause/resume, stop ESC)
  - toolbox       : Always-on-top Floating Debug & Recording Mini-Toolbox Widget!
"""
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Optional

from app.config import TEMPLATES_DIR, BACKEND_DIR, SERVER_PORT, IS_FROZEN
from app.core.input_engine import ensure_dpi_aware

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

_overlay_pids_lock = threading.Lock()
_overlay_pids: set[int] = set()


def register_overlay_pid(pid: Optional[int]) -> None:
    if pid:
        with _overlay_pids_lock:
            _overlay_pids.add(int(pid))


def unregister_overlay_pid(pid: Optional[int]) -> None:
    if pid:
        with _overlay_pids_lock:
            _overlay_pids.discard(int(pid))


def get_active_overlay_pids() -> set[int]:
    """Return PIDs of all currently running AutoForge floating overlays (pill, HUD, cropper, picker)."""
    with _overlay_pids_lock:
        return set(_overlay_pids)


def _overlay_cmd(mode: str, *args: str) -> list[str]:
    if IS_FROZEN:
        return [sys.executable, "--overlay", mode, *[str(a) for a in args]]
    return [sys.executable, "-m", "app.core.overlay_tools", mode, *[str(a) for a in args]]


def _overlay_cwd() -> Optional[str]:
    return None if IS_FROZEN else str(BACKEND_DIR)


def _prepare_window_for_pick(
    window_title: str = "",
    hwnd: int = 0,
    process_pattern: str = "",
    auto_hide_studio: bool = True,
) -> tuple[list[int], int, str]:
    """
    Smoothly minimize Runfold Studio and pop the target desktop window to foreground
    so picking desktop controls / points / regions works effortlessly from inside the editor panel.
    Returns `(minimized_studio_hwnds, resolved_target_hwnd, resolved_target_title)`.
    """
    from app.core.window_engine import activate_window, minimize_studio_windows

    minimized_studio: list[int] = []
    if auto_hide_studio:
        try:
            minimized_studio = minimize_studio_windows()
            if minimized_studio:
                time.sleep(0.18)
        except Exception:
            minimized_studio = []

    resolved_hwnd = 0
    resolved_title = (window_title or "").strip()
    if hwnd or resolved_title or (process_pattern or "").strip():
        try:
            win = activate_window(
                title_pattern=resolved_title,
                process_pattern=(process_pattern or "").strip(),
                hwnd=int(hwnd) if hwnd else None,
                timeout_sec=3.0,
            )
            if win:
                resolved_hwnd = int(win.get("hwnd") or 0)
                resolved_title = str(win.get("title") or resolved_title)
                time.sleep(0.22)
        except Exception:
            pass

    return minimized_studio, resolved_hwnd, resolved_title


def _restore_after_pick(minimized_studio: list[int]) -> None:
    if not minimized_studio:
        return
    try:
        from app.core.window_engine import restore_studio_windows
        time.sleep(0.06)
        restore_studio_windows(minimized_studio)
    except Exception:
        pass


def run_pick_point_subprocess(
    timeout: int = 120,
    window_title: str = "",
    hwnd: int = 0,
    process_pattern: str = "",
    auto_hide_studio: bool = True,
) -> dict[str, Any]:
    minimized_studio, _target_hwnd, _target_title = _prepare_window_for_pick(
        window_title=window_title,
        hwnd=hwnd,
        process_pattern=process_pattern,
        auto_hide_studio=auto_hide_studio,
    )
    cmd = _overlay_cmd("pick_point")
    proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=_NO_WIN)
    register_overlay_pid(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    finally:
        unregister_overlay_pid(proc.pid)
        _restore_after_pick(minimized_studio)
    if proc.returncode != 0:
        raise RuntimeError(f"屏幕取点器启动失败: {(stderr or '').strip()}")
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    if not lines:
        return {"cancelled": True}
    return json.loads(lines[-1])


def run_pick_control_subprocess(
    window_title: str = "",
    hwnd: int = 0,
    process_pattern: str = "",
    timeout: int = 120,
    auto_hide_studio: bool = True,
) -> dict[str, Any]:
    """
    Pop up the target desktop window and launch an interactive UIA Control Highlighter overlay
    (just like browser DevTools element picker): hovering highlights desktop buttons/inputs/lists in real time!
    """
    minimized_studio, target_hwnd, target_title = _prepare_window_for_pick(
        window_title=window_title,
        hwnd=hwnd,
        process_pattern=process_pattern,
        auto_hide_studio=auto_hide_studio,
    )
    cmd = _overlay_cmd("pick_control", str(target_hwnd), target_title)
    proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=_NO_WIN)
    register_overlay_pid(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    finally:
        unregister_overlay_pid(proc.pid)
        _restore_after_pick(minimized_studio)
    if proc.returncode != 0:
        raise RuntimeError(f"桌面控件拾取器启动失败: {(stderr or '').strip()}")
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    if not lines:
        return {"cancelled": True}
    return json.loads(lines[-1])


def run_pick_list_subprocess(
    window_title: str = "",
    hwnd: int = 0,
    process_pattern: str = "",
    timeout: int = 180,
    auto_hide_studio: bool = True,
) -> dict[str, Any]:
    """
    Pop up the target desktop window and run the interactive LIST picker: hovering any row live-highlights
    EVERY sibling item that will be looped (↑/↓ adjusts the item level), so the user confirms what they see.
    """
    minimized_studio, target_hwnd, target_title = _prepare_window_for_pick(
        window_title=window_title,
        hwnd=hwnd,
        process_pattern=process_pattern,
        auto_hide_studio=auto_hide_studio,
    )
    cmd = _overlay_cmd("pick_list", str(target_hwnd), target_title)
    proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=_NO_WIN)
    register_overlay_pid(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    finally:
        unregister_overlay_pid(proc.pid)
        _restore_after_pick(minimized_studio)
    if proc.returncode != 0:
        raise RuntimeError(f"桌面列表拾取器启动失败: {(stderr or '').strip()}")
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    if not lines:
        return {"cancelled": True}
    return json.loads(lines[-1])


def run_highlight_rects_async(
    rects: list[dict[str, Any]],
    duration_ms: int = 6000,
    title: str = "",
    auto_hide_studio: bool = False,
) -> int:
    """
    Fire-and-forget highlight overlay for the config-time preview: draws pass (green) / filtered-out (grey)
    marks over desktop items for a few seconds without blocking the API call.
    """
    payload = json.dumps({"rects": rects, "duration_ms": int(duration_ms), "title": title}, ensure_ascii=False)
    cmd = _overlay_cmd("highlight_rects", payload)
    proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=_NO_WIN)
    register_overlay_pid(proc.pid)
    return proc.pid


def run_crop_region_subprocess(
    save_name: str = "",
    timeout: int = 120,
    window_title: str = "",
    hwnd: int = 0,
    auto_hide_studio: bool = True,
) -> dict[str, Any]:
    minimized_studio, _target_hwnd, _target_title = _prepare_window_for_pick(
        window_title=window_title,
        hwnd=hwnd,
        auto_hide_studio=auto_hide_studio,
    )
    cmd = _overlay_cmd("crop_region", *([save_name] if save_name else []))
    proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=_NO_WIN)
    register_overlay_pid(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    finally:
        unregister_overlay_pid(proc.pid)
        _restore_after_pick(minimized_studio)
    if proc.returncode != 0:
        raise RuntimeError(f"区域框选器启动失败: {(stderr or '').strip()}")
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    if not lines:
        return {"cancelled": True}
    return json.loads(lines[-1])


class RuntimeHUDProcess:
    def __init__(self, workflow_name: str, api_base: str, run_id: str) -> None:
        self.proc: Optional[subprocess.Popen] = None
        self._condition = threading.Condition()
        self._pending: Optional[dict[str, Any]] = None
        self._closed = False
        try:
            from app.config import DATA_DIR
            log_dir = DATA_DIR / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            cmd = _overlay_cmd("hud", workflow_name, api_base, run_id)
            with open(log_dir / "overlay.log", "a", encoding="utf-8") as err_fh:
                self.proc = subprocess.Popen(
                    cmd, cwd=_overlay_cwd(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                    stderr=err_fh, creationflags=_NO_WIN,
                )
            register_overlay_pid(self.proc.pid)
            threading.Thread(target=self._write_updates, args=(self.proc,), daemon=True).start()
        except Exception:
            self.close()

    def _write_updates(self, proc: subprocess.Popen) -> None:
        # The Tk subprocess can be slow to start. Never block replay on a full pipe.
        if proc.stdin is None:
            return
        try:
            with proc.stdin as stream:
                while True:
                    with self._condition:
                        self._condition.wait_for(lambda: self._closed or self._pending is not None)
                        if self._closed:
                            return
                        payload, self._pending = self._pending, None
                    # ASCII-safe JSON is independent of the system code page (including GBK).
                    stream.write(json.dumps(payload, ensure_ascii=True).encode("ascii") + b"\n")
                    stream.flush()
        except (OSError, ValueError):
            return

    def update(
        self,
        step_text: str,
        progress: str = "",
        paused: bool = False,
        reason: str = "",
        step_id: str = "",
        context: str = "",
        detail: str = "",
    ) -> None:
        with self._condition:
            if not self.proc or self._closed:
                return
            self._pending = {
                "step": step_text, "progress": progress, "paused": paused,
                "reason": reason, "step_id": step_id, "context": context, "detail": detail,
            }
            self._condition.notify()

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify()
            proc, self.proc = self.proc, None
        if proc:
            try:
                proc.terminate()
            except OSError:
                pass
            unregister_overlay_pid(proc.pid)


class FloatingToolboxManager:
    """Thread-safe singleton manager for Floating Debug Toolbox & Recording Pill processes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._toolbox_proc: Optional[subprocess.Popen] = None
        self._rec_pill_proc: Optional[subprocess.Popen] = None

    def is_toolbox_open(self) -> bool:
        with self._lock:
            return self._toolbox_proc is not None and self._toolbox_proc.poll() is None

    def open_toolbox(self, workflow_id: str = "") -> dict[str, Any]:
        with self._lock:
            if self._toolbox_proc is not None and self._toolbox_proc.poll() is None:
                return {"open": True}
            api_base = f"http://127.0.0.1:{SERVER_PORT}"
            cmd = _overlay_cmd("toolbox", api_base, workflow_id)
            self._toolbox_proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WIN)
            register_overlay_pid(self._toolbox_proc.pid)
            return {"open": True, "pid": self._toolbox_proc.pid}

    def close_toolbox(self) -> dict[str, Any]:
        with self._lock:
            if self._toolbox_proc:
                pid = self._toolbox_proc.pid
                if self._toolbox_proc.poll() is None:
                    try:
                        self._toolbox_proc.terminate()
                    except Exception:
                        pass
                unregister_overlay_pid(pid)
            self._toolbox_proc = None
        return {"open": False}

    def open_recorder_pill(self) -> None:
        with self._lock:
            if self._rec_pill_proc and self._rec_pill_proc.poll() is None:
                return
            api_base = f"http://127.0.0.1:{SERVER_PORT}"
            try:
                from app.config import DATA_DIR
                log_dir = DATA_DIR / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                err_fh = open(log_dir / "overlay.log", "a", encoding="utf-8")
                cmd = _overlay_cmd("recorder_pill", api_base)
                self._rec_pill_proc = subprocess.Popen(cmd, cwd=_overlay_cwd(), stdout=subprocess.DEVNULL, stderr=err_fh, creationflags=_NO_WIN)
                register_overlay_pid(self._rec_pill_proc.pid)
            except Exception:
                pass

    def close_recorder_pill(self) -> None:
        with self._lock:
            if self._rec_pill_proc:
                pid = self._rec_pill_proc.pid
                if self._rec_pill_proc.poll() is None:
                    try:
                        self._rec_pill_proc.terminate()
                    except Exception:
                        pass
                unregister_overlay_pid(pid)
            self._rec_pill_proc = None


toolbox_manager = FloatingToolboxManager()


# ==================== Subprocess Implementations ====================

def _capture_virtual_pil():
    import mss
    from PIL import Image

    with mss.mss() as sct:
        mon = sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return img, int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])


def _main_pick_point() -> None:
    ensure_dpi_aware()
    import tkinter as tk
    from PIL import ImageTk
    from app.core.window_engine import get_window_at_point, UIAEngine

    time.sleep(0.04)
    img, vx, vy, vw, vh = _capture_virtual_pil()

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(cursor="crosshair", bg="black")

    tk_img = ImageTk.PhotoImage(img)
    canvas = tk.Canvas(root, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_img)

    banner_w = 540
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 16, bx + banner_w, 52, fill="#090d16", outline="#06b6d4", width=1)
    canvas.create_text(
        bx + banner_w // 2,
        34,
        text="Runfold 屏幕拾取器  |  左键点击取点并识别窗口/UIA控件  •  右键或 ESC 取消",
        fill="#67e8f9",
        font=("Microsoft YaHei UI", 10, "bold"),
    )

    h_line = canvas.create_line(0, -10, vw, -10, fill="#22d3ee", width=1, dash=(4, 4))
    v_line = canvas.create_line(-10, 0, -10, vh, fill="#22d3ee", width=1, dash=(4, 4))

    loupe_bg = canvas.create_rectangle(-200, -200, -100, -100, fill="#0b1120", outline="#06b6d4", width=2)
    loupe_img_id = canvas.create_image(-200, -200, anchor="nw")
    loupe_cross_h = canvas.create_line(-200, -200, -200, -200, fill="#f43f5e", width=1)
    loupe_cross_v = canvas.create_line(-200, -200, -200, -200, fill="#f43f5e", width=1)
    info_text = canvas.create_text(-200, -200, anchor="nw", fill="#e2e8f0", font=("Consolas", 9, "bold"), text="")

    state: dict[str, Any] = {"cancelled": True, "loupe_ref": None}

    def on_move(event):
        cx, cy = int(event.x), int(event.y)
        abs_x, abs_y = vx + cx, vy + cy
        canvas.coords(h_line, 0, cy, vw, cy)
        canvas.coords(v_line, cx, 0, cx, vh)

        px_x = max(0, min(vw - 1, cx))
        px_y = max(0, min(vh - 1, cy))
        r, g, b = img.getpixel((px_x, px_y))
        hex_c = f"#{r:02X}{g:02X}{b:02X}"

        half = 7
        box = (max(0, px_x - half), max(0, px_y - half), min(vw, px_x + half + 1), min(vh, px_y + half + 1))
        crop = img.crop(box).resize((120, 120), resample=0)
        loupe_tk = ImageTk.PhotoImage(crop)
        state["loupe_ref"] = loupe_tk

        ox = cx + 22 if cx + 190 < vw else cx - 185
        oy = cy + 22 if cy + 195 < vh else cy - 190

        canvas.coords(loupe_bg, ox, oy, ox + 160, oy + 168)
        canvas.coords(loupe_img_id, ox + 20, oy + 8)
        canvas.itemconfig(loupe_img_id, image=loupe_tk)
        canvas.coords(loupe_cross_h, ox + 20, oy + 68, ox + 140, oy + 68)
        canvas.coords(loupe_cross_v, ox + 80, oy + 8, ox + 80, oy + 128)
        canvas.coords(info_text, ox + 10, oy + 134)
        canvas.itemconfig(info_text, text=f"X:{abs_x}  Y:{abs_y}\n{hex_c} ({r},{g},{b})")

    def on_click(event):
        abs_x, abs_y = vx + int(event.x), vy + int(event.y)
        px_x = max(0, min(vw - 1, int(event.x)))
        px_y = max(0, min(vh - 1, int(event.y)))
        r, g, b = img.getpixel((px_x, px_y))
        state.update(
            {
                "cancelled": False,
                "x": abs_x,
                "y": abs_y,
                "rgb": [r, g, b],
                "hex": f"#{r:02X}{g:02X}{b:02X}",
            }
        )
        root.quit()

    def on_cancel(_event=None):
        state["cancelled"] = True
        root.quit()

    canvas.bind("<Motion>", on_move)
    canvas.bind("<Button-1>", on_click)
    canvas.bind("<Button-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    try:
        import ctypes as _ct
        root.update_idletasks()
        hwnd = _ct.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        _ct.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        root.grab_set()
    except Exception:
        pass
    root.focus_force()

    def _poll_esc():
        try:
            import ctypes as _ct
            if _ct.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                on_cancel()
                return
        except Exception:
            pass
        root.after(35, _poll_esc)

    root.after(60, _poll_esc)
    root.mainloop()
    root.destroy()

    if state.get("cancelled"):
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return

    time.sleep(0.08)
    abs_x, abs_y = state["x"], state["y"]
    win = get_window_at_point(abs_x, abs_y)
    rel_x, rel_y = 0, 0
    if win:
        rel_x = abs_x - win["rect"]["left"]
        rel_y = abs_y - win["rect"]["top"]

    uia_info: dict[str, Any] = {}
    try:
        uia_info = UIAEngine().control_from_point(abs_x, abs_y)
    except Exception:
        uia_info = {}

    out = {
        "cancelled": False,
        "x": abs_x,
        "y": abs_y,
        "rgb": state["rgb"],
        "hex": state["hex"],
        "window": win,
        "rel_x": rel_x,
        "rel_y": rel_y,
        "uia": uia_info,
    }
    print(json.dumps(out, ensure_ascii=False))


def _main_pick_control(target_hwnd_str: str = "0", target_title: str = "") -> None:
    """
    DevTools-style Interactive Desktop UIA Control Picker:
    Pre-snapshots the popped target window's UIA control rectangles for 60fps zero-lag hover boxes,
    shows live control type / name / AutomationId tag, and captures exact UIA metadata on left click.
    """
    ensure_dpi_aware()
    import tkinter as tk
    from PIL import ImageTk
    from app.core.window_engine import get_window_at_point, UIAEngine, user32

    try:
        target_hwnd = int(target_hwnd_str or 0)
    except Exception:
        target_hwnd = 0

    if not target_hwnd:
        try:
            target_hwnd = int(user32.GetForegroundWindow() or 0)
        except Exception:
            target_hwnd = 0

    controls_cache: list[dict[str, Any]] = []
    if target_hwnd:
        try:
            controls_cache = UIAEngine().snapshot_visible_controls(target_hwnd, max_depth=6, max_nodes=420)
        except Exception:
            controls_cache = []

    time.sleep(0.04)
    img, vx, vy, vw, vh = _capture_virtual_pil()

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(cursor="crosshair", bg="black")

    tk_img = ImageTk.PhotoImage(img)
    canvas = tk.Canvas(root, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_img)

    # Top sleek floating banner
    short_title = (target_title or "当前桌面窗口")[:28]
    banner_w = 640
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 14, bx + banner_w, 50, fill="#0f172a", outline="#2563eb", width=1.5)
    canvas.create_text(
        bx + banner_w // 2,
        32,
        text=f"Runfold 桌面控件拾取 · 「{short_title}」  |  悬浮高亮控件 · 左键选取 · 右键/ESC 取消",
        fill="#e2e8f0",
        font=("Microsoft YaHei UI", 10, "bold"),
    )

    # Dynamic UIA hover highlight box + label
    hl_box = canvas.create_rectangle(-100, -100, -100, -100, outline="#2563eb", width=2, fill="")
    hl_inner = canvas.create_rectangle(-100, -100, -100, -100, outline="#60a5fa", width=1, dash=(4, 3), fill="")
    tag_bg = canvas.create_rectangle(-300, -300, -200, -280, fill="#0f172a", outline="#3b82f6", width=1)
    tag_text = canvas.create_text(-300, -300, anchor="nw", fill="#f8fafc", font=("Microsoft YaHei UI", 9, "bold"), text="")

    state: dict[str, Any] = {"cancelled": True, "hovered": None}

    def _hit_control(abs_x: int, abs_y: int) -> Optional[dict[str, Any]]:
        best: Optional[dict[str, Any]] = None
        for c in controls_cache:
            r = c["rect"]
            if r["left"] <= abs_x <= r["right"] and r["top"] <= abs_y <= r["bottom"]:
                if best is None or c["area"] < best["area"] or (c["area"] == best["area"] and c["depth"] > best["depth"]):
                    best = c
        return best

    def on_move(event):
        cx, cy = int(event.x), int(event.y)
        abs_x, abs_y = vx + cx, vy + cy
        hit = _hit_control(abs_x, abs_y)
        state["hovered"] = hit
        if hit:
            r = hit["rect"]
            x1, y1, x2, y2 = r["left"] - vx, r["top"] - vy, r["right"] - vx, r["bottom"] - vy
            canvas.coords(hl_box, x1, y1, x2, y2)
            canvas.coords(hl_inner, x1 + 2, y1 + 2, max(x1 + 3, x2 - 2), max(y1 + 3, y2 - 2))
            ct = hit.get("control_type") or "Control"
            nm = (hit.get("name") or "").strip()[:28]
            aid = (hit.get("automation_id") or "").strip()[:22]
            lbl = f"{ct}"
            if nm:
                lbl += f" · 「{nm}」"
            if aid:
                lbl += f"  #{aid}"
            lbl += f"  ({r['width']}×{r['height']})"
            tx = max(8, min(vw - 380, x1))
            ty = y1 - 28 if y1 >= 80 else min(vh - 34, y2 + 6)
            canvas.itemconfig(tag_text, text=lbl)
            canvas.coords(tag_text, tx + 8, ty + 4)
            bbox = canvas.bbox(tag_text)
            if bbox:
                canvas.coords(tag_bg, bbox[0] - 8, bbox[1] - 4, bbox[2] + 8, bbox[3] + 4)
        else:
            canvas.coords(hl_box, -100, -100, -100, -100)
            canvas.coords(hl_inner, -100, -100, -100, -100)
            lbl = f"坐标 ({abs_x}, {abs_y}) · 点击即可识别此位置桌面控件"
            tx = max(8, min(vw - 290, cx + 16))
            ty = max(60, min(vh - 34, cy + 16))
            canvas.itemconfig(tag_text, text=lbl)
            canvas.coords(tag_text, tx + 8, ty + 4)
            bbox = canvas.bbox(tag_text)
            if bbox:
                canvas.coords(tag_bg, bbox[0] - 8, bbox[1] - 4, bbox[2] + 8, bbox[3] + 4)

    def on_click(event):
        abs_x, abs_y = vx + int(event.x), vy + int(event.y)
        state.update({"cancelled": False, "x": abs_x, "y": abs_y})
        root.quit()

    def on_cancel(_event=None):
        state["cancelled"] = True
        root.quit()

    canvas.bind("<Motion>", on_move)
    canvas.bind("<Button-1>", on_click)
    canvas.bind("<Button-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    try:
        import ctypes as _ct
        root.update_idletasks()
        hwnd_tk = _ct.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        _ct.windll.user32.SetForegroundWindow(hwnd_tk)
    except Exception:
        pass
    try:
        root.grab_set()
    except Exception:
        pass
    root.focus_force()

    def _poll_esc():
        try:
            import ctypes as _ct
            if _ct.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                on_cancel()
                return
        except Exception:
            pass
        root.after(35, _poll_esc)

    root.after(60, _poll_esc)
    root.mainloop()
    root.destroy()

    if state.get("cancelled"):
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return

    time.sleep(0.08)
    abs_x, abs_y = state["x"], state["y"]
    win = get_window_at_point(abs_x, abs_y)
    rel_x, rel_y = 0, 0
    if win:
        rel_x = abs_x - win["rect"]["left"]
        rel_y = abs_y - win["rect"]["top"]

    uia_info: dict[str, Any] = {}
    try:
        uia_info = UIAEngine().control_from_point(abs_x, abs_y)
    except Exception:
        uia_info = {}

    hovered = state.get("hovered") or {}
    if hovered:
        for k in ("name", "control_type", "automation_id", "class_name", "rect"):
            if not uia_info.get(k) and hovered.get(k):
                uia_info[k] = hovered[k]
    if target_title and not uia_info.get("window_title"):
        uia_info["window_title"] = (win.get("title") if win else "") or target_title

    out = {
        "cancelled": False,
        "x": abs_x,
        "y": abs_y,
        "window": win,
        "rel_x": rel_x,
        "rel_y": rel_y,
        "uia": uia_info,
    }
    print(json.dumps(out, ensure_ascii=False))


def _main_pick_list(target_hwnd_str: str = "0", target_title: str = "") -> None:
    """
    Interactive DESKTOP list picker (mirrors the browser DevTools picker):
      - hovering any row live-highlights EVERY sibling item that the loop will iterate
      - ↑/↓ (or W/S) moves the item level outward / inward
      - left click confirms, right click / ESC cancels
    """
    ensure_dpi_aware()
    import tkinter as tk
    from PIL import ImageTk
    from app.core.window_engine import UIAEngine, user32

    try:
        target_hwnd = int(target_hwnd_str or 0)
    except Exception:
        target_hwnd = 0
    if not target_hwnd:
        try:
            target_hwnd = int(user32.GetForegroundWindow() or 0)
        except Exception:
            target_hwnd = 0

    tree: list[dict[str, Any]] = []
    if target_hwnd:
        try:
            tree = UIAEngine().snapshot_control_tree(target_hwnd, max_depth=10, max_nodes=1200)
        except Exception:
            tree = []
    if not tree:
        print(json.dumps({"cancelled": True, "error": "未能读取目标窗口的控件树，请确认窗口已打开且未被管理员权限隔离"}, ensure_ascii=False))
        return

    children: dict[int, list[int]] = {}
    for n in tree:
        children.setdefault(int(n["parent"]), []).append(int(n["index"]))

    def node_text(idx: int) -> str:
        parts: list[str] = []
        nm = (tree[idx].get("name") or "").strip()
        if nm:
            parts.append(nm)
        for cidx in children.get(idx, [])[:12]:
            cn = (tree[cidx].get("name") or "").strip()
            if cn and cn not in parts:
                parts.append(cn)
            if len(parts) >= 5:
                break
        return " · ".join(parts)[:180]

    def similar(idx: int) -> list[int]:
        node = tree[idx]
        sibs = children.get(int(node["parent"]), [])
        ct = (node.get("control_type") or "").lower()
        cls = node.get("class_name") or ""
        out: list[int] = []
        for s in sibs:
            sn = tree[s]
            if (sn.get("control_type") or "").lower() != ct:
                continue
            if cls and (sn.get("class_name") or "") != cls:
                continue
            r = sn.get("rect") or {}
            if int(r.get("width", 0)) < 16 or int(r.get("height", 0)) < 10:
                continue
            out.append(int(s))
        return out

    def chain_of(idx: int) -> list[int]:
        out: list[int] = []
        cur: Optional[int] = idx
        guard = 0
        while cur is not None and cur >= 0 and guard < 10:
            out.append(int(cur))
            cur = int(tree[cur]["parent"])
            guard += 1
        return out

    def hit_test(ax: int, ay: int) -> Optional[int]:
        best: Optional[int] = None
        for n in tree:
            r = n.get("rect") or {}
            if int(r.get("width", 0)) <= 0 or int(r.get("height", 0)) <= 0:
                continue
            if int(r["left"]) <= ax <= int(r["right"]) and int(r["top"]) <= ay <= int(r["bottom"]):
                if best is None or int(n["area"]) < int(tree[best]["area"]):
                    best = int(n["index"])
        return best

    time.sleep(0.04)
    img, vx, vy, vw, vh = _capture_virtual_pil()

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(cursor="crosshair", bg="black")

    tk_img = ImageTk.PhotoImage(img)
    canvas = tk.Canvas(root, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_img)

    banner_w = 760
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 14, bx + banner_w, 50, fill="#0f172a", outline="#16a34a", width=1.5)
    banner_text = canvas.create_text(
        bx + banner_w // 2,
        32,
        text=f"Runfold 循环列表拾取 · 「{(target_title or '当前窗口')[:24]}」 | 鼠标移到任意一行，绿色 = 将被循环的全部元素",
        fill="#e2e8f0",
        font=("Microsoft YaHei UI", 10, "bold"),
    )

    hover_box = canvas.create_rectangle(-100, -100, -100, -100, outline="#2563eb", width=2, fill="")

    state: dict[str, Any] = {"cancelled": True, "candidates": [], "level": 0, "hovered": None, "busy": False}

    def paint() -> None:
        canvas.delete("dyn")
        cands = state["candidates"]
        lvl = state["level"]
        if not cands or lvl >= len(cands):
            return
        node_idx, sim = cands[lvl]
        for i, sidx in enumerate(sim):
            r = tree[sidx]["rect"]
            x1, y1 = int(r["left"]) - vx, int(r["top"]) - vy
            x2, y2 = int(r["right"]) - vx, int(r["bottom"]) - vy
            canvas.create_rectangle(x1, y1, x2, y2, outline="#16a34a", width=2, fill="#16a34a", stipple="gray25", tags="dyn")
            canvas.create_text(x1 + 4, y1 + 2, anchor="nw", text=f"#{i + 1}", fill="#bbf7d0", font=("Consolas", 8, "bold"), tags="dyn")
        sample = (node_text(node_idx) or "")[:24]
        canvas.itemconfig(
            banner_text,
            text=f"将循环 {len(sim)} 项 · 层级 {lvl + 1}/{len(cands)}（↑/↓ 调整）"
            + (f" · 「{sample}」" if sample else "")
            + " · 左键确认 · 右键/ESC 取消",
        )

    def on_move(event):
        if state["busy"]:
            return
        abs_x, abs_y = vx + int(event.x), vy + int(event.y)
        hit = hit_test(abs_x, abs_y)
        if hit is None or hit == state["hovered"]:
            return
        state["hovered"] = hit
        chain = chain_of(hit)
        cands: list[tuple[int, list[int]]] = []
        for idx in chain:
            sim = similar(idx)
            if sim:
                cands.append((idx, sim))
        state["candidates"] = cands
        default = next((i for i, (_idx, sim) in enumerate(cands) if len(sim) >= 2), 0)
        state["level"] = default
        r = tree[hit]["rect"]
        canvas.coords(hover_box, int(r["left"]) - vx, int(r["top"]) - vy, int(r["right"]) - vx, int(r["bottom"]) - vy)
        paint()

    def on_click(_event=None):
        cands = state["candidates"]
        lvl = state["level"]
        if not cands or lvl >= len(cands):
            return
        node_idx, sim = cands[lvl]
        node = tree[node_idx]
        parent = tree[int(node["parent"])] if int(node["parent"]) >= 0 else None
        aids = {(tree[s].get("automation_id") or "") for s in sim}
        shared_aid = next(iter(aids)) if len(aids) == 1 else ""
        state["cancelled"] = False
        state["result"] = {
            "cancelled": False,
            "control_type": node.get("control_type") or "",
            "class_name": node.get("class_name") or "",
            "automation_id": shared_aid,
            "container": (
                {
                    "control_type": parent.get("control_type") or "",
                    "class_name": parent.get("class_name") or "",
                    "automation_id": parent.get("automation_id") or "",
                }
                if parent
                else {}
            ),
            "item_rect": node.get("rect") or {},
            "count": len(sim),
            "samples": [
                {
                    "text": node_text(s),
                    "name": tree[s].get("name") or "",
                    "control_type": tree[s].get("control_type") or "",
                    "automation_id": tree[s].get("automation_id") or "",
                    "rect": tree[s].get("rect") or {},
                }
                for s in sim[:12]
            ],
            "rects": [tree[s].get("rect") or {} for s in sim],
            "window": {"hwnd": target_hwnd, "title": target_title},
        }
        root.quit()

    def on_cancel(_event=None):
        state["cancelled"] = True
        root.quit()

    def on_key(event):
        cands = state["candidates"]
        if not cands:
            return
        keysym = getattr(event, "keysym", "")
        if keysym in ("Up", "w", "W"):
            if state["level"] < len(cands) - 1:
                state["level"] += 1
                paint()
        elif keysym in ("Down", "s", "S"):
            if state["level"] > 0:
                state["level"] -= 1
                paint()

    canvas.bind("<Motion>", on_move)
    canvas.bind("<Button-1>", on_click)
    canvas.bind("<Button-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    root.bind_all("<Key>", on_key)
    try:
        import ctypes as _ct

        root.update_idletasks()
        hwnd_tk = _ct.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        _ct.windll.user32.SetForegroundWindow(hwnd_tk)
    except Exception:
        pass
    try:
        root.grab_set()
    except Exception:
        pass
    root.focus_force()

    def _poll_esc():
        try:
            import ctypes as _ct

            if _ct.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                on_cancel()
                return
        except Exception:
            pass
        root.after(35, _poll_esc)

    root.after(60, _poll_esc)
    root.mainloop()
    root.destroy()

    if state.get("cancelled"):
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return
    print(json.dumps(state.get("result") or {"cancelled": True}, ensure_ascii=False))


def _main_highlight_rects(payload_json: str = "") -> None:
    """
    Click-through highlight overlay used by the config-time list preview (pass = green, filtered = grey).
    Auto-closes after `duration_ms` or on ESC.
    """
    ensure_dpi_aware()
    import tkinter as tk

    try:
        payload = json.loads(payload_json or "{}")
    except Exception:
        payload = {}
    rects = payload.get("rects") or []
    if not rects:
        return
    duration = max(1500, int(payload.get("duration_ms") or 6000))
    title = (payload.get("title") or "")[:28]

    try:
        import mss

        with mss.mss() as sct:
            mon = sct.monitors[0]
            vx, vy, vw, vh = int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])
    except Exception:
        vx, vy, vw, vh = 0, 0, 1920, 1080

    KEY = "#010203"
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(bg=KEY)
    try:
        root.attributes("-transparentcolor", KEY)
    except Exception:
        pass

    canvas = tk.Canvas(root, width=vw, height=vh, bg=KEY, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    n_pass = 0
    n_fail = 0
    for i, item in enumerate(rects):
        r = item.get("rect") or {}
        w, h = int(r.get("width", 0)), int(r.get("height", 0))
        if w <= 1 or h <= 1:
            continue
        ok = bool(item.get("pass", True))
        if ok:
            n_pass += 1
        else:
            n_fail += 1
        x1, y1 = int(r.get("left", 0)) - vx, int(r.get("top", 0)) - vy
        x2, y2 = x1 + w, y1 + h
        color = "#16a34a" if ok else "#94a3b8"
        canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=2, fill=color, stipple="gray25")
        canvas.create_text(x1 + 4, y1 + 2, anchor="nw", text=("✓ #" if ok else "✕ #") + str(i + 1), fill="#ffffff", font=("Consolas", 8, "bold"))

    banner_w = 620
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 14, bx + banner_w, 50, fill="#0f172a", outline="#3b82f6", width=1.5)
    canvas.create_text(
        bx + banner_w // 2,
        32,
        text=(f"循环预览「{title}」· 命中 {n_pass} 项" + (f" · 过滤掉 {n_fail} 项" if n_fail else "") + "（绿色 = 进入循环）· ESC 关闭"),
        fill="#e2e8f0",
        font=("Microsoft YaHei UI", 10, "bold"),
    )

    try:
        import ctypes as _ct

        root.update_idletasks()
        hwnd_tk = _ct.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        style = _ct.windll.user32.GetWindowLongW(hwnd_tk, GWL_EXSTYLE)
        _ct.windll.user32.SetWindowLongW(hwnd_tk, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
    except Exception:
        pass

    root.bind_all("<Escape>", lambda _e=None: root.quit())
    root.after(duration, root.quit)
    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def _main_crop_region(save_name: str = "") -> None:
    ensure_dpi_aware()
    import tkinter as tk
    from PIL import ImageEnhance, ImageTk
    from app.core.window_engine import get_window_at_point

    time.sleep(0.04)
    img, vx, vy, vw, vh = _capture_virtual_pil()
    dimmed = ImageEnhance.Brightness(img).enhance(0.42)

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(cursor="crosshair", bg="black")

    tk_dim = ImageTk.PhotoImage(dimmed)
    canvas = tk.Canvas(root, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=tk_dim)

    banner_w = 500
    bx = (vw - banner_w) // 2
    canvas.create_rectangle(bx, 16, bx + banner_w, 52, fill="#090d16", outline="#06b6d4", width=1)
    canvas.create_text(
        bx + banner_w // 2,
        34,
        text="Runfold 区域框选截图  |  按住左键拖拽框选找图/OCR/验证码区域  •  ESC 取消",
        fill="#67e8f9",
        font=("Microsoft YaHei UI", 10, "bold"),
    )

    sel_img_id = canvas.create_image(0, 0, anchor="nw")
    sel_rect = canvas.create_rectangle(0, 0, 0, 0, outline="#22d3ee", width=2)
    dim_badge = canvas.create_text(-200, -200, anchor="nw", fill="#f8fafc", font=("Consolas", 10, "bold"), text="")

    drag: dict[str, Any] = {"active": False, "x0": 0, "y0": 0, "x1": 0, "y1": 0, "done": False, "crop_ref": None}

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
            canvas.coords(dim_badge, x0, max(58, y0 - 22))
            canvas.itemconfig(dim_badge, text=f"{w} × {h}  ({vx+x0}, {vy+y0})")

    def on_up(e):
        if not drag["active"]:
            return
        drag["active"] = False
        drag["x1"], drag["y1"] = int(e.x), int(e.y)
        x0, x1 = sorted((drag["x0"], drag["x1"]))
        y0, y1 = sorted((drag["y0"], drag["y1"]))
        if (x1 - x0) >= 6 and (y1 - y0) >= 6:
            drag["done"] = True
            root.quit()

    def on_cancel(_e=None):
        drag["done"] = False
        root.quit()

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)
    canvas.bind("<Button-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    try:
        import ctypes as _ct
        root.update_idletasks()
        hwnd = _ct.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        _ct.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        root.grab_set()
    except Exception:
        pass
    root.focus_force()

    def _poll_esc():
        try:
            import ctypes as _ct
            if _ct.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                on_cancel()
                return
        except Exception:
            pass
        root.after(35, _poll_esc)

    root.after(60, _poll_esc)
    root.mainloop()
    root.destroy()

    if not drag["done"]:
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return

    x0, x1 = sorted((drag["x0"], drag["x1"]))
    y0, y1 = sorted((drag["y0"], drag["y1"]))
    cropped = img.crop((x0, y0, x1, y1))
    w, h = cropped.size
    abs_left, abs_top = vx + x0, vy + y0

    time.sleep(0.05)
    win = get_window_at_point(abs_left + w // 2, abs_top + h // 2)
    source_window = win["title"] if win else ""

    filename = ""
    if save_name:
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in save_name).strip("_")
        if not safe:
            safe = f"tpl_{int(time.time())}"
        if not safe.lower().endswith(".png"):
            safe += ".png"
        out_path = TEMPLATES_DIR / safe
        cropped.save(str(out_path), format="PNG")
        filename = safe

    out = {
        "cancelled": False,
        "region": {"left": abs_left, "top": abs_top, "width": w, "height": h},
        "width": w,
        "height": h,
        "filename": filename,
        "source_window": source_window,
    }
    print(json.dumps(out, ensure_ascii=False))


def _main_hud(workflow_name: str, api_base: str, run_id: str) -> None:
    ensure_dpi_aware()
    import threading
    import tkinter as tk
    import httpx

    root = tk.Tk()
    root.title("Runfold 运行监控浮窗")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.94)
    except Exception:
        pass

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    hud_w, hud_h = 390, 78
    root.geometry(f"{hud_w}x{hud_h}+{sw - hud_w - 22}+{sh - hud_h - 62}")
    root.configure(bg="#0b1120")

    frame = tk.Frame(root, bg="#0b1120", highlightbackground="#06b6d4", highlightthickness=1)
    frame.pack(fill="both", expand=True)

    drag_pos = {"x": 0, "y": 0}
    def start_drag(e):
        drag_pos["x"], drag_pos["y"] = e.x, e.y
    def do_drag(e):
        root.geometry(f"+{root.winfo_x() + e.x - drag_pos['x']}+{root.winfo_y() + e.y - drag_pos['y']}")
    frame.bind("<Button-1>", start_drag)
    frame.bind("<B1-Motion>", do_drag)

    top_row = tk.Frame(frame, bg="#0b1120")
    top_row.pack(fill="x", padx=10, pady=(6, 2))
    dot_lbl = tk.Label(top_row, text="●", fg="#22d3ee", bg="#0b1120", font=("Segoe UI", 10, "bold"))
    dot_lbl.pack(side="left")
    tk.Label(top_row, text=f" {workflow_name[:22]}", fg="#f8fafc", bg="#0b1120", font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
    timer_lbl = tk.Label(top_row, text="0.0s", fg="#94a3b8", bg="#0b1120", font=("Consolas", 9))
    timer_lbl.pack(side="right")

    bot_row = tk.Frame(frame, bg="#0b1120")
    bot_row.pack(fill="x", padx=10, pady=(2, 6))
    step_lbl = tk.Label(bot_row, text="准备启动...", fg="#94a3b8", bg="#0b1120", font=("Microsoft YaHei UI", 8), anchor="w")
    step_lbl.pack(side="left", fill="x", expand=True)

    state = {"paused": False, "start": time.time()}

    def post_action(action: str):
        threading.Thread(target=lambda: httpx.post(f"{api_base}/api/runs/{run_id}/{action}", timeout=2.0), daemon=True).start()

    tk.Button(
        bot_row, text="停止 F12", command=lambda: post_action("stop"),
        bg="#be123c", fg="#ffffff", activebackground="#e11d48", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), padx=7, pady=1, cursor="hand2"
    ).pack(side="right")

    tk.Button(
        bot_row, text="单步", command=lambda: post_action("step-over"),
        bg="#1e293b", fg="#67e8f9", activebackground="#334155", relief="flat", font=("Microsoft YaHei UI", 8), padx=6, pady=1, cursor="hand2"
    ).pack(side="right", padx=(0, 4))

    pause_btn = tk.Button(
        bot_row, text="暂停", command=lambda: post_action("resume" if state["paused"] else "pause"),
        bg="#1e293b", fg="#e2e8f0", activebackground="#334155", relief="flat", font=("Microsoft YaHei UI", 8), padx=6, pady=1, cursor="hand2"
    )
    pause_btn.pack(side="right", padx=(4, 4))

    def tick_timer():
        timer_lbl.config(text=f"{time.time() - state['start']:.1f}s")
        root.after(200, tick_timer)

    def read_stdin():
        for raw in sys.stdin:
            line = raw.strip()
            if line == "__CLOSE__":
                root.after(0, root.quit)
                return
            try:
                msg = json.loads(line)
                step_txt = msg.get("step", "")
                prog = msg.get("progress", "")
                paused = bool(msg.get("paused", False))
                state["paused"] = paused
                display = f"[{prog}] {step_txt}" if prog else step_txt

                def _apply(d=display, p=paused):
                    step_lbl.config(text=d[:30])
                    pause_btn.config(text="继续" if p else "暂停")
                    dot_lbl.config(fg="#f59e0b" if p else "#22d3ee")

                root.after(0, _apply)
            except Exception:
                pass
        root.after(0, root.quit)

    threading.Thread(target=read_stdin, daemon=True).start()
    root.after(200, tick_timer)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass


def _main_recorder_pill(api_base: str) -> None:
    """
    Lag-free, DPI-adaptive Director-grade Floating Recording Command Bar!
    - Zero UI-thread blocking (reused keep-alive httpx.Client + background workers)
    - DPI-adaptive auto-fit modals with pinned bottom footer (NEVER clips buttons on 125%/150%/200% scaling!)
    - Exact (target_x, target_y) click targeting for multi-segment inputs (never falls back to segment 1!)
    - Live Real-Time Mobile Approval execution mid-recording: screenshot -> phone -> auto-write into target box -> continue recording!
    """
    ensure_dpi_aware()
    import ctypes
    import threading
    import tkinter as tk
    from tkinter import ttk
    import httpx
    from app.core.window_engine import activate_window

    user32 = ctypes.windll.user32
    client = httpx.Client(base_url=api_base, timeout=3.0)

    root = tk.Tk()
    root.title("Runfold 录制控制条")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.94)
    except Exception:
        pass

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    dpi = max(1.0, min(2.2, root.winfo_fpixels("1i") / 96.0))

    # IDEA Dark Frosted Glass Palette (restrained, high-craft, zero rainbow noise)
    BG_BAR = "#0c111b"
    BG_MODAL = "#0d121d"
    BG_CARD = "#131b2b"
    BG_INPUT = "#070b12"
    BG_BTN = "#182234"
    BG_BTN_HOVER = "#23324c"
    BORDER_SUBTLE = "#243148"
    TXT_PRIMARY = "#edf2fa"
    TXT_MUTED = "#94a3b8"

    def apply_dwm_idea_glass(win: tk.Misc, alpha: float = 0.95):
        """Apply Windows 11 dark titlebar + native rounded corners + frosted translucency."""
        try:
            win.attributes("-alpha", alpha)
        except Exception:
            pass
        try:
            win.update_idletasks()
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            dwmapi = ctypes.windll.dwmapi
            dark = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(dark), ctypes.sizeof(dark))
            corner = ctypes.c_int(2)  # DWMWCP_ROUND
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner))
        except Exception:
            pass

    def make_hover_btn(parent, text, command, fg=TXT_PRIMARY, bg=BG_BTN, hover_bg=BG_BTN_HOVER, padx=10, pady=6, bold=False, font_size=8):
        fnt = ("Microsoft YaHei UI", font_size, "bold" if bold else "normal")
        b = tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=hover_bg, activeforeground=fg,
            relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER_SUBTLE,
            font=fnt, padx=padx, pady=pady, cursor="hand2"
        )
        b.bind("<Enter>", lambda _e: b.config(bg=hover_bg))
        b.bind("<Leave>", lambda _e: b.config(bg=bg))
        return b

    root.configure(bg=BG_BAR)
    frame = tk.Frame(root, bg=BG_BAR, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
    frame.pack(fill="both", expand=True)

    drag_pos = {"x": 0, "y": 0}
    def _start_drag(e):
        drag_pos["x"], drag_pos["y"] = e.x, e.y
    def _do_drag(e):
        root.geometry(f"+{root.winfo_x() + e.x - drag_pos['x']}+{root.winfo_y() + e.y - drag_pos['y']}")

    frame.bind("<Button-1>", _start_drag)
    frame.bind("<B1-Motion>", _do_drag)

    dot = tk.Label(frame, text="●", fg="#f43f5e", bg=BG_BAR, font=("Segoe UI", 10, "bold"))
    dot.pack(side="left", padx=(12, 4))

    info_lbl = tk.Label(frame, text="录制 · 0步", fg=TXT_PRIMARY, bg=BG_BAR, font=("Microsoft YaHei UI", 9, "bold"), anchor="w", width=18)
    info_lbl.pack(side="left", padx=(0, 6))
    info_lbl.bind("<Button-1>", _start_drag)
    info_lbl.bind("<B1-Motion>", _do_drag)

    tk.Frame(frame, bg=BORDER_SUBTLE, width=1).pack(side="left", fill="y", pady=8, padx=(2, 6))

    state: dict[str, Any] = {
        "paused": False,
        "blink": True,
        "modal_open": False,
        "last_target_hwnd": 0,
        "last_click_xy": None,
        "own_hwnd": 0,
        "poll_busy": False,
    }

    root.after(100, lambda: state.update(own_hwnd=int(root.winfo_id())))

    def _restore_target_window():
        hwnd = state.get("last_target_hwnd")
        if hwnd:
            try:
                activate_window(hwnd=hwnd, timeout_sec=0.6)
                time.sleep(0.08)
            except Exception:
                pass

    def post_bg(path: str, payload: Optional[dict] = None):
        def _go():
            try:
                client.post(path, json=payload or {}, timeout=10.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    def pause_for_modal():
        state["modal_open"] = True
        post_bg("/api/tools/recorder/pause")

    def resume_after_modal(restore_win: bool = True):
        state["modal_open"] = False
        def _go():
            if restore_win:
                _restore_target_window()
            try:
                client.post("/api/tools/recorder/resume", timeout=2.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    def fit_and_show_modal(dlg: tk.Toplevel, min_w: int = 520):
        dlg.update_idletasks()
        rw = max(int(min_w * dpi), dlg.winfo_reqwidth() + int(28 * dpi))
        rh = min(sh - int(96 * dpi), dlg.winfo_reqheight() + int(18 * dpi))
        mx = max(12, (sw - rw) // 2)
        my = max(int(64 * dpi), min(int(88 * dpi), (sh - rh) // 2))
        dlg.geometry(f"{rw}x{rh}+{mx}+{my}")
        dlg.deiconify()
        apply_dwm_idea_glass(dlg, alpha=0.95)
        dlg.lift()
        dlg.focus_force()

    def create_modal_shell(title: str) -> tuple[tk.Toplevel, tk.Frame, tk.Frame]:
        """Creates a Win11 dark rounded IDEA-style glass modal with guaranteed pinned footer."""
        dlg = tk.Toplevel(root)
        dlg.withdraw()
        dlg.title(title)
        dlg.attributes("-topmost", True)
        dlg.configure(bg=BG_MODAL)
        dlg.resizable(True, True)

        footer = tk.Frame(dlg, bg=BG_BAR, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        footer.pack(side="bottom", fill="x")

        body = tk.Frame(dlg, bg=BG_MODAL)
        body.pack(side="top", fill="both", expand=True, padx=18, pady=14)
        return dlg, body, footer

    def make_target_xy_picker(parent: tk.Frame, dlg: tk.Toplevel, label_prefix: str = "反写目标输入框"):
        """Reusable exact (x, y) target selector solving multi-segment input focus drift!"""
        init_xy = state.get("last_click_xy")
        tgt: dict[str, Optional[int]] = {
            "x": int(init_xy[0]) if init_xy else None,
            "y": int(init_xy[1]) if init_xy else None,
        }
        box = tk.Frame(parent, bg="#0f172a", highlightbackground="#1e293b", highlightthickness=1)
        box.pack(fill="x", pady=(4, 6))

        def _fmt():
            if tgt["x"] is not None and tgt["y"] is not None:
                return f"🎯 {label_prefix}: ({tgt['x']}, {tgt['y']})（将精准点击该分段后写入）"
            return f"🎯 {label_prefix}: 当前光标位置（若为多段输入框建议点右侧精确定点）"

        lbl = tk.Label(box, text=_fmt(), fg="#67e8f9", bg="#0f172a", font=("Microsoft YaHei UI", 8), anchor="w", padx=8, pady=6)
        lbl.pack(side="left", fill="x", expand=True)

        def pick_target():
            dlg.withdraw()
            root.withdraw()
            def _work():
                try:
                    res = httpx.post(f"{api_base}/api/tools/pick-point", timeout=120.0).json()
                    if not res.get("cancelled"):
                        tgt["x"], tgt["y"] = int(res["x"]), int(res["y"])
                        root.after(0, lambda: lbl.config(text=_fmt(), fg="#34d399"))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_work, daemon=True).start()

        tk.Button(
            box, text="重选输入点", command=pick_target,
            bg="#1e293b", fg="#e2e8f0", activebackground="#334155", relief="flat",
            font=("Microsoft YaHei UI", 8), padx=8, pady=4, cursor="hand2"
        ).pack(side="right", padx=6, pady=4)
        return tgt

    # ---- 1. Remote Human Assistance / Approval / Feedback Injection ----
    def open_approval_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_modal_shell("Runfold 远程人工协助 / 区域截图反馈")

        tk.Label(body, text="📱 远程人工协助：截取屏幕区域 → 发手机客户端 → 反馈自动写进目标框", fg="#f0abfc", bg="#0b101d", font=("Microsoft YaHei UI", 9, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        def row_entry(lbl: str, default: str):
            r = tk.Frame(body, bg="#0b101d")
            r.pack(fill="x", pady=3)
            tk.Label(r, text=lbl, fg="#94a3b8", bg="#0b101d", font=("Microsoft YaHei UI", 8), width=14, anchor="w").pack(side="left")
            var = tk.StringVar(value=default)
            tk.Entry(r, textvariable=var, bg="#060911", fg="#f8fafc", insertbackground="#22d3ee", relief="flat", highlightbackground="#334155", highlightthickness=1, font=("Microsoft YaHei UI", 9)).pack(side="left", fill="x", expand=True, ipady=3)
            return var

        title_var = row_entry("任务标题:", "请查看截图并反馈内容")
        prompt_var = row_entry("给手机的提示:", "请查看截图并在手机回复内容（如验证码/审批意见/核对值）")
        save_var = row_entry("存入变量名:", "client_feedback")

        mode_row = tk.Frame(body, bg="#0b101d")
        mode_row.pack(fill="x", pady=4)
        tk.Label(mode_row, text="手机反馈形式:", fg="#94a3b8", bg="#0b101d", font=("Microsoft YaHei UI", 8), width=14, anchor="w").pack(side="left")
        apr_type = tk.StringVar(value="text_input")
        for val, text in [("text_input", "回复文本反写输入框"), ("click_point", "手机点图回传坐标点击"), ("confirm", "仅批准/拒绝确认")]:
            tk.Radiobutton(mode_row, text=text, variable=apr_type, value=val, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=3)

        # Region capture control
        cap_state: dict[str, Any] = {"mode": "full_screen", "region": None}
        cap_box = tk.Frame(body, bg="#0f172a", highlightbackground="#1e293b", highlightthickness=1)
        cap_box.pack(fill="x", pady=4)
        cap_lbl = tk.Label(cap_box, text="📷 截图范围：全屏（推荐点右侧框选清晰局部区域）", fg="#67e8f9", bg="#0f172a", font=("Microsoft YaHei UI", 8), anchor="w", padx=8, pady=6)
        cap_lbl.pack(side="left", fill="x", expand=True)

        def do_crop_region():
            dlg.withdraw()
            root.withdraw()
            def _work():
                try:
                    res = httpx.post(f"{api_base}/api/tools/crop-region", json={"save_as_template": False}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("region"):
                        cap_state["mode"] = "region"
                        cap_state["region"] = res["region"]
                        rg = res["region"]
                        root.after(0, lambda: cap_lbl.config(text=f"✓ 已框选区域: ({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg="#34d399"))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_work, daemon=True).start()

        tk.Button(cap_box, text="✂ 框选截图区域", command=do_crop_region, bg="#1e293b", fg="#67e8f9", activebackground="#334155", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), padx=10, pady=4, cursor="hand2").pack(side="right", padx=6, pady=4)

        # Target input box exact (x, y) picker!
        tgt_xy = make_target_xy_picker(body, dlg, "反馈反写目标框")

        auto_type = tk.BooleanVar(value=True)
        clear_bf = tk.BooleanVar(value=False)
        press_ent = tk.BooleanVar(value=False)
        chk_row = tk.Frame(body, bg="#0b101d")
        chk_row.pack(fill="x", pady=2)
        tk.Checkbutton(chk_row, text="自动反写到目标框", variable=auto_type, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Checkbutton(chk_row, text="写入前全选清空", variable=clear_bf, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=8)
        tk.Checkbutton(chk_row, text="写入后回车", variable=press_ent, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=8)

        live_code = row_entry("或本机临时填入:", "")
        status_lbl = tk.Label(body, text="💡 推荐点右下角「立即发手机试跑」：现在就发给手机，你手机回复后自动填入并接着录！", fg="#94a3b8", bg="#0b101d", font=("Microsoft YaHei UI", 8), anchor="w", wraplength=480, justify="left")
        status_lbl.pack(fill="x", pady=(4, 0))

        waiting_live = {"active": False}

        def on_close(_e=None):
            if waiting_live["active"]:
                post_bg("/api/tools/recorder/cancel-live-approval")
            dlg.destroy()
            resume_after_modal()

        def on_insert_only():
            t = apr_type.get()
            step = {
                "name": f"📱 {title_var.get().strip() or '远程人工协助'}",
                "type": "human_approval",
                "params": {
                    "title": title_var.get().strip() or "请查看截图并反馈",
                    "prompt": prompt_var.get().strip(),
                    "approval_type": t,
                    "capture_mode": cap_state["mode"],
                    "region": cap_state["region"],
                    "save_to": save_var.get().strip() or "client_feedback",
                    "auto_type_desktop": bool(auto_type.get()) if t == "text_input" else False,
                    "auto_click_point": True if t == "click_point" else False,
                    "target_x": tgt_xy["x"],
                    "target_y": tgt_xy["y"],
                    "clear_before": bool(clear_bf.get()),
                    "press_enter": bool(press_ent.get()),
                    "timeout_sec": 300,
                    "on_reject": "fail",
                },
            }
            demo_txt = live_code.get().strip()
            dlg.destroy()

            def _inject():
                if demo_txt:
                    _restore_target_window()
                try:
                    client.post(
                        "/api/tools/recorder/insert-step",
                        json={
                            "steps": [step],
                            "live_type_text": demo_txt,
                            "live_click_x": tgt_xy["x"],
                            "live_click_y": tgt_xy["y"],
                            "live_clear_before": bool(clear_bf.get()),
                            "live_press_enter": bool(press_ent.get()),
                        },
                        timeout=10.0,
                    )
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=not bool(demo_txt)))

            threading.Thread(target=_inject, daemon=True).start()

        def on_live_mobile_run():
            if waiting_live["active"]:
                return
            waiting_live["active"] = True
            live_btn.config(text="⏳ 等待手机端回复中...", state="disabled")
            insert_btn.config(state="disabled")
            status_lbl.config(text="📲 已截取目标区域并推送至手机客户端！请在手机上查看并提交，收到后将自动反写进目标框并继续录制...", fg="#f0abfc")
            # Hide modal briefly while screenshot captures cleanly
            dlg.withdraw()

            payload = {
                "title": title_var.get().strip() or "请查看截图并反馈",
                "prompt": prompt_var.get().strip(),
                "approval_type": apr_type.get(),
                "capture_mode": cap_state["mode"],
                "region": cap_state["region"],
                "save_to": save_var.get().strip() or "client_feedback",
                "auto_type_desktop": bool(auto_type.get()),
                "auto_click_point": True,
                "target_x": tgt_xy["x"],
                "target_y": tgt_xy["y"],
                "clear_before": bool(clear_bf.get()),
                "press_enter": bool(press_ent.get()),
                "timeout_sec": 300,
                "defer_apply": True,
            }

            def _wait_phone():
                time.sleep(0.18)
                # Show waiting dialog again right after screenshot was snapped!
                root.after(350, lambda: dlg.winfo_exists() and (dlg.deiconify(), dlg.lift()))
                try:
                    resp = httpx.post(f"{api_base}/api/tools/recorder/live-approval", json=payload, timeout=315.0)
                    if resp.status_code == 200:
                        data = resp.json()
                        apr_res = data.get("approval") or {}
                        # Destroy waiting modal FIRST so desktop target input is 100% unobstructed!
                        closed_ev = threading.Event()
                        root.after(0, lambda: (dlg.winfo_exists() and dlg.destroy(), closed_ev.set()))
                        closed_ev.wait(timeout=0.8)
                        time.sleep(0.08)
                        applied = False
                        if apr_res.get("approved"):
                            _restore_target_window()
                            try:
                                client.post(
                                    "/api/tools/recorder/apply-feedback",
                                    json={
                                        "approval_type": payload["approval_type"],
                                        "text": apr_res.get("text") or "",
                                        "point": apr_res.get("point"),
                                        "auto_type_desktop": payload["auto_type_desktop"],
                                        "auto_click_point": payload["auto_click_point"],
                                        "target_x": data.get("target_x"),
                                        "target_y": data.get("target_y"),
                                        "clear_before": payload["clear_before"],
                                        "press_enter": payload["press_enter"],
                                    },
                                    timeout=10.0,
                                )
                                applied = True
                            except Exception:
                                pass
                        root.after(0, lambda: resume_after_modal(restore_win=not applied))
                    else:
                        err = resp.text[:100]
                        root.after(0, lambda: _reset_live_ui(f"失败: {err}"))
                except Exception as e:
                    root.after(0, lambda: _reset_live_ui(f"已取消或超时: {str(e)[:80]}"))

            def _reset_live_ui(msg: str):
                waiting_live["active"] = False
                if dlg.winfo_exists():
                    live_btn.config(text="📲 立即发手机试跑并填入", state="normal")
                    insert_btn.config(state="normal")
                    status_lbl.config(text=msg, fg="#fda4af")

            threading.Thread(target=_wait_phone, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)

        # Pinned Bottom Action Bar (always visible!)
        f_pad = tk.Frame(footer, bg="#0f172a")
        f_pad.pack(fill="x", padx=14, pady=10)
        tk.Button(f_pad, text="取消", command=on_close, bg="#1e293b", fg="#cbd5e1", relief="flat", font=("Microsoft YaHei UI", 8), padx=12, pady=6, cursor="hand2").pack(side="left")
        live_btn = tk.Button(f_pad, text="📲 立即发手机试跑并填入", command=on_live_mobile_run, bg="#a21caf", fg="#ffffff", activebackground="#c026d3", relief="flat", font=("Microsoft YaHei UI", 9, "bold"), padx=14, pady=6, cursor="hand2")
        live_btn.pack(side="right", padx=(6, 0))
        insert_btn = tk.Button(f_pad, text="仅插入步骤", command=on_insert_only, bg="#0891b2", fg="#ffffff", activebackground="#06b6d4", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), padx=12, pady=6, cursor="hand2")
        insert_btn.pack(side="right")

        fit_and_show_modal(dlg, min_w=540)

    # ---- 2. Insert Dynamic Data Pool Wizard (Exact Multi-Segment Targeting!) ----
    def open_pool_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_modal_shell("Runfold 插入动态数据池取值")

        tk.Label(body, text="📦 录制中绑定「动态配置数据池」并精准反写到目标输入框", fg="#67e8f9", bg="#0b101d", font=("Microsoft YaHei UI", 9, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Dark.TCombobox", fieldbackground="#060911", background="#1e293b", foreground="#f8fafc")

        pool_var = tk.StringVar(value="正在加载数据池...")
        tk.Label(body, text="选择数据池:", fg="#94a3b8", bg="#0b101d", font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        pool_cb = ttk.Combobox(body, textvariable=pool_var, state="readonly", style="Dark.TCombobox")
        pool_cb.pack(fill="x", pady=(2, 6))

        field_var = tk.StringVar(value="整条数据 {{pool_item}}")
        tk.Label(body, text="引用字段（JSON 自动识别列名）:", fg="#94a3b8", bg="#0b101d", font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        field_cb = ttk.Combobox(body, textvariable=field_var, state="readonly", style="Dark.TCombobox")
        field_cb.pack(fill="x", pady=(2, 6))

        preview_lbl = tk.Label(body, text="加载中...", fg="#34d399", bg="#0f172a", font=("Consolas", 8), padx=8, pady=5, anchor="w")
        preview_lbl.pack(fill="x", pady=(0, 6))

        # Exact target input box coordinate (solves multi-segment input jumping to segment 1!)
        tgt_xy = make_target_xy_picker(body, dlg, "反写目标输入分段")

        do_pop = tk.BooleanVar(value=True)
        clear_bf = tk.BooleanVar(value=False)  # Default False so multi-segment boxes don't Ctrl+A wipe other segments!
        press_ent = tk.BooleanVar(value=False)
        live_fill = tk.BooleanVar(value=True)

        tk.Checkbutton(body, text="先插入「从数据池取下一条 (pool_pop)」步骤（同条填第二框可取消）", variable=do_pop, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        row_c = tk.Frame(body, bg="#0b101d")
        row_c.pack(fill="x", pady=2)
        tk.Checkbutton(row_c, text="写入前全选清空(Ctrl+A)", variable=clear_bf, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Checkbutton(row_c, text="写入后回车", variable=press_ent, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=10)
        tk.Checkbutton(body, text="立即将样本值精准点击并反写到上述坐标分段，方便继续录制！", variable=live_fill, bg="#0b101d", fg="#67e8f9", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(2, 4))

        data_holder: dict[str, Any] = {"pools": [], "labels": [], "field_entries": []}

        def get_selected_pool():
            pls = data_holder["pools"]
            if not pls:
                return None
            idx = data_holder["labels"].index(pool_var.get()) if pool_var.get() in data_holder["labels"] else 0
            return pls[idx]

        def get_selected_expr_and_sample() -> tuple[str, str]:
            pl = get_selected_pool()
            if not pl:
                return "{{pool_item}}", ""
            f_lbl = field_var.get()
            sv = pl.get("sample_value")
            if isinstance(sv, str) and sv.strip().startswith("{"):
                try:
                    sv = json.loads(sv)
                except Exception:
                    pass
            for entry_lbl, fname in data_holder["field_entries"]:
                if entry_lbl == f_lbl:
                    if fname is None:
                        if isinstance(sv, dict) and len(sv) == 1:
                            return "{{pool_item}}", str(next(iter(sv.values())))
                        return "{{pool_item}}", str(sv) if sv is not None else ""
                    val = sv.get(fname, "") if isinstance(sv, dict) else ""
                    return f"{{{{pool_item.{fname}}}}}", "" if val is None else str(val)
            return "{{pool_item}}", str(sv) if sv is not None else ""

        def update_preview(_e=None):
            expr, sample = get_selected_expr_and_sample()
            preview_lbl.config(text=f"模板: {expr}   |   样本: {sample[:28]}")

        def refresh_fields(_e=None):
            pl = get_selected_pool()
            if not pl:
                return
            fields = pl.get("fields") or []
            entries: list[tuple[str, Optional[str]]] = []
            for f in fields:
                entries.append((f"字段 .{f}  ({{{{pool_item.{f}}}}})", f))
            entries.append(("整条数据 {{pool_item}}", None))
            data_holder["field_entries"] = entries
            opts = [e[0] for e in entries]
            field_cb["values"] = opts
            field_var.set(opts[0])
            update_preview()

        pool_cb.bind("<<ComboboxSelected>>", refresh_fields)
        field_cb.bind("<<ComboboxSelected>>", update_preview)

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            pl = get_selected_pool()
            if not pl:
                on_close()
                return
            expr, sample = get_selected_expr_and_sample()
            steps = []
            if do_pop.get():
                steps.append({
                    "name": f"📦 取数据池「{pl['name']}」下一条",
                    "type": "pool_pop",
                    "params": {"pool_name": pl["name"], "save_to": "pool_item", "on_empty": "skip_remaining"},
                })
            has_xy = tgt_xy["x"] is not None and tgt_xy["y"] is not None
            steps.append({
                "name": f"填入动态数据 {expr}",
                "type": "text_input",
                "params": {
                    "text": expr,
                    "mode": "auto",
                    "click_first": has_xy,
                    "x": tgt_xy["x"] or 0,
                    "y": tgt_xy["y"] or 0,
                    "clear_before": bool(clear_bf.get()),
                    "press_enter": bool(press_ent.get()),
                    "char_delay_ms": 20,
                },
            })
            live_txt = sample if live_fill.get() else ""
            dlg.destroy()

            def _inject():
                if live_txt:
                    _restore_target_window()
                try:
                    client.post(
                        "/api/tools/recorder/insert-step",
                        json={
                            "steps": steps,
                            "live_type_text": live_txt,
                            "live_click_x": tgt_xy["x"],
                            "live_click_y": tgt_xy["y"],
                            "live_clear_before": bool(clear_bf.get()),
                            "live_press_enter": bool(press_ent.get()),
                        },
                        timeout=10.0,
                    )
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=not bool(live_txt)))

            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)

        f_pad = tk.Frame(footer, bg="#0f172a")
        f_pad.pack(fill="x", padx=14, pady=10)
        tk.Button(f_pad, text="取消", command=on_close, bg="#1e293b", fg="#cbd5e1", relief="flat", padx=12, pady=6, cursor="hand2").pack(side="left")
        submit_btn = tk.Button(f_pad, text="✓ 插入动态数据并反写继续录", command=on_submit, state="disabled", bg="#0891b2", fg="#ffffff", activebackground="#06b6d4", relief="flat", font=("Microsoft YaHei UI", 9, "bold"), padx=14, pady=6, cursor="hand2")
        submit_btn.pack(side="right")

        # Async load pools so dialog opens instantly (<5ms)!
        def _load():
            try:
                pls = client.get("/api/tools/recorder/context-data").json().get("pools") or []
            except Exception:
                pls = []
            def _apply():
                if not dlg.winfo_exists():
                    return
                if not pls:
                    pool_var.set("暂无配置数据池（请先创建）")
                    preview_lbl.config(text="请先在主控制台或手机端创建一个数据池", fg="#f59e0b")
                    submit_btn.config(state="disabled")
                    return
                labels = [f"{p['name']} ({'用完即消' if p['mode']=='consume_once' else '循环'} · 余{p['available_count']}条)" for p in pls]
                data_holder["pools"] = pls
                data_holder["labels"] = labels
                pool_cb["values"] = labels
                pool_var.set(labels[0])
                refresh_fields()
                submit_btn.config(state="normal")
            root.after(0, _apply)

        threading.Thread(target=_load, daemon=True).start()
        fit_and_show_modal(dlg, min_w=520)

    # ---- 3. Insert Global Variable / Secret Wizard ----
    def open_var_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_modal_shell("Runfold 插入全局变量/加密凭据")

        tk.Label(body, text="🔑 录制中插入全局变量或加密密码凭据", fg="#34d399", bg="#0b101d", font=("Microsoft YaHei UI", 9, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Dark.TCombobox", fieldbackground="#060911", background="#1e293b", foreground="#f8fafc")

        sel_var = tk.StringVar(value="加载中...")
        cb = ttk.Combobox(body, textvariable=sel_var, state="readonly", style="Dark.TCombobox")
        cb.pack(fill="x", pady=(2, 8))

        tgt_xy = make_target_xy_picker(body, dlg, "反写目标输入框")

        clear_bf = tk.BooleanVar(value=False)
        press_ent = tk.BooleanVar(value=False)
        live_fill = tk.BooleanVar(value=True)
        row_c = tk.Frame(body, bg="#0b101d")
        row_c.pack(fill="x", pady=2)
        tk.Checkbutton(row_c, text="写入前全选清空", variable=clear_bf, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Checkbutton(row_c, text="写入后回车", variable=press_ent, bg="#0b101d", fg="#e2e8f0", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=10)
        tk.Checkbutton(body, text="立即把真实值填入目标框，方便登录通过继续录", variable=live_fill, bg="#0b101d", fg="#67e8f9", selectcolor="#1e293b", activebackground="#0b101d", font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(2, 4))

        holder: dict[str, Any] = {"vlist": [], "labels": [], "pvals": {}}

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            if not holder["vlist"]:
                on_close()
                return
            idx = holder["labels"].index(sel_var.get()) if sel_var.get() in holder["labels"] else 0
            v = holder["vlist"][idx]
            ref_key = f"secret.{v['key']}" if v["is_secret"] else v["key"]
            expr = f"{{{{{ref_key}}}}}"
            real_val = str(holder["pvals"].get(ref_key, "")) if live_fill.get() else ""
            has_xy = tgt_xy["x"] is not None and tgt_xy["y"] is not None
            step = {
                "name": f"🔑 输入 {expr}",
                "type": "text_input",
                "params": {
                    "text": expr,
                    "mode": "unicode",
                    "click_first": has_xy,
                    "x": tgt_xy["x"] or 0,
                    "y": tgt_xy["y"] or 0,
                    "clear_before": bool(clear_bf.get()),
                    "press_enter": bool(press_ent.get()),
                    "char_delay_ms": 12,
                },
            }
            dlg.destroy()

            def _inject():
                if real_val:
                    _restore_target_window()
                try:
                    client.post(
                        "/api/tools/recorder/insert-step",
                        json={
                            "steps": [step],
                            "live_type_text": real_val,
                            "live_click_x": tgt_xy["x"],
                            "live_click_y": tgt_xy["y"],
                            "live_clear_before": bool(clear_bf.get()),
                            "live_press_enter": bool(press_ent.get()),
                        },
                        timeout=10.0,
                    )
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=not bool(real_val)))

            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)

        f_pad = tk.Frame(footer, bg="#0f172a")
        f_pad.pack(fill="x", padx=14, pady=10)
        tk.Button(f_pad, text="取消", command=on_close, bg="#1e293b", fg="#cbd5e1", relief="flat", padx=12, pady=6, cursor="hand2").pack(side="left")
        submit_btn = tk.Button(f_pad, text="✓ 插入并继续录制", command=on_submit, bg="#059669", fg="#ffffff", relief="flat", font=("Microsoft YaHei UI", 9, "bold"), padx=14, pady=6, cursor="hand2")
        submit_btn.pack(side="right")

        def _load():
            try:
                cd = client.get("/api/tools/recorder/context-data").json()
                vlist = cd.get("variables") or []
                pvals = cd.get("preview_values") or {}
            except Exception:
                vlist, pvals = [], {}
            def _apply():
                if not dlg.winfo_exists():
                    return
                if not vlist:
                    sel_var.set("暂无全局变量/凭据（请先在数字员工配置中添加）")
                    submit_btn.config(state="disabled")
                    return
                labels = [f"{'🔒 secret.' if v['is_secret'] else ''}{v['key']} ({v.get('description') or ('加密凭据' if v['is_secret'] else v['value'])})" for v in vlist]
                holder.update(vlist=vlist, labels=labels, pvals=pvals)
                cb["values"] = labels
                sel_var.set(labels[0])
            root.after(0, _apply)

        threading.Thread(target=_load, daemon=True).start()
        fit_and_show_modal(dlg, min_w=480)

    # ---- 4. Mid-Recording Vision Patrol / RapidOCR + Anomaly Mobile Decision / Image Click Wizard ----
    def open_vision_patrol_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_modal_shell("Runfold 视觉巡检 · OCR 识字与异常手机决策")

        tk.Label(
            body,
            text="👁️ 录制中插入「桌面视觉巡检 / RapidOCR 识字 + 异常手机决策 / 找图找字」",
            fg="#fbbf24", bg=BG_MODAL, font=("Microsoft YaHei UI", 9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 8))

        # IDEA Segmented Mode Selector
        mode_var = tk.StringVar(value="patrol")
        seg_bar = tk.Frame(body, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        seg_bar.pack(fill="x", pady=(0, 8))

        mode_btns: dict[str, tk.Button] = {}
        panel_holder = tk.Frame(body, bg=BG_MODAL)
        panel_holder.pack(fill="both", expand=True)

        p_patrol = tk.Frame(panel_holder, bg=BG_MODAL)
        p_ocr_click = tk.Frame(panel_holder, bg=BG_MODAL)
        p_img_click = tk.Frame(panel_holder, bg=BG_MODAL)

        def switch_mode(m: str):
            mode_var.set(m)
            for k, btn in mode_btns.items():
                if k == m:
                    btn.config(bg="#2563eb", fg="#ffffff")
                else:
                    btn.config(bg=BG_CARD, fg=TXT_MUTED)
            for fr in (p_patrol, p_ocr_click, p_img_click):
                fr.pack_forget()
            if m == "patrol":
                p_patrol.pack(fill="both", expand=True)
            elif m == "ocr_click":
                p_ocr_click.pack(fill="both", expand=True)
            else:
                p_img_click.pack(fill="both", expand=True)
            dlg.update_idletasks()

        for key, lbl in [
            ("patrol", "🔍 OCR 巡检 + 异常手机决策"),
            ("ocr_click", "📝 OCR 找字并点击"),
            ("image_click", "🎯 框选找图点击"),
        ]:
            b = tk.Button(
                seg_bar, text=lbl, command=lambda k=key: switch_mode(k),
                bg=BG_CARD, fg=TXT_MUTED, relief="flat", bd=0,
                font=("Microsoft YaHei UI", 8, "bold"), padx=10, pady=6, cursor="hand2"
            )
            b.pack(side="left", fill="x", expand=True, padx=2, pady=2)
            mode_btns[key] = b

        def field_row(parent, lbl: str, default: str):
            r = tk.Frame(parent, bg=BG_MODAL)
            r.pack(fill="x", pady=3)
            tk.Label(r, text=lbl, fg=TXT_MUTED, bg=BG_MODAL, font=("Microsoft YaHei UI", 8), width=15, anchor="w").pack(side="left")
            v = tk.StringVar(value=default)
            tk.Entry(
                r, textvariable=v, bg=BG_INPUT, fg=TXT_PRIMARY, insertbackground="#38bdf8",
                relief="flat", highlightbackground=BORDER_SUBTLE, highlightthickness=1, font=("Microsoft YaHei UI", 9)
            ).pack(side="left", fill="x", expand=True, ipady=4)
            return v

        # --- Sub-panel A: OCR Patrol + Anomaly Mobile Decision ---
        patrol_region: dict[str, Any] = {"region": None}
        reg_card = tk.Frame(p_patrol, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        reg_card.pack(fill="x", pady=(2, 6))
        reg_lbl = tk.Label(reg_card, text="📷 巡检范围：当前全屏（推荐点右侧框选关键区域，识别更快更准）", fg="#7dd3fc", bg=BG_CARD, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=7)
        reg_lbl.pack(side="left", fill="x", expand=True)

        def crop_patrol_area():
            dlg.withdraw()
            root.withdraw()
            def _work():
                try:
                    res = httpx.post(f"{api_base}/api/tools/crop-region", json={"save_as_template": False}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("region"):
                        patrol_region["region"] = res["region"]
                        rg = res["region"]
                        root.after(0, lambda: reg_lbl.config(text=f"✓ 已框选巡检区: ({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg="#34d399"))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_work, daemon=True).start()

        make_hover_btn(reg_card, "✂ 框选巡检区", crop_patrol_area, fg="#7dd3fc", padx=9, pady=4, bold=True).pack(side="right", padx=6, pady=4)

        kw_var = field_row(p_patrol, "异常触发关键字:", "异常, 失败, 断开, 超时, Error, Timeout")
        apr_title_var = field_row(p_patrol, "手机告警标题:", "⚠ 视觉巡检发现界面异常，请指示处置")
        opts_var = field_row(p_patrol, "手机决策按钮:", "重新尝试刷新, 人工已接管, 忽略本次")
        save_ocr_var = field_row(p_patrol, "OCR 存入变量:", "screen_text")

        # Live RapidOCR Preview Test right inside the recording dialog!
        ocr_preview_box = tk.Frame(p_patrol, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        ocr_preview_box.pack(fill="x", pady=(6, 2))
        ocr_hdr = tk.Frame(ocr_preview_box, bg=BG_CARD)
        ocr_hdr.pack(fill="x", padx=8, pady=(6, 2))
        tk.Label(ocr_hdr, text="实时 RapidOCR 识字试读（验证画面文字可读）", fg=TXT_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 8)).pack(side="left")
        ocr_out_lbl = tk.Label(ocr_preview_box, text="点击右上「⚡ 试读当前画面」可立即预览识别到的文字...", fg="#64748b", bg=BG_INPUT, font=("Consolas", 8), anchor="w", justify="left", wraplength=480, padx=8, pady=6)
        ocr_out_lbl.pack(fill="x", padx=8, pady=(2, 8))

        def run_live_ocr_preview():
            ocr_test_btn.config(state="disabled", text="识别中...")
            dlg.withdraw()
            def _work():
                time.sleep(0.15)
                try:
                    resp = httpx.post(f"{api_base}/api/tools/vision/ocr-scan", json={"region": patrol_region["region"]}, timeout=30.0).json()
                    ft = (resp.get("full_text") or "").strip().replace("\n", " | ")
                    cnt = resp.get("count", 0)
                    txt = f"识别到 {cnt} 段：{ft[:220]}" if ft else "当前区域未检测到清晰文字"
                    fg_c = "#34d399" if ft else "#fbbf24"
                except Exception as e:
                    txt, fg_c = f"试读失败: {str(e)[:80]}", "#fda4af"
                def _show():
                    if dlg.winfo_exists():
                        dlg.deiconify()
                        dlg.lift()
                        ocr_out_lbl.config(text=txt, fg=fg_c)
                        ocr_test_btn.config(state="normal", text="⚡ 试读当前画面")
                root.after(0, _show)
            threading.Thread(target=_work, daemon=True).start()

        ocr_test_btn = make_hover_btn(ocr_hdr, "⚡ 试读当前画面", run_live_ocr_preview, fg="#fbbf24", padx=8, pady=3, bold=True)
        ocr_test_btn.pack(side="right")

        # --- Sub-panel B: OCR Find Text & Click ---
        ocr_click_query = field_row(p_ocr_click, "要点击的文字:", "")
        ocr_click_exact = tk.BooleanVar(value=False)
        ocr_live_click = tk.BooleanVar(value=True)
        tk.Checkbutton(p_ocr_click, text="精确全字匹配", variable=ocr_click_exact, bg=BG_MODAL, fg=TXT_PRIMARY, selectcolor=BG_CARD, activebackground=BG_MODAL, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=2)
        tk.Checkbutton(p_ocr_click, text="插入后立即实际点击该文字，方便无缝继续录制", variable=ocr_live_click, bg=BG_MODAL, fg="#7dd3fc", selectcolor=BG_CARD, activebackground=BG_MODAL, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=2)

        # --- Sub-panel C: OpenCV Image Crop & Click ---
        img_holder: dict[str, Any] = {"filename": ""}
        img_card = tk.Frame(p_img_click, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        img_card.pack(fill="x", pady=8)
        img_lbl = tk.Label(img_card, text="尚未框选图标模板 — 点击右侧按钮拖拽框选目标按钮/图标", fg=TXT_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=10)
        img_lbl.pack(side="left", fill="x", expand=True)

        def crop_img_tpl():
            dlg.withdraw()
            root.withdraw()
            def _work():
                try:
                    res = httpx.post(f"{api_base}/api/tools/crop-region", json={"save_as_template": True, "name": ""}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("filename"):
                        img_holder["filename"] = res["filename"]
                        root.after(0, lambda: img_lbl.config(text=f"✓ 已保存模板：{res['filename']} ({res.get('width')}×{res.get('height')})", fg="#34d399"))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_work, daemon=True).start()

        make_hover_btn(img_card, "✂ 框选目标图标", crop_img_tpl, fg="#fbbf24", padx=10, pady=5, bold=True).pack(side="right", padx=8, pady=6)

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            m = mode_var.get()
            steps_to_add: list[dict[str, Any]] = []
            if m == "patrol":
                kws = [k.strip() for k in kw_var.get().replace("，", ",").split(",") if k.strip()] or ["异常", "失败"]
                opts = [o.strip() for o in opts_var.get().replace("，", ",").split(",") if o.strip()] or ["继续重试", "人工已接管", "忽略本次"]
                svar = save_ocr_var.get().strip() or "screen_text"
                rg = patrol_region["region"]
                steps_to_add.append({
                    "name": "👁️ RapidOCR 读取巡检画面文字",
                    "type": "ocr_read",
                    "comment": "离线提取目标区域/屏幕文字用于异常判定",
                    "params": {"window_title": "", "region": rg, "save_to": svar},
                })
                expr = f"any(k in str(vars.get({svar!r}, '')) for k in {kws!r})"
                steps_to_add.append({
                    "name": f"判断异常关键字 ({'/'.join(kws[:3])})",
                    "type": "condition_if",
                    "comment": "命中异常关键字时截屏推手机人工决策，否则正常继续",
                    "params": {"expression": expr},
                    "children": [
                        {
                            "name": "截取异常现场留档",
                            "type": "screenshot",
                            "params": {"window_title": "", "region": rg, "filename": "", "save_to": "alert_shot"},
                        },
                        {
                            "name": f"📱 {apr_title_var.get().strip() or '异常手机决策'}",
                            "type": "human_approval",
                            "params": {
                                "title": apr_title_var.get().strip() or "⚠ 视觉巡检发现异常",
                                "prompt": "OCR 检测到异常关键字，请查看现场截图并指示处理方式",
                                "approval_type": "choice",
                                "capture_mode": "region" if rg else "full_screen",
                                "region": rg,
                                "options": opts,
                                "save_to": "patrol_decision",
                                "timeout_sec": 300,
                                "on_reject": "skip_remaining",
                            },
                        },
                    ],
                    "else_children": [
                        {
                            "name": "巡检正常 · 记录状态日志",
                            "type": "log_message",
                            "params": {"message": "桌面视觉巡检正常，未检测到异常关键字", "level": "success"},
                        }
                    ],
                })
            elif m == "ocr_click":
                q = ocr_click_query.get().strip()
                if not q:
                    return
                steps_to_add.append({
                    "name": f"📝 OCR 找字点击「{q}」",
                    "type": "ocr_click",
                    "params": {"query": q, "exact": bool(ocr_click_exact.get()), "use_regex": False, "timeout_sec": 8, "window_title": "", "button": "left", "clicks": 1},
                })
            else:
                if not img_holder["filename"]:
                    return
                fn = img_holder["filename"]
                steps_to_add.append({
                    "name": f"🎯 找图点击「{fn.replace('.png', '')}」",
                    "type": "image_click",
                    "params": {"template": fn, "confidence": 0.82, "timeout_sec": 8, "button": "left", "clicks": 1},
                })

            dlg.destroy()

            def _inject():
                try:
                    client.post("/api/tools/recorder/insert-step", json={"steps": steps_to_add}, timeout=10.0)
                    if m == "ocr_click" and ocr_live_click.get():
                        _restore_target_window()
                        time.sleep(0.12)
                        from app.core.vision_engine import VisionEngine
                        VisionEngine().click_text(query=ocr_click_query.get().strip(), exact=bool(ocr_click_exact.get()), timeout_sec=3.0)
                except Exception:
                    pass
                finally:
                    root.after(0, resume_after_modal)

            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)

        f_pad = tk.Frame(footer, bg=BG_BAR)
        f_pad.pack(fill="x", padx=16, pady=10)
        make_hover_btn(f_pad, "取消", on_close, fg=TXT_MUTED, padx=14, pady=6).pack(side="left")
        make_hover_btn(f_pad, "✓ 插入视觉巡检步骤并继续录", on_submit, fg="#ffffff", bg="#2563eb", hover_bg="#3b82f6", padx=16, pady=6, bold=True).pack(side="right")

        switch_mode("patrol")
        fit_and_show_modal(dlg, min_w=560)

    # ---- Clean IDEA Dark-Glass Floating Director Bar Buttons ----
    make_hover_btn(frame, "📱 截图协助", open_approval_dialog, fg="#e879f9", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    make_hover_btn(frame, "📦 插数据池", open_pool_dialog, fg="#38bdf8", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    make_hover_btn(frame, "👁️ 视觉巡检", open_vision_patrol_dialog, fg="#fbbf24", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    make_hover_btn(frame, "🔑 插变量", open_var_dialog, fg="#34d399", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)

    tk.Frame(frame, bg=BORDER_SUBTLE, width=1).pack(side="left", fill="y", pady=8, padx=5)
    make_hover_btn(frame, "↶ 撤销", lambda: post_bg("/api/tools/recorder/undo"), fg=TXT_MUTED, padx=9, pady=6).pack(side="left", padx=2, pady=6)

    make_hover_btn(
        frame, "✓ 完成 (ESC)", lambda: post_bg("/api/tools/recorder/stop"),
        fg="#ffffff", bg="#2563eb", hover_bg="#3b82f6", bold=True, padx=12, pady=6
    ).pack(side="right", padx=(3, 10), pady=6)

    pause_btn = make_hover_btn(
        frame, "暂停", lambda: post_bg("/api/tools/recorder/resume" if state["paused"] else "/api/tools/recorder/pause"),
        fg=TXT_PRIMARY, padx=10, pady=6
    )
    pause_btn.pack(side="right", padx=2, pady=6)

    # Auto-fit floating bar width to DPI + apply Win11 native rounded frosted corners!
    root.update_idletasks()
    bar_w = max(int(840 * dpi), root.winfo_reqwidth() + 18)
    bar_h = max(int(44 * dpi), root.winfo_reqheight() + 4)
    root.geometry(f"{bar_w}x{bar_h}+{max(10, (sw - bar_w) // 2)}+12")
    apply_dwm_idea_glass(root, alpha=0.94)

    def poll():
        if not state["poll_busy"]:
            state["poll_busy"] = True
            def _fetch():
                try:
                    # Track last active non-AutoForge window off main thread
                    if not state["modal_open"]:
                        try:
                            fg = int(user32.GetForegroundWindow())
                            if fg and fg != state.get("own_hwnd"):
                                buf = ctypes.create_unicode_buffer(128)
                                user32.GetWindowTextW(ctypes.c_void_p(fg), buf, 128)
                                if buf.value and "Runfold" not in buf.value:
                                    state["last_target_hwnd"] = fg
                        except Exception:
                            pass

                    data = client.get("/api/tools/recorder/status").json()
                    if not data.get("recording"):
                        root.after(0, root.quit)
                        return
                    paused = bool(data.get("paused"))
                    cnt = int(data.get("step_count", 0))
                    last = str(data.get("last_step", ""))[:11]
                    state["paused"] = paused
                    state["blink"] = not state["blink"]
                    if data.get("last_click_xy"):
                        state["last_click_xy"] = data["last_click_xy"]

                    def _ui():
                        prefix = "暂停" if paused else "录制"
                        txt = f"{prefix}·{cnt}步" + (f" {last}" if last else "")
                        info_lbl.config(text=txt)
                        pause_btn.config(text="继续" if paused else "暂停")
                        dot.config(fg="#f59e0b" if paused else ("#f43f5e" if state["blink"] else "#881337"))
                        frame.config(highlightbackground="#f59e0b" if paused else BORDER_SUBTLE)

                    root.after(0, _ui)
                except Exception:
                    pass
                finally:
                    state["poll_busy"] = False

            threading.Thread(target=_fetch, daemon=True).start()
        root.after(600, poll)

    root.after(250, poll)
    root.mainloop()
    try:
        client.close()
        root.destroy()
    except Exception:
        pass


def _main_toolbox(api_base: str, initial_wf_id: str = "") -> None:
    """Always-on-top Floating Debug & Recording Mini-Toolbox Widget!"""
    ensure_dpi_aware()
    import threading
    import tkinter as tk
    from tkinter import ttk
    import httpx
    from app.core.window_engine import activate_window

    root = tk.Tk()
    root.title("Runfold 悬浮工具箱")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.95)
    except Exception:
        pass

    sw = root.winfo_screenwidth()
    tw, th = 330, 246
    root.geometry(f"{tw}x{th}+{sw - tw - 20}+72")
    root.configure(bg="#090d16")

    outer = tk.Frame(root, bg="#090d16", highlightbackground="#06b6d4", highlightthickness=1)
    outer.pack(fill="both", expand=True)

    # Draggable Title Header
    hdr = tk.Frame(outer, bg="#0f172a", height=32)
    hdr.pack(fill="x")
    drag = {"x": 0, "y": 0}
    hdr.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    hdr.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))

    status_dot = tk.Label(hdr, text="●", fg="#10b981", bg="#0f172a", font=("Segoe UI", 10, "bold"))
    status_dot.pack(side="left", padx=(8, 4))
    title_lbl = tk.Label(hdr, text="Runfold 悬浮调试小工具", fg="#e2e8f0", bg="#0f172a", font=("Microsoft YaHei UI", 9, "bold"))
    title_lbl.pack(side="left")
    title_lbl.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    title_lbl.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))

    collapsed = {"val": False}
    body = tk.Frame(outer, bg="#090d16")
    body.pack(fill="both", expand=True, padx=8, pady=6)

    def toggle_collapse():
        collapsed["val"] = not collapsed["val"]
        if collapsed["val"]:
            body.pack_forget()
            root.geometry(f"{tw}x34")
        else:
            body.pack(fill="both", expand=True, padx=8, pady=6)
            root.geometry(f"{tw}x{th}")

    tk.Button(hdr, text="✕", command=root.quit, bg="#0f172a", fg="#94a3b8", activebackground="#be123c", activeforeground="#fff", relief="flat", padx=6, cursor="hand2").pack(side="right")
    tk.Button(hdr, text="—", command=toggle_collapse, bg="#0f172a", fg="#94a3b8", activebackground="#1e293b", activeforeground="#fff", relief="flat", padx=6, cursor="hand2").pack(side="right")

    # Workflow Selector
    wf_var = tk.StringVar()
    wf_map: dict[str, str] = {}
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("AF.TCombobox", fieldbackground="#0f172a", background="#1e293b", foreground="#f8fafc", bordercolor="#334155")
    wf_combo = ttk.Combobox(body, textvariable=wf_var, state="readonly", style="AF.TCombobox", font=("Microsoft YaHei UI", 8))
    wf_combo.pack(fill="x", pady=(0, 6))

    # Live status telemetry box
    live_lbl = tk.Label(body, text="状态：就绪", fg="#67e8f9", bg="#0f172a", font=("Microsoft YaHei UI", 8), anchor="w", padx=8, pady=5, wraplength=300, justify="left")
    live_lbl.pack(fill="x", pady=(0, 6))

    state: dict[str, Any] = {"run_id": "", "paused": False, "recording": False, "wf_id": initial_wf_id}

    def selected_wf_id() -> str:
        lbl = wf_var.get()
        return wf_map.get(lbl, state["wf_id"])

    def post_bg(path: str, payload: Optional[dict] = None, tip: str = ""):
        if tip:
            live_lbl.config(text=tip)

        def _go():
            try:
                httpx.post(f"{api_base}{path}", json=payload or {}, timeout=120.0)
            except Exception as e:
                root.after(0, lambda: live_lbl.config(text=f"错误: {str(e)[:42]}"))

        threading.Thread(target=_go, daemon=True).start()

    # Row 1: Run / Debug / Replay-Then-Record
    r1 = tk.Frame(body, bg="#090d16")
    r1.pack(fill="x", pady=2)
    tk.Button(
        r1, text="▶ 调试运行", command=lambda: post_bg(f"/api/workflows/{selected_wf_id()}/run", {"debug_mode": True, "pause_on_error": True}, "启动断点/出错暂停调试..."),
        bg="#0891b2", fg="#fff", activebackground="#06b6d4", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=(0, 3))
    tk.Button(
        r1, text="▶+● 跑完衔接录", command=lambda: post_bg(f"/api/workflows/{selected_wf_id()}/run", {"then_record": True, "record_options": {"record_delays": True, "capture_thumbnails": True}}, "先执行前置步骤，完成后自动进入录制..."),
        bg="#7c3aed", fg="#fff", activebackground="#8b5cf6", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=(3, 0))

    # Row 2: Live Debugger Step / Retry / Pause / Stop
    r2 = tk.Frame(body, bg="#090d16")
    r2.pack(fill="x", pady=2)
    tk.Button(
        r2, text="⏭ 单步", command=lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/step-over"),
        bg="#1e293b", fg="#67e8f9", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=(0, 2))
    tk.Button(
        r2, text="↻ 重试步", command=lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/retry-step"),
        bg="#1e293b", fg="#fbbf24", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=2)
    pause_btn = tk.Button(
        r2, text="⏸ 暂停", command=lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/{'resume' if state['paused'] else 'pause'}"),
        bg="#1e293b", fg="#e2e8f0", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2"
    )
    pause_btn.pack(side="left", fill="x", expand=True, padx=2)
    tk.Button(
        r2, text="⏹ 急停", command=lambda: post_bg("/api/runs/stop-all", tip="已发送紧急停止！"),
        bg="#be123c", fg="#fff", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=(2, 0))

    # Row 3: Quick Record & Screen Tools
    r3 = tk.Frame(body, bg="#090d16")
    r3.pack(fill="x", pady=2)
    rec_btn = tk.Button(
        r3, text="● 开始录制",
        command=lambda: post_bg("/api/tools/recorder/stop") if state["recording"] else post_bg("/api/tools/recorder/start", {"record_delays": True, "capture_thumbnails": True, "target_workflow_id": selected_wf_id()}),
        bg="#881337", fg="#fecdd3", relief="flat", font=("Microsoft YaHei UI", 8, "bold"), pady=4, cursor="hand2"
    )
    rec_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))

    def quick_pick():
        live_lbl.config(text="十字准星取点中...")
        def _go():
            try:
                res = httpx.post(f"{api_base}/api/tools/pick-point", timeout=120.0).json()
                if not res.get("cancelled"):
                    coord = f"({res['x']}, {res['y']})"
                    root.after(0, lambda: (root.clipboard_clear(), root.clipboard_append(f"{res['x']}, {res['y']}"), live_lbl.config(text=f"已取点并复制: {coord} {res.get('hex','')}")))
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    tk.Button(r3, text="🎯 取点", command=quick_pick, bg="#1e293b", fg="#e2e8f0", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2").pack(side="left", fill="x", expand=True, padx=2)
    tk.Button(r3, text="✂ 找图", command=lambda: post_bg("/api/tools/crop-region", {"save_as_template": True}, "框选找图模板..."), bg="#1e293b", fg="#e2e8f0", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2").pack(side="left", fill="x", expand=True, padx=2)
    tk.Button(
        r3, text="主界面", command=lambda: threading.Thread(target=lambda: activate_window(title_pattern="Runfold Studio", timeout_sec=1.5), daemon=True).start(),
        bg="#1e293b", fg="#67e8f9", relief="flat", font=("Microsoft YaHei UI", 8), pady=4, cursor="hand2"
    ).pack(side="left", fill="x", expand=True, padx=(3, 0))

    # Footer hint
    tk.Label(body, text="全局急停 F12 · 结束录制 ESC · 拖动顶栏可移位", fg="#64748b", bg="#090d16", font=("Microsoft YaHei UI", 7)).pack(anchor="w", pady=(4, 0))

    def poll_state():
        def _fetch():
            try:
                data = httpx.get(f"{api_base}/api/tools/widget-state", timeout=1.5).json()
                wfs = data.get("workflows", [])
                active_runs = data.get("active_runs", [])
                rec = data.get("recorder", {})
                pend_apr = int(data.get("pending_approvals", 0))

                def _apply():
                    # Sync workflow dropdown
                    labels = []
                    wf_map.clear()
                    for w in wfs:
                        lbl = f"{w['name'][:22]}"
                        wf_map[lbl] = w["id"]
                        labels.append(lbl)
                    wf_combo["values"] = labels
                    if not wf_var.get() and labels:
                        picked_lbl = next((k for k, v in wf_map.items() if v == state["wf_id"]), labels[0])
                        wf_var.set(picked_lbl)

                    state["recording"] = bool(rec.get("recording"))
                    rec_btn.config(text=f"■ 结束({rec.get('step_count', 0)}步)" if state["recording"] else "● 开始录制")

                    if active_runs:
                        ar = active_runs[0]
                        state["run_id"] = ar["run_id"]
                        state["paused"] = bool(ar.get("paused"))
                        pause_btn.config(text="▶ 继续" if state["paused"] else "⏸ 暂停")
                        reason = ar.get("paused_reason", "")
                        if reason == "error":
                            status_dot.config(fg="#f43f5e")
                            live_lbl.config(text=f"⚠ 出错暂停[{ar.get('current_step_name','')[:14]}]: {ar.get('last_error','')[:34]}", fg="#fda4af")
                        elif reason == "approval":
                            status_dot.config(fg="#a855f7")
                            live_lbl.config(text=f"📱 等待手机端审批/验证码 ({pend_apr}条待处理)...", fg="#d8b4fe")
                        elif state["paused"]:
                            status_dot.config(fg="#f59e0b")
                            live_lbl.config(text=f"⏸ 已暂停: {ar.get('current_step_name','')}", fg="#fde68a")
                        else:
                            status_dot.config(fg="#22d3ee")
                            live_lbl.config(text=f"▶ 执行中: {ar.get('current_step_name','')}", fg="#67e8f9")
                    else:
                        state["run_id"] = ""
                        state["paused"] = False
                        pause_btn.config(text="⏸ 暂停")
                        if state["recording"]:
                            status_dot.config(fg="#f43f5e")
                            live_lbl.config(text=f"● 录制中 · 已捕获 {rec.get('step_count',0)} 步 (按 ESC 结束)", fg="#fda4af")
                        elif pend_apr > 0:
                            status_dot.config(fg="#a855f7")
                            live_lbl.config(text=f"📱 有 {pend_apr} 条待处理审批任务", fg="#d8b4fe")
                        else:
                            status_dot.config(fg="#10b981")
                            live_lbl.config(text="状态：就绪 · 随时调试或衔接录制", fg="#94a3b8")

                root.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_fetch, daemon=True).start()
        root.after(550, poll_state)

    root.after(150, poll_state)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass


def run_overlay_cli(argv: list[str]) -> None:
    mode = argv[0] if len(argv) > 0 else "pick_point"
    if mode == "pick_point":
        _main_pick_point()
    elif mode == "pick_control":
        _main_pick_control(argv[1] if len(argv) > 1 else "0", argv[2] if len(argv) > 2 else "")
    elif mode == "pick_list":
        _main_pick_list(argv[1] if len(argv) > 1 else "0", argv[2] if len(argv) > 2 else "")
    elif mode == "highlight_rects":
        _main_highlight_rects(argv[1] if len(argv) > 1 else "")
    elif mode == "crop_region":
        _main_crop_region(argv[1] if len(argv) > 1 else "")
    elif mode == "hud":
        from app.core.overlay_ui import main_hud_light
        main_hud_light(
            argv[1] if len(argv) > 1 else "AutoForge",
            argv[2] if len(argv) > 2 else f"http://127.0.0.1:{SERVER_PORT}",
            argv[3] if len(argv) > 3 else "",
        )
    elif mode == "recorder_pill":
        from app.core.overlay_ui import main_recorder_pill_light
        main_recorder_pill_light(argv[1] if len(argv) > 1 else f"http://127.0.0.1:{SERVER_PORT}")
    elif mode == "toolbox":
        from app.core.overlay_ui import main_toolbox_light
        main_toolbox_light(
            argv[1] if len(argv) > 1 else f"http://127.0.0.1:{SERVER_PORT}",
            argv[2] if len(argv) > 2 else "",
        )


if __name__ == "__main__":
    run_overlay_cli(sys.argv[1:])
