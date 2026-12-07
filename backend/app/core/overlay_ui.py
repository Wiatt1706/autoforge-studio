"""
AutoForge Studio — Modern Google Material 3 Light Floating Overlays
====================================================================
- Instant Frame-1 render (lazy-imports httpx & Win32 helpers off main paint path)
- Native Win32 WS_EX_NOACTIVATE on Floating Recording Bar: clicking ANY tool button
  NEVER steals focus from the target app, so dropdown menus & context popups NEVER close!
- Seamless 1-Click `✂ 找图点`: freezes popup immediately, saves template, inserts `image_click`,
  AND clicks its exact center so the target app opens the next screen for seamless recording!
- Branch-Scoped Recording: Vision Patrol lets users pick whether subsequent recorded actions
  go into Main Flow, Normal Branch (ELSE), or Anomaly Branch (THEN), with a crisp exit pill!
"""
from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
from typing import Any, Optional

from app.core.input_engine import ensure_dpi_aware

# ---- Google Material 3 Light Surface Palette ----
G_WHITE = "#FFFFFF"
G_SURFACE = "#F8FAFC"
G_TONAL = "#F1F3F4"
G_HOVER = "#E8EAED"
G_BORDER = "#DADCE0"
G_INK = "#202124"
G_SEC = "#5F6368"
G_MUTED = "#80868B"

G_BLUE = "#1A73E8"
G_BLUE_HOVER = "#1557B0"
G_BLUE_TINT = "#E8F0FE"
G_BLUE_INK = "#1967D2"

G_GREEN_TINT = "#E6F4EA"
G_GREEN_INK = "#137333"
G_AMBER_TINT = "#FEF7E0"
G_AMBER_INK = "#B06000"
G_RED_TINT = "#FCE8E6"
G_RED_INK = "#C5221F"
G_PURPLE_TINT = "#F3E8FD"
G_PURPLE_INK = "#7627BB"

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000


def _apply_google_light_glass(win: Any, alpha: float = 0.97, no_activate: bool = False) -> int:
    """Apply Win11 light titlebar, native rounded corners, and optional WS_EX_NOACTIVATE."""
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


def _pill_btn(
    parent: Any,
    text: str,
    command: Any,
    fg: str = G_INK,
    bg: str = G_WHITE,
    hover_bg: str = G_TONAL,
    padx: int = 10,
    pady: int = 6,
    bold: bool = False,
    font_size: int = 8,
    border_color: str = "",
) -> Any:
    import tkinter as tk

    fnt = ("Microsoft YaHei UI", font_size, "bold" if bold else "normal")
    b = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover_bg,
        activeforeground=fg,
        relief="flat",
        bd=0,
        highlightthickness=1 if border_color else 0,
        highlightbackground=border_color or bg,
        font=fnt,
        padx=padx,
        pady=pady,
        cursor="hand2",
    )
    b.bind("<Enter>", lambda _e: b.config(bg=hover_bg))
    b.bind("<Leave>", lambda _e: b.config(bg=bg))
    return b


