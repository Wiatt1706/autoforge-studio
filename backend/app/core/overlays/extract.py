"""Extract data from a recording and save it as a workflow variable."""
from __future__ import annotations

import threading
import tkinter as tk
from typing import Any

from app.core.extracted_text import clean_extracted_text
from app.core.overlays.recorder import RecorderPanel
from app.core.overlays.inline import open_inline_cropper, open_inline_point_picker
from app.core.overlays.widgets import (
    C_AMBER_BORDER, C_AMBER_INK, C_AMBER_TINT, C_BG, C_BLUE, C_BLUE_BORDER, C_BLUE_HOVER,
    C_BLUE_INK, C_BLUE_TINT, C_BORDER, C_CYAN_INK, C_GREEN_INK, C_INK, C_MUTED, C_MUTED_BG,
    C_RED_INK, C_SEC, C_SUB, CanvasPillButton, CanvasSegmentControl, CanvasToggleSwitch,
    MONO_FONT, RoundedInput, UI_FONT,
)


def open_panel(panel: RecorderPanel):
    if panel.close_if_open("extract"):
        return
    panel.state["extract_seq"] += 1
    default_var = f"result_{panel.state['extract_seq']}"

    dlg, body, footer, close_me, finalize_size = panel.create_sheet(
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
        cleaned = clean_extracted_text(ext["raw_text"], ext["clean_mode"])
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
        panel.root.withdraw()

        def _on_cropped(c_res: dict[str, Any]):
            panel.root.deiconify()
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
                    ex_res = panel.http.post_json(
                        "/api/tools/recorder/live-extract",
                        {"mode": "ocr_region", "region": rg, "clean_mode": "raw"},
                        timeout=30.0,
                    )
                    ext["raw_text"] = ex_res.get("text", "")
                    ext["extracted"] = True
                    panel.root.after(0, lambda: dlg.winfo_exists() and (
                        preview_status.config(text=f"✓ 框选识字成功 ({rg['width']}×{rg['height']}) · 可按需切换下方清洗规则", fg=C_GREEN_INK),
                        refresh_preview(),
                        finalize_size(),
                    ))
                except Exception as err:
                    panel.root.after(0, lambda e=str(err): dlg.winfo_exists() and preview_status.config(text=f"识字失败: {e[:60]}", fg=C_RED_INK))

            threading.Thread(target=_ocr, daemon=True).start()

        open_inline_cropper(panel.root, _on_cropped)

    def run_web_pick():
        dlg.withdraw()
        panel.root.withdraw()

        def _check_and_pick():
            # 1ms check if CDP is already active; if not, seamlessly use instant Zero-CDP UIA Element Picker!
            cdp_live = False
            try:
                st = panel.http.get_json("/api/tools/browser/cdp-status?cdp_url=http://127.0.0.1:9222", timeout=1.5)
                cdp_live = bool(st.get("connected"))
            except Exception:
                cdp_live = False

            if cdp_live:
                try:
                    ex_res = panel.http.post_json(
                        "/api/tools/recorder/live-extract",
                        {"mode": "web_element", "cdp_url": "http://127.0.0.1:9222", "clean_mode": "raw"},
                        timeout=90.0,
                    )
                    def _done_cdp():
                        panel.root.deiconify()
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
                    panel.root.after(0, _done_cdp)
                    return
                except Exception:
                    pass

            # Zero-CDP instant in-process point picker (works on ANY regular Chrome/Edge/Desktop!)
            def _launch_picker():
                def _on_picked(pt_res: dict[str, Any]):
                    panel.root.deiconify()
                    if dlg.winfo_exists():
                        dlg.deiconify()
                        dlg.lift()
                    if pt_res.get("cancelled"):
                        return
                    if dlg.winfo_exists():
                        preview_status.config(text="正在免 CDP 智能解析网页元素...", fg=C_BLUE_INK)

                    def _resolve():
                        try:
                            ex_res = panel.http.post_json(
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
                            panel.root.after(0, lambda: dlg.winfo_exists() and (
                                preview_status.config(text=f"✓ 免 CDP 拾取成功（{via_lbl}：{lbl}）", fg=C_GREEN_INK),
                                refresh_preview(),
                                finalize_size(),
                            ))
                        except Exception as err:
                            panel.root.after(0, lambda e=str(err): dlg.winfo_exists() and preview_status.config(text=f"元素解析失败: {e[:50]}", fg=C_RED_INK))

                    threading.Thread(target=_resolve, daemon=True).start()

                open_inline_point_picker(panel.root, _on_picked, "免 CDP 通用拾取：点击任意浏览器/软件元素提取文本 · ESC 取消")

            panel.root.after(0, _launch_picker)

        threading.Thread(target=_check_and_pick, daemon=True).start()

    def run_clipboard_read(send_copy: bool):
        ext["mode"] = "clipboard"
        ext["send_copy"] = send_copy
        if send_copy:
            dlg.withdraw()

        def _work():
            try:
                ex_res = panel.http.post_json(
                    "/api/tools/recorder/live-extract",
                    {"mode": "clipboard", "send_copy": send_copy, "clean_mode": "raw"},
                    timeout=10.0,
                )
                ext["raw_text"] = ex_res.get("text", "")
                ext["extracted"] = True
                panel.root.after(0, lambda: (
                    dlg.deiconify() if send_copy else None,
                    dlg.lift(),
                    preview_status.config(text="✓ 已读取剪贴板", fg=C_GREEN_INK),
                    refresh_preview(),
                    finalize_size(),
                ))
            except Exception as err:
                panel.root.after(0, lambda e=str(err): (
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
            cd = panel.http.get_json("/api/tools/recorder/context-data", timeout=4.0)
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
            panel.root.after(0, _fill)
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
        cleaned = clean_extracted_text(ext["raw_text"], ext["clean_mode"])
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
            panel.step_lbl.config(text=f"已存 {{{{{vname}}}}} · 可 Ctrl+V", fg=C_BLUE_INK)
            panel.resume()

        panel.post_bg("/api/tools/recorder/commit-extract", payload, _done)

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
