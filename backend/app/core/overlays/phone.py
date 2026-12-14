"""Request phone feedback and discard replies after closing the panel."""
from __future__ import annotations

import threading
import tkinter as tk
from typing import Any

from app.core.overlays.recorder import RecorderPanel
from app.core.overlays.inline import open_inline_cropper
from app.core.overlays.widgets import (
    C_BG, C_BLUE, C_BLUE_HOVER, C_BORDER, C_GREEN_INK, C_MUTED, C_MUTED_BG, C_RED_INK, C_SEC,
    C_SUB, C_VIOLET_BORDER, C_VIOLET_INK, CanvasPillButton, CanvasSegmentControl, RoundedInput,
    UI_FONT,
)


def open_panel(panel: RecorderPanel):
    if panel.close_if_open("mobile"):
        return
    apr_state: dict[str, Any] = {"region": None, "waiting": False}

    def cancel_request():
        if apr_state["waiting"]:
            apr_state["waiting"] = False
            panel.post_bg("/api/tools/recorder/cancel-live-approval")

    dlg, body, footer, close_me, finalize_size = panel.create_sheet(
        "mobile",
        "手机协助",
        "发送截图，自动回填手机回复",
        width=490, on_close=cancel_request,
        accent_color=C_VIOLET_INK,
    )

    tk.Label(body, text="手机通知标题", fg=C_SEC, bg=C_BG, font=(UI_FONT, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
    title_in = RoundedInput(body, initial="请查看截图并回复验证码/意见")
    title_in.pack(fill="x", pady=(0, 8))

    rg_row = tk.Frame(body, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=7)
    rg_row.pack(fill="x", pady=(0, 8))
    rg_lbl = tk.Label(rg_row, text="截图范围 · 全屏", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
    rg_lbl.pack(side="left", fill="x", expand=True)

    def crop_apr():
        dlg.withdraw()
        panel.root.withdraw()

        def _on_c(r: dict[str, Any]):
            panel.root.deiconify()
            if dlg.winfo_exists():
                dlg.deiconify()
                dlg.lift()
            if not r.get("cancelled") and r.get("region"):
                apr_state["region"] = r["region"]
                rg = r["region"]
                if dlg.winfo_exists():
                    rg_lbl.config(text=f"✓ 已框选 ({rg['width']}×{rg['height']})", fg=C_GREEN_INK)

        open_inline_cropper(panel.root, _on_c)

    CanvasPillButton(rg_row, "框选区域", crop_apr, icon="crop", bg=C_BG, hover_bg=C_MUTED_BG, fg=C_VIOLET_INK, border=C_VIOLET_BORDER, parent_bg=C_SUB, height=26, radius=8, padx=9).pack(side="right")

    apr_mode_seg = CanvasSegmentControl(
        body,
        options=[
            ("text_input", "回复文本反写"),
            ("remote_takeover", "手机接管屏幕"),
            ("click_point", "点图回传点击"),
            ("confirm", "批准/拒绝"),
        ],
        initial="text_input",
    )
    apr_mode_seg.pack(anchor="w", pady=(0, 8))

    status_lbl = tk.Label(body, text="发送前请检查截图范围", fg=C_MUTED, bg=C_BG, font=(UI_FONT, 8), anchor="w")
    status_lbl.pack(fill="x")

    def send_live():
        if apr_state["waiting"]:
            return
        t = apr_mode_seg.get()
        if t == "remote_takeover":
            step = {
                "name": f"📱 {title_in.get().strip() or '手机接管屏幕处理'}",
                "type": "human_approval",
                "params": {
                    "title": title_in.get().strip() or "请接管屏幕完成滑块/人工验证",
                    "prompt": "在手机上接管当前屏幕操作完成后，点击「完成并继续」恢复流程",
                    "approval_type": "remote_takeover",
                    "capture_mode": "region" if apr_state["region"] else "full_screen",
                    "region": apr_state["region"],
                    "save_to": "client_feedback",
                    "timeout_sec": 300,
                    "on_reject": "fail",
                },
            }
            close_me(resume=False)
            panel.post_bg("/api/tools/recorder/insert-step", {"steps": [step]}, lambda _r: panel.resume())
            return
        apr_state["waiting"] = True
        status_lbl.config(text="已推送到手机，等待手机端回复中...", fg=C_VIOLET_INK)
        payload = {
            "title": title_in.get().strip() or ("请接管屏幕完成验证后继续" if t == "remote_takeover" else "请查看截图并反馈"),
            "prompt": "在手机上接管屏幕操作完成后点「完成并继续」" if t == "remote_takeover" else "手机回复后将自动写入桌面并继续录制",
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
                res = panel.http.post_json("/api/tools/recorder/live-approval", payload, timeout=315.0)
                apr = res.get("approval") or {}
                def _finish():
                    apr_state["waiting"] = False
                    if panel.active_drawer["win"] is not dlg:
                        return
                    close_me(resume=False)
                    if apr.get("approved"):
                        panel.post_bg(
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
                            lambda _r: panel.resume(),
                        )
                    else:
                        panel.notice("手机已拒绝，未插入")
                        panel.resume()
                panel.root.after(0, _finish)
            except Exception:
                def failed():
                    if panel.active_drawer["win"] is dlg:
                        apr_state["waiting"] = False
                        status_lbl.config(text="未收到手机回复，请检查连接后重试", fg=C_RED_INK)
                panel.root.after(0, failed)

        threading.Thread(target=_go, daemon=True).start()

    CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
    CanvasPillButton(footer, "发手机并等待回填", send_live, icon="phone", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
    finalize_size()
