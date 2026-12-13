"""Configure conditions and conditional actions while recording."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from typing import Any

from app.core.overlays.recorder import RecorderPanel
from app.core.overlays.inline import open_inline_cropper
from app.core.overlays.widgets import (
    C_AMBER_INK, C_BG, C_BLUE, C_BLUE_BORDER, C_BLUE_HOVER, C_BLUE_INK, C_BLUE_TINT, C_BORDER,
    C_GREEN_BORDER, C_GREEN_INK, C_MUTED_BG, C_SEC, C_SUB, CanvasPillButton, CanvasSegmentControl,
    CanvasToggleSwitch, RoundedInput, UI_FONT,
)


def open_panel(panel: RecorderPanel):
    if panel.close_if_open("vision"):
        return
    in_card_loop = any(f.get("step_type") == "loop_list" for f in (panel.state.get("scope_stack") or []))
    in_any_loop = any(f.get("branch") == "loop" for f in (panel.state.get("scope_stack") or []))

    dlg, body, footer, close_me, finalize_size = panel.create_sheet(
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
    qvars = ["card_text"] + [k for k in (panel.state.get("live_vars") or {}).keys() if k != "card_text"]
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
        panel.root.withdraw()
        def _on_r(r: dict[str, Any]):
            panel.root.deiconify()
            if dlg.winfo_exists():
                dlg.deiconify()
                dlg.lift()
            if not r.get("cancelled") and r.get("region"):
                cs["region"] = r["region"]
                txt_card_sw.set(False)
                rg_btn_lbl.set(f"✓ {r['region']['width']}×{r['region']['height']}")
                reg_pick_btn.configure_style(text=rg_btn_lbl.get(), fg=C_GREEN_INK, border=C_GREEN_BORDER)
        open_inline_cropper(panel.root, _on_r)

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
        panel.root.withdraw()
        def _on_c(r: dict[str, Any]):
            panel.root.deiconify()
            if dlg.winfo_exists():
                dlg.deiconify()
                dlg.lift()
            if not r.get("cancelled") and r.get("filename"):
                cs["template"] = r["filename"]
                if dlg.winfo_exists():
                    c_img_lbl.config(text=f"✓ 已捕获判断图：{r['filename']}", fg=C_GREEN_INK)
                    finalize_size()
        open_inline_cropper(panel.root, _on_c, save_name=f"cond_{int(time.time()) % 10000}")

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
                        scan = panel.http.post_json("/api/tools/vision/ocr-scan", {}, timeout=20.0)
                        hit = next((it for it in (scan.get("items") or []) if q.lower() in str(it.get("text", "")).lower()), None)
                        if hit:
                            panel.http.post_json(
                                "/api/tools/recorder/insert-step",
                                {"steps": [step], "live_click_only": True, "live_click_x": hit["cx"], "live_click_y": hit["cy"]},
                                timeout=10.0,
                            )
                            panel.root.after(0, panel.resume)
                            return
                    panel.http.post_json("/api/tools/recorder/insert-step", {"steps": [step]}, timeout=10.0)
                finally:
                    panel.root.after(0, panel.resume)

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
        panel.post_bg(
            "/api/tools/recorder/insert-step",
            {
                "steps": [step_obj],
                "enter_branch": enter_br,
                "branch_label": cond_name[:12],
            },
            lambda _r: (
                panel.step_lbl.config(
                    text=("已进「满足」分支（可点顶栏切否则）" if enter_br else f"已插入：{cond_name[:12]}"),
                    fg=C_BLUE_INK,
                ),
                panel.resume(),
            ),
        )

    CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
    confirm_btn = CanvasPillButton(footer, "进入「满足」分支录制", on_confirm, icon="check", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True)
    confirm_btn.pack(side="right")
    finalize_size()