def main_hud_light(workflow_name: str, api_base: str, run_id: str) -> None:
    """Clean Google White minimal runtime execution pill HUD."""
    ensure_dpi_aware()
    import tkinter as tk

    root = tk.Tk()
    root.title("AutoForge 运行中")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=G_WHITE)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    hud_w, hud_h = 396, 80
    root.geometry(f"{hud_w}x{hud_h}+{sw - hud_w - 22}+{sh - hud_h - 66}")

    frame = tk.Frame(root, bg=G_WHITE, highlightbackground=G_BORDER, highlightthickness=1)
    frame.pack(fill="both", expand=True)

    drag_pos = {"x": 0, "y": 0}
    frame.bind("<Button-1>", lambda e: drag_pos.update(x=e.x, y=e.y))
    frame.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag_pos['x']}+{root.winfo_y() + e.y - drag_pos['y']}"))

    top_row = tk.Frame(frame, bg=G_WHITE)
    top_row.pack(fill="x", padx=12, pady=(8, 2))
    dot_lbl = tk.Label(top_row, text="●", fg=G_BLUE, bg=G_WHITE, font=("Segoe UI", 10, "bold"))
    dot_lbl.pack(side="left")
    tk.Label(top_row, text=f" {workflow_name[:22]}", fg=G_INK, bg=G_WHITE, font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
    timer_lbl = tk.Label(top_row, text="0.0s", fg=G_MUTED, bg=G_WHITE, font=("Consolas", 9))
    timer_lbl.pack(side="right")

    bot_row = tk.Frame(frame, bg=G_WHITE)
    bot_row.pack(fill="x", padx=12, pady=(2, 8))
    step_lbl = tk.Label(bot_row, text="准备启动...", fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8), anchor="w")
    step_lbl.pack(side="left", fill="x", expand=True)

    state = {"paused": False, "start": time.time()}

    def post_action(action: str):
        def _go():
            import httpx
            try:
                httpx.post(f"{api_base}/api/runs/{run_id}/{action}", timeout=2.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    _pill_btn(bot_row, "停止 F12", lambda: post_action("stop"), fg=G_RED_INK, bg=G_RED_TINT, hover_bg="#FAD2CF", bold=True, padx=8, pady=2).pack(side="right")
    _pill_btn(bot_row, "单步", lambda: post_action("step-over"), fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", padx=7, pady=2).pack(side="right", padx=(0, 4))
    pause_btn = _pill_btn(bot_row, "暂停", lambda: post_action("resume" if state["paused"] else "pause"), fg=G_INK, bg=G_TONAL, hover_bg=G_HOVER, padx=7, pady=2)
    pause_btn.pack(side="right", padx=(4, 4))

    _apply_google_light_glass(root, alpha=0.96, no_activate=True)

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
                    dot_lbl.config(fg=G_AMBER_INK if p else G_BLUE)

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


def main_recorder_pill_light(api_base: str) -> None:
    """
    Instant-launch, non-focus-stealing (WS_EX_NOACTIVATE) Google Material 3 White Recording Pill Bar.
    All tool dialogs feature seamless immediate live execution & branch-scoped recording!
    """
    ensure_dpi_aware()
    import tkinter as tk
    from tkinter import ttk

    user32 = ctypes.windll.user32

    root = tk.Tk()
    root.title("AutoForge 录制控制条")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=G_WHITE)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    dpi = max(1.0, min(2.2, root.winfo_fpixels("1i") / 96.0))

    # Crisp pure-white elevated Google bar with 1px light border
    frame = tk.Frame(root, bg=G_WHITE, highlightbackground=G_BORDER, highlightthickness=1)
    frame.pack(fill="both", expand=True)

    drag_pos = {"x": 0, "y": 0}
    def _start_drag(e):
        drag_pos["x"], drag_pos["y"] = e.x, e.y
    def _do_drag(e):
        root.geometry(f"+{root.winfo_x() + e.x - drag_pos['x']}+{root.winfo_y() + e.y - drag_pos['y']}")
    frame.bind("<Button-1>", _start_drag)
    frame.bind("<B1-Motion>", _do_drag)

    # Status dot + step count
    dot = tk.Label(frame, text="●", fg="#EA4335", bg=G_WHITE, font=("Segoe UI", 10, "bold"))
    dot.pack(side="left", padx=(12, 4))

    info_lbl = tk.Label(frame, text="录制 · 0步", fg=G_INK, bg=G_WHITE, font=("Microsoft YaHei UI", 9, "bold"), anchor="w")
    info_lbl.pack(side="left", padx=(0, 6))
    info_lbl.bind("<Button-1>", _start_drag)
    info_lbl.bind("<B1-Motion>", _do_drag)

    # Dynamic active branch pill (only shown when recording inside a condition_if THEN/ELSE branch!)
    branch_frame = tk.Frame(frame, bg=G_WHITE)
    branch_btn = _pill_btn(branch_frame, "", lambda: exit_branch(), fg=G_GREEN_INK, bg=G_GREEN_TINT, hover_bg="#CEEAD6", padx=8, pady=4, bold=True, font_size=8)
    branch_btn.pack(side="left", padx=(0, 4))

    tk.Frame(frame, bg="#E8EAED", width=1).pack(side="left", fill="y", pady=9, padx=(2, 6))

    state: dict[str, Any] = {
        "paused": False,
        "blink": True,
        "modal_open": False,
        "last_target_hwnd": 0,
        "last_click_xy": None,
        "own_hwnd": 0,
        "poll_busy": False,
        "active_scope": None,
        "client": None,
    }

    def _get_client():
        if state["client"] is None:
            import httpx
            state["client"] = httpx.Client(base_url=api_base, timeout=4.0)
        return state["client"]

    def _restore_target_window():
        hwnd = state.get("last_target_hwnd")
        if hwnd:
            try:
                from app.core.window_engine import activate_window
                activate_window(hwnd=hwnd, timeout_sec=0.6)
                time.sleep(0.06)
            except Exception:
                pass

    def post_bg(path: str, payload: Optional[dict] = None):
        def _go():
            try:
                _get_client().post(path, json=payload or {}, timeout=12.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    def exit_branch():
        post_bg("/api/tools/recorder/scope", {"branch": "main"})

    def pause_for_modal():
        state["modal_open"] = True
        post_bg("/api/tools/recorder/pause")

    def resume_after_modal(restore_win: bool = True):
        state["modal_open"] = False
        def _go():
            if restore_win:
                _restore_target_window()
            try:
                _get_client().post("/api/tools/recorder/resume", timeout=2.0)
            except Exception:
                pass
        threading.Thread(target=_go, daemon=True).start()

    def refit_bar():
        root.update_idletasks()
        bw = max(int(860 * dpi), root.winfo_reqwidth() + int(16 * dpi))
        bh = max(int(44 * dpi), root.winfo_reqheight() + 4)
        cur_x = root.winfo_x()
        cur_y = root.winfo_y()
        if cur_x <= 0 and cur_y <= 0:
            cur_x = max(10, (sw - bw) // 2)
            cur_y = 14
        root.geometry(f"{bw}x{bh}+{cur_x}+{cur_y}")

    def create_google_modal(title: str, subtitle: str = "") -> tuple[tk.Toplevel, tk.Frame, tk.Frame]:
        dlg = tk.Toplevel(root)
        dlg.withdraw()
        dlg.title(title)
        dlg.attributes("-topmost", True)
        dlg.configure(bg=G_WHITE)
        dlg.resizable(True, True)

        # Clean Google Dialog Header
        hdr = tk.Frame(dlg, bg=G_WHITE)
        hdr.pack(side="top", fill="x", padx=20, pady=(16, 10))
        tk.Label(hdr, text=title, fg=G_INK, bg=G_WHITE, font=("Microsoft YaHei UI", 11, "bold"), anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(hdr, text=subtitle, fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8), anchor="w", wraplength=520, justify="left").pack(fill="x", pady=(3, 0))
        tk.Frame(dlg, bg="#E8EAED", height=1).pack(side="top", fill="x")

        # Pinned Google Light Footer
        footer = tk.Frame(dlg, bg=G_SURFACE, highlightbackground="#E8EAED", highlightthickness=1)
        footer.pack(side="bottom", fill="x")

        body = tk.Frame(dlg, bg=G_WHITE)
        body.pack(side="top", fill="both", expand=True, padx=20, pady=14)
        return dlg, body, footer

    def show_modal(dlg: tk.Toplevel, min_w: int = 540):
        dlg.update_idletasks()
        rw = max(int(min_w * dpi), dlg.winfo_reqwidth() + int(28 * dpi))
        rh = min(sh - int(96 * dpi), dlg.winfo_reqheight() + int(22 * dpi))
        mx = max(12, (sw - rw) // 2)
        my = max(int(68 * dpi), min(int(92 * dpi), (sh - rh) // 2))
        dlg.geometry(f"{rw}x{rh}+{mx}+{my}")
        dlg.deiconify()
        _apply_google_light_glass(dlg, alpha=0.98, no_activate=False)
        dlg.lift()
        dlg.focus_force()

    def make_input(parent: tk.Frame, label: str, default: str = "") -> tk.StringVar:
        row = tk.Frame(parent, bg=G_WHITE)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8, "bold"), width=13, anchor="w").pack(side="left")
        var = tk.StringVar(value=default)
        tk.Entry(
            row, textvariable=var, bg=G_SURFACE, fg=G_INK, insertbackground=G_BLUE,
            relief="flat", highlightbackground=G_BORDER, highlightcolor=G_BLUE, highlightthickness=1,
            font=("Microsoft YaHei UI", 9)
        ).pack(side="left", fill="x", expand=True, ipady=4, ipadx=6)
        return var

    def make_target_xy_card(parent: tk.Frame, dlg: tk.Toplevel, label_prefix: str = "填入位置"):
        init_xy = state.get("last_click_xy")
        tgt: dict[str, Optional[int]] = {
            "x": int(init_xy[0]) if init_xy else None,
            "y": int(init_xy[1]) if init_xy else None,
        }
        card = tk.Frame(parent, bg=G_SURFACE, highlightbackground="#E2E8F0", highlightthickness=1)
        card.pack(fill="x", pady=5)

        def _fmt():
            if tgt["x"] is not None and tgt["y"] is not None:
                return f"🎯 {label_prefix}：自动锁定上次点击处 ({tgt['x']}, {tgt['y']})"
            return f"🎯 {label_prefix}：当前光标处（多段输入框可点右侧精确定点）"

        lbl = tk.Label(card, text=_fmt(), fg=G_INK, bg=G_SURFACE, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=8)
        lbl.pack(side="left", fill="x", expand=True)

        def pick_target():
            dlg.withdraw()
            root.withdraw()
            def _work():
                try:
                    res = _get_client().post("/api/tools/pick-point", timeout=120.0).json()
                    if not res.get("cancelled"):
                        tgt["x"], tgt["y"] = int(res["x"]), int(res["y"])
                        root.after(0, lambda: lbl.config(text=_fmt(), fg=G_GREEN_INK))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_work, daemon=True).start()

        _pill_btn(card, "重选位置", pick_target, fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", padx=10, pady=4, bold=True).pack(side="right", padx=8, pady=5)
        return tgt

    # ---- DIRECT 1-CLICK SEAMLESS IMAGE-CLICK (NEVER CLOSES DROPDOWNS / POPUPS!) ----
    def quick_image_click_now():
        """1-Click instant freeze -> crop icon/menu -> insert `image_click` -> IMMEDIATELY click center -> resume recording!"""
        if state["modal_open"]:
            return
        state["modal_open"] = True
        info_lbl.config(text="框选要点击的图标...", fg=G_BLUE_INK)

        def _work():
            try:
                _get_client().post("/api/tools/recorder/pause", timeout=2.0)
                # Hide ONLY our bar briefly without activating target window so dropdown stays open!
                root.after(0, root.withdraw)
                time.sleep(0.04)
                res = _get_client().post("/api/tools/crop-region", json={"save_as_template": True}, timeout=120.0).json()
                root.after(0, root.deiconify)
                if not res.get("cancelled") and res.get("filename") and res.get("region"):
                    fn = str(res["filename"])
                    rg = res["region"]
                    cx = int(rg["left"]) + int(rg["width"]) // 2
                    cy = int(rg["top"]) + int(rg["height"]) // 2
                    step = {
                        "name": f"✂ 找图点击「{fn.replace('.png', '')}」",
                        "type": "image_click",
                        "params": {"template": fn, "confidence": 0.82, "timeout_sec": 8, "button": "left", "clicks": 1},
                    }
                    # Insert AND immediately click the exact cropped center so target app opens next page seamlessly!
                    _get_client().post(
                        "/api/tools/recorder/insert-step",
                        json={"steps": [step], "live_click_only": True, "live_click_x": cx, "live_click_y": cy},
                        timeout=10.0,
                    )
            except Exception:
                root.after(0, root.deiconify)
            finally:
                state["modal_open"] = False
                try:
                    _get_client().post("/api/tools/recorder/resume", timeout=2.0)
                except Exception:
                    pass
                root.after(0, lambda: info_lbl.config(fg=G_INK))

        threading.Thread(target=_work, daemon=True).start()

    # ---- 1. Vision Patrol / OCR Click / Image Click Wizard (WITH BRANCH-SCOPED RECORDING!) ----
    def open_vision_patrol_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_google_modal(
            "智能视觉巡检与识字点击",
            "录制中无缝插入离线识字巡检、异常手机决策或找字/找图点击，支持直接进入条件分支继续录制",
        )

        # Clean Google Material 3 Segmented Tabs
        mode_var = tk.StringVar(value="patrol")
        seg_wrap = tk.Frame(body, bg=G_TONAL, padx=4, pady=4)
        seg_wrap.pack(fill="x", pady=(0, 12))
        tab_btns: dict[str, tk.Button] = {}
        content_box = tk.Frame(body, bg=G_WHITE)
        content_box.pack(fill="both", expand=True)

        # Tab 1: OCR Patrol + Anomaly Mobile Decision + Branch Target Selector!
        f_patrol = tk.Frame(content_box, bg=G_WHITE)
        patrol_reg: dict[str, Any] = {"region": None}

        reg_card = tk.Frame(f_patrol, bg=G_SURFACE, highlightbackground="#E2E8F0", highlightthickness=1)
        reg_card.pack(fill="x", pady=(0, 8))
        reg_lbl = tk.Label(reg_card, text="📷 巡检区域：整个屏幕（可点右侧框选局部区域更精准）", fg=G_INK, bg=G_SURFACE, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=8)
        reg_lbl.pack(side="left", fill="x", expand=True)

        ocr_preview = tk.Label(f_patrol, text="", fg=G_SEC, bg=G_BLUE_TINT, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=6, wraplength=500, justify="left")

        def pick_patrol_reg():
            dlg.withdraw()
            root.withdraw()
            def _w():
                try:
                    res = _get_client().post("/api/tools/crop-region", json={"save_as_template": False}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("region"):
                        rg = res["region"]
                        patrol_reg["region"] = rg
                        root.after(0, lambda: reg_lbl.config(text=f"✓ 已框选巡检区域：({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg=G_GREEN_INK))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_w, daemon=True).start()

        def preview_ocr():
            ocr_preview.config(text="⚡ 正在离线识字读取当前画面...", fg=G_BLUE_INK, bg=G_BLUE_TINT)
            ocr_preview.pack(fill="x", pady=(0, 8))
            dlg.withdraw()
            root.withdraw()
            def _w():
                try:
                    time.sleep(0.08)
                    res = _get_client().post("/api/tools/vision/ocr-scan", json={"region": patrol_reg["region"]}, timeout=25.0).json()
                    txt = (res.get("full_text") or "").replace("\n", " / ").strip()
                    cnt = int(res.get("count", 0))
                    msg = f"⚡ 实时识字 ({cnt}段)：{txt[:160]}" if txt else "⚡ 当前区域未识别到文字，可调整框选范围"
                    root.after(0, lambda: ocr_preview.config(text=msg, fg=G_GREEN_INK if txt else G_AMBER_INK, bg=G_GREEN_TINT if txt else G_AMBER_TINT))
                except Exception as e:
                    root.after(0, lambda: ocr_preview.config(text=f"识字失败：{str(e)[:80]}", fg=G_RED_INK, bg=G_RED_TINT))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_w, daemon=True).start()

        _pill_btn(reg_card, "⚡ 试读画面", preview_ocr, fg=G_GREEN_INK, bg=G_GREEN_TINT, hover_bg="#CEEAD6", padx=9, pady=4, bold=True).pack(side="right", padx=(2, 8), pady=5)
        _pill_btn(reg_card, "✂ 框选区域", pick_patrol_reg, fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", padx=9, pady=4, bold=True).pack(side="right", padx=2, pady=5)

        kw_var = make_input(f_patrol, "异常关键词:", "异常, 失败, 断开, Error, Timeout")
        opts_var = make_input(f_patrol, "手机决策按钮:", "立即重试恢复, 忽略继续, 停止任务")

        # ---- KEY UX UPGRADE: Explicit Branch Routing After Insert! ----
        branch_card = tk.Frame(f_patrol, bg=G_SURFACE, highlightbackground="#D2E3FC", highlightthickness=1, padx=12, pady=10)
        branch_card.pack(fill="x", pady=(8, 2))
        tk.Label(branch_card, text="🧭 插入判断后，接下来你录制的步骤要放在哪条分支？", fg=G_INK, bg=G_SURFACE, font=("Microsoft YaHei UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 5))

        next_branch = tk.StringVar(value="main")
        branch_choices = [
            ("main", "继续录主流程（最省心 · 正常直接往下走，发现异常先暂停发手机决策）"),
            ("else", "进入「正常分支」继续录（仅画面未发现异常时才执行后续操作）"),
            ("then", "进入「异常分支」继续录（仅发现异常时才执行后续操作，如自动点重试）"),
        ]
        for bval, blbl in branch_choices:
            tk.Radiobutton(
                branch_card, text=blbl, variable=next_branch, value=bval,
                bg=G_SURFACE, fg=G_INK, selectcolor=G_WHITE, activebackground=G_SURFACE,
                font=("Microsoft YaHei UI", 8), anchor="w"
            ).pack(fill="x", pady=1)

        # Tab 2: OCR Find Text & Click (Seamless Live Click ON by default!)
        f_ocr_click = tk.Frame(content_box, bg=G_WHITE)
        ocr_q_var = make_input(f_ocr_click, "要找的文字:", "")
        ocr_exact = tk.BooleanVar(value=False)
        ocr_live = tk.BooleanVar(value=True)
        r_oc = tk.Frame(f_ocr_click, bg=G_WHITE)
        r_oc.pack(fill="x", pady=6)
        tk.Checkbutton(r_oc, text="插入后立刻执行一次点击（无缝衔接下一步录制）", variable=ocr_live, bg=G_WHITE, fg=G_BLUE_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8, "bold")).pack(side="left")
        tk.Checkbutton(r_oc, text="严格全字匹配", variable=ocr_exact, bg=G_WHITE, fg=G_SEC, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=12)

        # Tab 3: Crop Image & Click (Seamless Live Click ON by default!)
        f_img_click = tk.Frame(content_box, bg=G_WHITE)
        img_holder: dict[str, Any] = {"filename": "", "region": None}
        img_card = tk.Frame(f_img_click, bg=G_SURFACE, highlightbackground="#E2E8F0", highlightthickness=1)
        img_card.pack(fill="x", pady=6)
        img_lbl = tk.Label(img_card, text="🎯 尚未框选目标图标（点击右侧框选，插入后将自动点击该位置无缝继续录）", fg=G_SEC, bg=G_SURFACE, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=10, wraplength=410, justify="left")
        img_lbl.pack(side="left", fill="x", expand=True)

        def crop_img():
            dlg.withdraw()
            root.withdraw()
            def _w():
                try:
                    res = _get_client().post("/api/tools/crop-region", json={"save_as_template": True}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("filename"):
                        img_holder["filename"] = res["filename"]
                        img_holder["region"] = res.get("region")
                        root.after(0, lambda: img_lbl.config(text=f"✓ 已捕获图标模板：{res['filename']} ({res.get('width',0)}×{res.get('height',0)})", fg=G_GREEN_INK))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_w, daemon=True).start()

        _pill_btn(img_card, "✂ 框选目标图标", crop_img, fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", padx=12, pady=6, bold=True).pack(side="right", padx=8, pady=6)
        img_live = tk.BooleanVar(value=True)
        tk.Checkbutton(f_img_click, text="插入后立刻点击框选中心位置（自动进入下一页，无缝衔接继续录）", variable=img_live, bg=G_WHITE, fg=G_BLUE_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8, "bold")).pack(anchor="w", pady=4)

        def switch_tab(key: str):
            mode_var.set(key)
            for k, b in tab_btns.items():
                active = k == key
                b.config(bg=G_WHITE if active else G_TONAL, fg=G_BLUE_INK if active else G_SEC)
            for f in (f_patrol, f_ocr_click, f_img_click):
                f.pack_forget()
            (f_patrol if key == "patrol" else (f_ocr_click if key == "ocr_click" else f_img_click)).pack(fill="both", expand=True)

        for key, label in [("patrol", "👁️ 异常巡检 + 手机决策"), ("ocr_click", "📝 找字并点击"), ("img_click", "✂ 找图并点击")]:
            b = tk.Button(seg_wrap, text=label, command=lambda k=key: switch_tab(k), bg=G_TONAL, fg=G_SEC, relief="flat", bd=0, font=("Microsoft YaHei UI", 8, "bold"), padx=12, pady=6, cursor="hand2")
            b.pack(side="left", fill="x", expand=True, padx=2)
            tab_btns[key] = b

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            m = mode_var.get()
            steps_to_add: list[dict[str, Any]] = []
            enter_branch = ""
            branch_label = ""
            live_click_only = False
            live_cx = live_cy = None

            if m == "patrol":
                kws = [k.strip() for k in kw_var.get().replace("，", ",").split(",") if k.strip()] or ["异常", "失败", "Error"]
                opts = [o.strip() for o in opts_var.get().replace("，", ",").split(",") if o.strip()] or ["立即重试", "继续运行", "停止任务"]
                rg = patrol_reg["region"]
                steps_to_add.append({
                    "name": "👁️ 离线识字巡检" + ("（局部区域）" if rg else "（全屏）"),
                    "type": "ocr_read",
                    "params": {"window_title": "", "region": rg, "save_to": "screen_text"},
                })
                expr = f"any(k in str(vars.get('screen_text', '')) for k in {kws!r})"
                steps_to_add.append({
                    "name": f"判断异常关键字 ({'/'.join(kws[:3])})",
                    "type": "condition_if",
                    "params": {"expression": expr},
                    "children": [
                        {"name": "截取异常现场留档", "type": "screenshot", "params": {"window_title": "", "region": rg, "filename": "", "save_to": "alert_shot"}},
                        {
                            "name": "📱 异常手机决策",
                            "type": "human_approval",
                            "params": {
                                "title": "⚠ 视觉巡检发现异常",
                                "prompt": "画面检测到异常关键字，请查看截图并指示处理方式",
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
                        {"name": "巡检正常 · 记录日志", "type": "log_message", "params": {"message": "视觉巡检正常，未发现异常", "level": "success"}}
                    ],
                })
                b_choice = next_branch.get()
                if b_choice in ("then", "else"):
                    enter_branch = b_choice
                    branch_label = "异常分支" if b_choice == "then" else "正常分支"
            elif m == "ocr_click":
                q = ocr_q_var.get().strip()
                if not q:
                    return
                steps_to_add.append({
                    "name": f"📝 找字点击「{q}」",
                    "type": "ocr_click",
                    "params": {"query": q, "exact": bool(ocr_exact.get()), "use_regex": False, "timeout_sec": 8, "window_title": "", "button": "left", "clicks": 1},
                })
            else:
                if not img_holder["filename"]:
                    return
                fn = img_holder["filename"]
                steps_to_add.append({
                    "name": f"✂ 找图点击「{fn.replace('.png', '')}」",
                    "type": "image_click",
                    "params": {"template": fn, "confidence": 0.82, "timeout_sec": 8, "button": "left", "clicks": 1},
                })
                if img_live.get() and img_holder.get("region"):
                    rg = img_holder["region"]
                    live_click_only = True
                    live_cx = int(rg["left"]) + int(rg["width"]) // 2
                    live_cy = int(rg["top"]) + int(rg["height"]) // 2

            dlg.destroy()

            def _inject():
                try:
                    _restore_target_window()
                    _get_client().post(
                        "/api/tools/recorder/insert-step",
                        json={
                            "steps": steps_to_add,
                            "enter_branch": enter_branch,
                            "branch_label": branch_label,
                            "live_click_only": live_click_only,
                            "live_click_x": live_cx,
                            "live_click_y": live_cy,
                        },
                        timeout=10.0,
                    )
                    if m == "ocr_click" and ocr_live.get():
                        time.sleep(0.08)
                        from app.core.vision_engine import VisionEngine
                        VisionEngine().click_text(query=ocr_q_var.get().strip(), exact=bool(ocr_exact.get()), timeout_sec=3.0)
                except Exception:
                    pass
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=False))

            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)

        f_pad = tk.Frame(footer, bg=G_SURFACE)
        f_pad.pack(fill="x", padx=20, pady=12)
        _pill_btn(f_pad, "取消", on_close, fg=G_SEC, bg=G_SURFACE, hover_bg=G_TONAL, padx=14, pady=6).pack(side="left")
        _pill_btn(f_pad, "✓ 插入并继续录制", on_submit, fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, padx=18, pady=7, bold=True).pack(side="right")

        switch_tab("patrol")
        show_modal(dlg, min_w=560)

    # ---- 2. Data Pool Smart Filler (Google White) ----
    def open_pool_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_google_modal(
            "填入数据池动态值",
            "自动从消费型数据池取出下一条数据并立即填入目标输入框，无缝衔接继续录",
        )

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("G.TCombobox", fieldbackground=G_SURFACE, background=G_WHITE, foreground=G_INK, bordercolor=G_BORDER)

        pools_data: list[dict[str, Any]] = []
        pool_var = tk.StringVar(value="正在加载数据池...")
        field_var = tk.StringVar(value="（整条纯文本值）")

        r1 = tk.Frame(body, bg=G_WHITE)
        r1.pack(fill="x", pady=4)
        tk.Label(r1, text="选择数据池:", fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8, "bold"), width=13, anchor="w").pack(side="left")
        pool_combo = ttk.Combobox(r1, textvariable=pool_var, state="readonly", style="G.TCombobox", font=("Microsoft YaHei UI", 9))
        pool_combo.pack(side="left", fill="x", expand=True)

        r2 = tk.Frame(body, bg=G_WHITE)
        r2.pack(fill="x", pady=4)
        tk.Label(r2, text="选择字段:", fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8, "bold"), width=13, anchor="w").pack(side="left")
        field_combo = ttk.Combobox(r2, textvariable=field_var, state="readonly", style="G.TCombobox", font=("Microsoft YaHei UI", 9))
        field_combo.pack(side="left", fill="x", expand=True)

        sample_lbl = tk.Label(body, text="示例预览：加载中...", fg=G_BLUE_INK, bg=G_BLUE_TINT, font=("Consolas", 8), anchor="w", padx=10, pady=7)
        sample_lbl.pack(fill="x", pady=6)

        tgt_xy = make_target_xy_card(body, dlg, "填入目标框")

        insert_pop = tk.BooleanVar(value=True)
        live_type = tk.BooleanVar(value=True)
        clear_bf = tk.BooleanVar(value=False)
        press_ent = tk.BooleanVar(value=False)
        r_chk = tk.Frame(body, bg=G_WHITE)
        r_chk.pack(fill="x", pady=4)
        tk.Checkbutton(r_chk, text="先取下一条（本条首次）", variable=insert_pop, bg=G_WHITE, fg=G_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Checkbutton(r_chk, text="立刻填入继续录", variable=live_type, bg=G_WHITE, fg=G_BLUE_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8, "bold")).pack(side="left", padx=8)
        tk.Checkbutton(r_chk, text="清空原内容", variable=clear_bf, bg=G_WHITE, fg=G_SEC, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=4)
        tk.Checkbutton(r_chk, text="回车", variable=press_ent, bg=G_WHITE, fg=G_SEC, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left")

        def current_pool() -> Optional[dict[str, Any]]:
            idx = pool_combo.current()
            if 0 <= idx < len(pools_data):
                return pools_data[idx]
            return pools_data[0] if pools_data else None

        def update_preview(_e=None):
            p = current_pool()
            if not p:
                return
            sv = p.get("sample_value")
            fld = field_var.get()
            if isinstance(sv, dict) and fld and fld != "（整条纯文本值）":
                val = sv.get(fld, "")
                sample_lbl.config(text=f"将填入字段 {{{{pool_item.{fld}}}}}  →  示例值：{str(val)[:56]}")
            else:
                sample_lbl.config(text=f"将填入 {{{{pool_item}}}}  →  示例值：{str(sv or '')[:56]}")

        def on_pool_selected(_e=None):
            p = current_pool()
            if not p:
                return
            fields = p.get("fields") or []
            if fields:
                field_combo["values"] = fields
                field_var.set(fields[0])
            else:
                field_combo["values"] = ["（整条纯文本值）"]
                field_var.set("（整条纯文本值）")
            update_preview()

        pool_combo.bind("<<ComboboxSelected>>", on_pool_selected)
        field_combo.bind("<<ComboboxSelected>>", update_preview)

        def load_pools():
            try:
                ctx = _get_client().get("/api/tools/recorder/context-data", timeout=4.0).json()
                pls = ctx.get("pools") or []
                def _apply():
                    pools_data.clear()
                    pools_data.extend(pls)
                    if not pools_data:
                        pool_combo["values"] = ["（请先在「协作与数据」创建数据池）"]
                        pool_var.set("（请先在「协作与数据」创建数据池）")
                        sample_lbl.config(text="当前尚无数据池，可先在主界面新建后使用", fg=G_AMBER_INK, bg=G_AMBER_TINT)
                        return
                    pool_combo["values"] = [f"{p['name']}（剩余 {p['available']}/{p['total']}）" for p in pools_data]
                    pool_combo.current(0)
                    on_pool_selected()
                root.after(0, _apply)
            except Exception:
                pass
        threading.Thread(target=load_pools, daemon=True).start()

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            p = current_pool()
            if not p:
                on_close()
                return
            fld = field_var.get()
            use_field = fld and fld != "（整条纯文本值）"
            tpl = f"{{{{pool_item.{fld}}}}}" if use_field else "{{pool_item}}"
            steps_to_add: list[dict[str, Any]] = []
            if insert_pop.get():
                steps_to_add.append({
                    "name": f"📦 取数据池「{p['name']}」下一条",
                    "type": "pool_pop",
                    "params": {"pool_id": p["id"], "save_to": "pool_item", "on_empty": "skip_remaining"},
                })
            steps_to_add.append({
                "name": f"填入数据 {tpl}",
                "type": "text_input",
                "params": {
                    "text": tpl,
                    "mode": "auto",
                    "click_x": tgt_xy["x"],
                    "click_y": tgt_xy["y"],
                    "clear_before": bool(clear_bf.get()),
                    "press_enter": bool(press_ent.get()),
                },
            })
            live_txt = ""
            if live_type.get():
                sv = p.get("sample_value")
                if isinstance(sv, dict) and use_field:
                    live_txt = str(sv.get(fld, ""))
                elif sv is not None and not isinstance(sv, (dict, list)):
                    live_txt = str(sv)

            dlg.destroy()
            def _inject():
                try:
                    if live_txt:
                        _restore_target_window()
                    _get_client().post(
                        "/api/tools/recorder/insert-step",
                        json={
                            "steps": steps_to_add,
                            "live_type_text": live_txt,
                            "live_click_x": tgt_xy["x"],
                            "live_click_y": tgt_xy["y"],
                            "live_clear_before": bool(clear_bf.get()),
                            "live_press_enter": bool(press_ent.get()),
                        },
                        timeout=10.0,
                    )
                except Exception:
                    pass
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=not bool(live_txt)))
            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)
        f_pad = tk.Frame(footer, bg=G_SURFACE)
        f_pad.pack(fill="x", padx=20, pady=12)
        _pill_btn(f_pad, "取消", on_close, fg=G_SEC, bg=G_SURFACE, hover_bg=G_TONAL, padx=14, pady=6).pack(side="left")
        _pill_btn(f_pad, "✓ 插入并立即填入", on_submit, fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, padx=18, pady=7, bold=True).pack(side="right")
        show_modal(dlg, min_w=540)

    # ---- 3. Remote Mobile Assistance / Screenshot Feedback (Google White) ----
    def open_approval_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_google_modal(
            "手机截图协助与自动反写",
            "截取当前局部画面发给手机，你在手机回复内容后立即自动写进目标框并无缝继续录",
        )

        title_var = make_input(body, "协助标题:", "请查看截图并回复")
        prompt_var = make_input(body, "手机提示语:", "请查看截图并在手机回复验证码或处理内容")

        apr_type = tk.StringVar(value="text_input")
        r_m = tk.Frame(body, bg=G_WHITE)
        r_m.pack(fill="x", pady=5)
        tk.Label(r_m, text="手机反馈形式:", fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8, "bold"), width=13, anchor="w").pack(side="left")
        for val, text in [("text_input", "回复文字反写"), ("click_point", "点图回传坐标"), ("confirm", "仅批准/拒绝")]:
            tk.Radiobutton(r_m, text=text, variable=apr_type, value=val, bg=G_WHITE, fg=G_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=4)

        cap_state: dict[str, Any] = {"mode": "full_screen", "region": None}
        cap_card = tk.Frame(body, bg=G_SURFACE, highlightbackground="#E2E8F0", highlightthickness=1)
        cap_card.pack(fill="x", pady=5)
        cap_lbl = tk.Label(cap_card, text="📷 截图范围：全屏（推荐点右侧框选清晰局部区域）", fg=G_INK, bg=G_SURFACE, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=8)
        cap_lbl.pack(side="left", fill="x", expand=True)

        def do_crop():
            dlg.withdraw()
            root.withdraw()
            def _w():
                try:
                    res = _get_client().post("/api/tools/crop-region", json={"save_as_template": False}, timeout=120.0).json()
                    if not res.get("cancelled") and res.get("region"):
                        rg = res["region"]
                        cap_state["mode"] = "region"
                        cap_state["region"] = rg
                        root.after(0, lambda: cap_lbl.config(text=f"✓ 已框选区域：({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg=G_GREEN_INK))
                finally:
                    root.after(0, lambda: (root.deiconify(), dlg.deiconify(), dlg.lift()))
            threading.Thread(target=_w, daemon=True).start()

        _pill_btn(cap_card, "✂ 框选截图区域", do_crop, fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", padx=10, pady=4, bold=True).pack(side="right", padx=8, pady=5)

        tgt_xy = make_target_xy_card(body, dlg, "手机回复反写位置")
        clear_bf = tk.BooleanVar(value=False)
        press_ent = tk.BooleanVar(value=False)
        r_c = tk.Frame(body, bg=G_WHITE)
        r_c.pack(fill="x", pady=2)
        tk.Checkbutton(r_c, text="反写前清空输入框", variable=clear_bf, bg=G_WHITE, fg=G_SEC, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Checkbutton(r_c, text="反写后自动回车", variable=press_ent, bg=G_WHITE, fg=G_SEC, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=12)

        status_lbl = tk.Label(body, text="💡 点右下角「📱 立即发手机试跑」：现在就推送给手机，回复后自动填入并接着录！", fg=G_BLUE_INK, bg=G_BLUE_TINT, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=7, wraplength=500, justify="left")
        status_lbl.pack(fill="x", pady=(6, 0))

        waiting_live = {"active": False}

        def on_close(_e=None):
            if waiting_live["active"]:
                post_bg("/api/tools/recorder/cancel-live-approval")
            dlg.destroy()
            resume_after_modal()

        def on_insert_only():
            t = apr_type.get()
            step = {
                "name": f"📱 {title_var.get().strip() or '手机截图协助'}",
                "type": "human_approval",
                "params": {
                    "title": title_var.get().strip() or "请查看截图并回复",
                    "prompt": prompt_var.get().strip(),
                    "approval_type": t,
                    "capture_mode": cap_state["mode"],
                    "region": cap_state["region"],
                    "save_to": "client_feedback",
                    "auto_type_desktop": t == "text_input",
                    "auto_click_point": t == "click_point",
                    "target_x": tgt_xy["x"],
                    "target_y": tgt_xy["y"],
                    "clear_before": bool(clear_bf.get()),
                    "press_enter": bool(press_ent.get()),
                    "timeout_sec": 300,
                    "on_reject": "fail",
                },
            }
            dlg.destroy()
            def _go():
                try:
                    _get_client().post("/api/tools/recorder/insert-step", json={"steps": [step]}, timeout=10.0)
                finally:
                    root.after(0, resume_after_modal)
            threading.Thread(target=_go, daemon=True).start()

        def on_live_run():
            if waiting_live["active"]:
                return
            waiting_live["active"] = True
            t = apr_type.get()
            status_lbl.config(text="📡 已截图发送至手机客户端！请打开手机回复，收到后将自动反写...", fg=G_PURPLE_INK, bg=G_PURPLE_TINT)
            live_btn.config(state="disabled", text="⏳ 等待手机回复中...")

            def _go():
                try:
                    dlg.after(0, dlg.withdraw)
                    time.sleep(0.12)
                    payload = {
                        "title": title_var.get().strip() or "请查看截图并回复",
                        "prompt": prompt_var.get().strip(),
                        "approval_type": t,
                        "capture_mode": cap_state["mode"],
                        "region": cap_state["region"],
                        "save_to": "client_feedback",
                        "auto_type_desktop": t == "text_input",
                        "auto_click_point": t == "click_point",
                        "target_x": tgt_xy["x"],
                        "target_y": tgt_xy["y"],
                        "clear_before": bool(clear_bf.get()),
                        "press_enter": bool(press_ent.get()),
                        "timeout_sec": 300,
                        "defer_apply": True,
                    }
                    dlg.after(0, dlg.deiconify)
                    resp = _get_client().post("/api/tools/recorder/live-approval", json=payload, timeout=310.0)
                    data = resp.json()
                    apr = data.get("approval") or {}
                    waiting_live["active"] = False
                    if apr.get("approved"):
                        root.after(0, dlg.destroy)
                        time.sleep(0.14)
                        _restore_target_window()
                        _get_client().post(
                            "/api/tools/recorder/apply-feedback",
                            json={
                                "approval_type": t,
                                "text": str(apr.get("text") or ""),
                                "point": apr.get("point"),
                                "auto_type_desktop": t == "text_input",
                                "auto_click_point": t == "click_point",
                                "target_x": data.get("target_x"),
                                "target_y": data.get("target_y"),
                                "clear_before": bool(clear_bf.get()),
                                "press_enter": bool(press_ent.get()),
                            },
                            timeout=10.0,
                        )
                        root.after(0, lambda: resume_after_modal(restore_win=False))
                    else:
                        root.after(0, lambda: (status_lbl.config(text="手机端已拒绝或超时，可重试或取消", fg=G_RED_INK, bg=G_RED_TINT), live_btn.config(state="normal", text="📱 立即发手机试跑")))
                except Exception as e:
                    waiting_live["active"] = False
                    root.after(0, lambda: (status_lbl.config(text=f"中断：{str(e)[:80]}", fg=G_RED_INK, bg=G_RED_TINT), live_btn.config(state="normal", text="📱 立即发手机试跑")))
            threading.Thread(target=_go, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)
        f_pad = tk.Frame(footer, bg=G_SURFACE)
        f_pad.pack(fill="x", padx=20, pady=12)
        _pill_btn(f_pad, "取消", on_close, fg=G_SEC, bg=G_SURFACE, hover_bg=G_TONAL, padx=14, pady=6).pack(side="left")
        live_btn = _pill_btn(f_pad, "📱 立即发手机试跑并继续录", on_live_run, fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, padx=16, pady=7, bold=True)
        live_btn.pack(side="right", padx=(8, 0))
        _pill_btn(f_pad, "仅插入步骤", on_insert_only, fg=G_INK, bg=G_TONAL, hover_bg=G_HOVER, padx=14, pady=7).pack(side="right")
        show_modal(dlg, min_w=540)

    # ---- 4. Variable / Encrypted Credential Quick Insert (Google White) ----
    def open_var_dialog():
        if state["modal_open"]:
            return
        pause_for_modal()
        dlg, body, footer = create_google_modal(
            "填入加密密码或全局变量",
            "安全引用本地密码库中的账号/密码，避免流程明文泄露，并可立刻填入继续录制",
        )

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("G.TCombobox", fieldbackground=G_SURFACE, background=G_WHITE, foreground=G_INK, bordercolor=G_BORDER)

        vars_data: list[dict[str, Any]] = []
        v_sel = tk.StringVar(value="正在加载...")
        r1 = tk.Frame(body, bg=G_WHITE)
        r1.pack(fill="x", pady=4)
        tk.Label(r1, text="选择密码/变量:", fg=G_SEC, bg=G_WHITE, font=("Microsoft YaHei UI", 8, "bold"), width=13, anchor="w").pack(side="left")
        v_combo = ttk.Combobox(r1, textvariable=v_sel, state="readonly", style="G.TCombobox", font=("Microsoft YaHei UI", 9))
        v_combo.pack(side="left", fill="x", expand=True)

        tgt_xy = make_target_xy_card(body, dlg, "填入目标框")
        live_type = tk.BooleanVar(value=True)
        tk.Checkbutton(body, text="插入后立即填入目标框（无缝继续录）", variable=live_type, bg=G_WHITE, fg=G_BLUE_INK, selectcolor=G_WHITE, activebackground=G_WHITE, font=("Microsoft YaHei UI", 8, "bold")).pack(anchor="w", pady=4)

        def load_vars():
            try:
                ctx = _get_client().get("/api/tools/recorder/context-data", timeout=4.0).json()
                vs = ctx.get("variables") or []
                def _apply():
                    vars_data.clear()
                    vars_data.extend(vs)
                    if not vars_data:
                        v_combo["values"] = ["（请先在「设置 → 密码与变量」添加）"]
                        v_sel.set("（请先在「设置 → 密码与变量」添加）")
                        return
                    v_combo["values"] = [f"{'🔒 ' if x['is_secret'] else ''}{x['key']}  ({x['template']})" for x in vars_data]
                    v_combo.current(0)
                root.after(0, _apply)
            except Exception:
                pass
        threading.Thread(target=load_vars, daemon=True).start()

        def on_close(_e=None):
            dlg.destroy()
            resume_after_modal()

        def on_submit():
            idx = v_combo.current()
            if not (0 <= idx < len(vars_data)):
                on_close()
                return
            item = vars_data[idx]
            step = {
                "name": f"🔑 填入 {item['key']}",
                "type": "text_input",
                "params": {"text": item["template"], "mode": "auto", "click_x": tgt_xy["x"], "click_y": tgt_xy["y"]},
            }
            live_txt = str(item.get("raw_value") or "") if (live_type.get() and not item.get("is_secret")) else ""
            dlg.destroy()
            def _inject():
                try:
                    if live_txt:
                        _restore_target_window()
                    _get_client().post(
                        "/api/tools/recorder/insert-step",
                        json={"steps": [step], "live_type_text": live_txt, "live_click_x": tgt_xy["x"], "live_click_y": tgt_xy["y"]},
                        timeout=10.0,
                    )
                finally:
                    root.after(0, lambda: resume_after_modal(restore_win=not bool(live_txt)))
            threading.Thread(target=_inject, daemon=True).start()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        dlg.bind("<Escape>", on_close)
        f_pad = tk.Frame(footer, bg=G_SURFACE)
        f_pad.pack(fill="x", padx=20, pady=12)
        _pill_btn(f_pad, "取消", on_close, fg=G_SEC, bg=G_SURFACE, hover_bg=G_TONAL, padx=14, pady=6).pack(side="left")
        _pill_btn(f_pad, "✓ 插入并继续录", on_submit, fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, padx=18, pady=7, bold=True).pack(side="right")
        show_modal(dlg, min_w=520)

    # ---- Google Material 3 White Floating Bar Action Buttons (ZERO focus stealing!) ----
    _pill_btn(frame, "✂ 找图点", quick_image_click_now, fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    _pill_btn(frame, "👁️ 视觉巡检", open_vision_patrol_dialog, fg=G_AMBER_INK, bg=G_AMBER_TINT, hover_bg="#FEEFC3", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    _pill_btn(frame, "📦 数据池", open_pool_dialog, fg=G_GREEN_INK, bg=G_GREEN_TINT, hover_bg="#CEEAD6", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    _pill_btn(frame, "📱 手机协助", open_approval_dialog, fg=G_PURPLE_INK, bg=G_PURPLE_TINT, hover_bg="#E9D2FD", bold=True, padx=10, pady=6).pack(side="left", padx=2, pady=6)
    _pill_btn(frame, "🔑 变量", open_var_dialog, fg=G_SEC, bg=G_TONAL, hover_bg=G_HOVER, padx=9, pady=6).pack(side="left", padx=2, pady=6)

    tk.Frame(frame, bg="#E8EAED", width=1).pack(side="left", fill="y", pady=9, padx=5)
    _pill_btn(frame, "↶ 撤销", lambda: post_bg("/api/tools/recorder/undo"), fg=G_SEC, bg=G_WHITE, hover_bg=G_TONAL, padx=8, pady=6).pack(side="left", padx=1, pady=6)

    _pill_btn(frame, "✓ 完成 ESC", lambda: post_bg("/api/tools/recorder/stop"), fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, bold=True, padx=12, pady=6).pack(side="right", padx=(3, 10), pady=6)
    pause_btn = _pill_btn(frame, "暂停", lambda: post_bg("/api/tools/recorder/resume" if state["paused"] else "/api/tools/recorder/pause"), fg=G_INK, bg=G_TONAL, hover_bg=G_HOVER, padx=10, pady=6)
    pause_btn.pack(side="right", padx=2, pady=6)

    # PAINT IMMEDIATELY ON FRAME 1 (BEFORE ANY NETWORK CALL!) + APPLY WS_EX_NOACTIVATE!
    refit_bar()
    state["own_hwnd"] = _apply_google_light_glass(root, alpha=0.97, no_activate=True)
    root.update()

    def poll():
        if not state["poll_busy"]:
            state["poll_busy"] = True
            def _fetch():
                try:
                    if not state["modal_open"]:
                        try:
                            fg = int(user32.GetForegroundWindow())
                            if fg and fg != state.get("own_hwnd"):
                                buf = ctypes.create_unicode_buffer(128)
                                user32.GetWindowTextW(ctypes.c_void_p(fg), buf, 128)
                                if buf.value and "AutoForge" not in buf.value:
                                    state["last_target_hwnd"] = fg
                        except Exception:
                            pass

                    data = _get_client().get("/api/tools/recorder/status").json()
                    if not data.get("recording"):
                        root.after(0, root.quit)
                        return
                    paused = bool(data.get("paused"))
                    cnt = int(data.get("step_count", 0))
                    last = str(data.get("last_step", ""))[:10]
                    scope = data.get("active_scope")
                    state["paused"] = paused
                    state["blink"] = not state["blink"]
                    if data.get("last_click_xy"):
                        state["last_click_xy"] = data["last_click_xy"]

                    def _ui():
                        prefix = "暂停" if paused else "录制"
                        info_lbl.config(text=f"{prefix}·{cnt}步" + (f" {last}" if last else ""))
                        pause_btn.config(text="继续" if paused else "暂停")
                        dot.config(fg="#F9AB00" if paused else ("#EA4335" if state["blink"] else "#FAD2CF"))
                        frame.config(highlightbackground="#F9AB00" if paused else G_BORDER)

                        prev_scope = state.get("active_scope")
                        state["active_scope"] = scope
                        if scope:
                            b_lbl = scope.get("label") or ("异常分支" if scope.get("branch") == "then" else "正常分支")
                            is_then = scope.get("branch") == "then"
                            branch_btn.config(
                                text=f"{'🟠' if is_then else '🟢'} {b_lbl} · 点此退出",
                                fg=G_AMBER_INK if is_then else G_GREEN_INK,
                                bg=G_AMBER_TINT if is_then else G_GREEN_TINT,
                            )
                            if not prev_scope:
                                branch_frame.pack(side="left", before=info_lbl, padx=(0, 4))
                                refit_bar()
                        elif prev_scope:
                            branch_frame.pack_forget()
                            refit_bar()

                    root.after(0, _ui)
                except Exception:
                    pass
                finally:
                    state["poll_busy"] = False
            threading.Thread(target=_fetch, daemon=True).start()
        root.after(550, poll)

    root.after(120, poll)
    root.mainloop()
    try:
        if state["client"]:
            state["client"].close()
        root.destroy()
    except Exception:
        pass


def main_toolbox_light(api_base: str, initial_wf_id: str = "") -> None:
    """Clean Google White Material 3 Always-on-Top Floating Mini-Toolbox."""
    ensure_dpi_aware()
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("AutoForge 悬浮工具箱")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=G_WHITE)

    sw = root.winfo_screenwidth()
    tw, th = 336, 250
    root.geometry(f"{tw}x{th}+{sw - tw - 20}+72")

    outer = tk.Frame(root, bg=G_WHITE, highlightbackground=G_BORDER, highlightthickness=1)
    outer.pack(fill="both", expand=True)

    hdr = tk.Frame(outer, bg=G_SURFACE, height=34)
    hdr.pack(fill="x")
    drag = {"x": 0, "y": 0}
    hdr.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    hdr.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))

    status_dot = tk.Label(hdr, text="●", fg="#34A853", bg=G_SURFACE, font=("Segoe UI", 10, "bold"))
    status_dot.pack(side="left", padx=(10, 4))
    title_lbl = tk.Label(hdr, text="AutoForge 快捷工具箱", fg=G_INK, bg=G_SURFACE, font=("Microsoft YaHei UI", 9, "bold"))
    title_lbl.pack(side="left")
    title_lbl.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    title_lbl.bind("<B1-Motion>", lambda e: root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))

    collapsed = {"val": False}
    body = tk.Frame(outer, bg=G_WHITE)
    body.pack(fill="both", expand=True, padx=10, pady=8)

    def toggle_collapse():
        collapsed["val"] = not collapsed["val"]
        if collapsed["val"]:
            body.pack_forget()
            root.geometry(f"{tw}x34")
        else:
            body.pack(fill="both", expand=True, padx=10, pady=8)
            root.geometry(f"{tw}x{th}")

    _pill_btn(hdr, "✕", root.quit, fg=G_SEC, bg=G_SURFACE, hover_bg=G_RED_TINT, padx=7, pady=2).pack(side="right")
    _pill_btn(hdr, "—", toggle_collapse, fg=G_SEC, bg=G_SURFACE, hover_bg=G_TONAL, padx=7, pady=2).pack(side="right")

    wf_var = tk.StringVar()
    wf_map: dict[str, str] = {}
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("GT.TCombobox", fieldbackground=G_SURFACE, background=G_WHITE, foreground=G_INK, bordercolor=G_BORDER)
    wf_combo = ttk.Combobox(body, textvariable=wf_var, state="readonly", style="GT.TCombobox", font=("Microsoft YaHei UI", 8))
    wf_combo.pack(fill="x", pady=(0, 6))

    live_lbl = tk.Label(body, text="状态：就绪", fg=G_BLUE_INK, bg=G_BLUE_TINT, font=("Microsoft YaHei UI", 8), anchor="w", padx=10, pady=6, wraplength=306, justify="left")
    live_lbl.pack(fill="x", pady=(0, 8))

    state: dict[str, Any] = {"run_id": "", "paused": False, "recording": False, "wf_id": initial_wf_id}

    def selected_wf_id() -> str:
        return wf_map.get(wf_var.get(), state["wf_id"])

    def post_bg(path: str, payload: Optional[dict] = None, tip: str = ""):
        if tip:
            live_lbl.config(text=tip)
        def _go():
            import httpx
            try:
                httpx.post(f"{api_base}{path}", json=payload or {}, timeout=120.0)
            except Exception as e:
                root.after(0, lambda: live_lbl.config(text=f"错误：{str(e)[:40]}", fg=G_RED_INK, bg=G_RED_TINT))
        threading.Thread(target=_go, daemon=True).start()

    r1 = tk.Frame(body, bg=G_WHITE)
    r1.pack(fill="x", pady=2)
    _pill_btn(r1, "▶ 运行流程", lambda: post_bg(f"/api/workflows/{selected_wf_id()}/run", {"debug_mode": True, "pause_on_error": True}, "启动执行..."), fg="#FFFFFF", bg=G_BLUE, hover_bg=G_BLUE_HOVER, bold=True, pady=5).pack(side="left", fill="x", expand=True, padx=(0, 3))
    _pill_btn(r1, "▶+● 跑完衔接录", lambda: post_bg(f"/api/workflows/{selected_wf_id()}/run", {"then_record": True, "record_options": {"record_delays": True, "capture_thumbnails": True}}, "执行前置并衔接录制..."), fg=G_PURPLE_INK, bg=G_PURPLE_TINT, hover_bg="#E9D2FD", bold=True, pady=5).pack(side="left", fill="x", expand=True, padx=(3, 0))

    r2 = tk.Frame(body, bg=G_WHITE)
    r2.pack(fill="x", pady=2)
    _pill_btn(r2, "⏭ 单步", lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/step-over"), fg=G_INK, bg=G_TONAL, hover_bg=G_HOVER, pady=4).pack(side="left", fill="x", expand=True, padx=(0, 2))
    _pill_btn(r2, "↻ 重试", lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/retry-step"), fg=G_AMBER_INK, bg=G_AMBER_TINT, hover_bg="#FEEFC3", pady=4).pack(side="left", fill="x", expand=True, padx=2)
    pause_btn = _pill_btn(r2, "⏸ 暂停", lambda: state["run_id"] and post_bg(f"/api/runs/{state['run_id']}/{'resume' if state['paused'] else 'pause'}"), fg=G_INK, bg=G_TONAL, hover_bg=G_HOVER, pady=4)
    pause_btn.pack(side="left", fill="x", expand=True, padx=2)
    _pill_btn(r2, "⏹ 急停", lambda: post_bg("/api/runs/stop-all", tip="已发送紧急停止！"), fg=G_RED_INK, bg=G_RED_TINT, hover_bg="#FAD2CF", bold=True, pady=4).pack(side="left", fill="x", expand=True, padx=(2, 0))

    r3 = tk.Frame(body, bg=G_WHITE)
    r3.pack(fill="x", pady=2)
    rec_btn = _pill_btn(r3, "● 开始录制", lambda: post_bg("/api/tools/recorder/stop") if state["recording"] else post_bg("/api/tools/recorder/start", {"record_delays": True, "capture_thumbnails": True, "target_workflow_id": selected_wf_id()}), fg=G_RED_INK, bg=G_RED_TINT, hover_bg="#FAD2CF", bold=True, pady=5)
    rec_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))
    _pill_btn(r3, "主界面", lambda: threading.Thread(target=lambda: __import__("app.core.window_engine", fromlist=["activate_window"]).activate_window(title_pattern="AutoForge Studio", timeout_sec=1.5), daemon=True).start(), fg=G_BLUE_INK, bg=G_BLUE_TINT, hover_bg="#D2E3FC", pady=5).pack(side="left", fill="x", expand=True, padx=(3, 0))

    tk.Label(body, text="全局急停 F12 · 结束录制 ESC · 拖动顶栏可移位", fg=G_MUTED, bg=G_WHITE, font=("Microsoft YaHei UI", 7)).pack(anchor="w", pady=(5, 0))

    _apply_google_light_glass(root, alpha=0.97, no_activate=True)

    def poll_state():
        def _fetch():
            import httpx
            try:
                data = httpx.get(f"{api_base}/api/tools/widget-state", timeout=1.5).json()
                wfs = data.get("workflows", [])
                active_runs = data.get("active_runs", [])
                rec = data.get("recorder", {})
                pend_apr = int(data.get("pending_approvals", 0))

                def _apply():
                    labels = []
                    wf_map.clear()
                    for w in wfs:
                        lbl = f"{w['name'][:22]}"
                        wf_map[lbl] = w["id"]
                        labels.append(lbl)
                    wf_combo["values"] = labels
                    if not wf_var.get() and labels:
                        wf_var.set(next((k for k, v in wf_map.items() if v == state["wf_id"]), labels[0]))

                    state["recording"] = bool(rec.get("recording"))
                    rec_btn.config(text=f"■ 结束({rec.get('step_count', 0)}步)" if state["recording"] else "● 开始录制")

                    if active_runs:
                        ar = active_runs[0]
                        state["run_id"] = ar["run_id"]
                        state["paused"] = bool(ar.get("paused"))
                        pause_btn.config(text="▶ 继续" if state["paused"] else "⏸ 暂停")
                        reason = ar.get("paused_reason", "")
                        if reason == "error":
                            status_dot.config(fg="#EA4335")
                            live_lbl.config(text=f"⚠ 出错暂停：{ar.get('last_error','')[:34]}", fg=G_RED_INK, bg=G_RED_TINT)
                        elif reason == "approval":
                            status_dot.config(fg=G_PURPLE_INK)
                            live_lbl.config(text=f"📱 等待手机端确认 ({pend_apr}条待处理)...", fg=G_PURPLE_INK, bg=G_PURPLE_TINT)
                        elif state["paused"]:
                            status_dot.config(fg="#F9AB00")
                            live_lbl.config(text=f"⏸ 已暂停：{ar.get('current_step_name','')}", fg=G_AMBER_INK, bg=G_AMBER_TINT)
                        else:
                            status_dot.config(fg=G_BLUE)
                            live_lbl.config(text=f"▶ 执行中：{ar.get('current_step_name','')}", fg=G_BLUE_INK, bg=G_BLUE_TINT)
                    else:
                        state["run_id"] = ""
                        state["paused"] = False
                        pause_btn.config(text="⏸ 暂停")
                        if state["recording"]:
                            status_dot.config(fg="#EA4335")
                            live_lbl.config(text=f"● 录制中 · 已捕获 {rec.get('step_count',0)} 步 (按 ESC 结束)", fg=G_RED_INK, bg=G_RED_TINT)
                        else:
                            status_dot.config(fg="#34A853")
                            live_lbl.config(text="状态：就绪 · 随时开始录制或运行", fg=G_GREEN_INK, bg=G_GREEN_TINT)
                root.after(0, _apply)
            except Exception:
                pass
        threading.Thread(target=_fetch, daemon=True).start()
        root.after(600, poll_state)

    root.after(150, poll_state)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
