"""Configure nested loops while recording."""
from __future__ import annotations

import json
import threading
import time
import tkinter as tk
from typing import Any

from app.core.overlays.recorder import RecorderPanel
from app.core.overlays.inline import open_inline_cropper, open_inline_point_picker
from app.core.overlays.widgets import (
    C_AMBER_INK, C_BG, C_BLUE, C_BLUE_BORDER, C_BLUE_HOVER, C_BLUE_INK, C_BLUE_TINT, C_BORDER,
    C_GREEN_INK, C_INK, C_MUTED, C_MUTED_BG, C_RED_INK, C_SEC, C_SUB, CanvasPillButton,
    CanvasSegmentControl, CanvasToggleSwitch, MONO_FONT, RoundedInput, UI_FONT,
)


def open_panel(panel: RecorderPanel):
    if panel.close_if_open("loop_list"):
        return
    cur_depth = len(panel.state.get("scope_stack") or [])
    subtitle = (
        f"嵌套在第 {cur_depth} 层中"
        if cur_depth > 0
        else "选择要重复处理的数据或页面元素"
    )
    dlg, body, footer, close_me, finalize_size = panel.create_sheet(
        "loop_list",
        f"新建循环（第 {cur_depth + 1} 层）" if cur_depth > 0 else "添加循环",
        subtitle,
        width=556,
        accent_color=C_GREEN_INK,
    )

    # Smart default tab: if already inside a data_pool/outer loop, default to `cards` (inner card loop); else `cards` or `data_pool`
    has_outer_pool_loop = any(f.get("step_type") == "loop" for f in (panel.state.get("scope_stack") or []))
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
            cd = panel.http.get_json("/api/tools/recorder/context-data", timeout=4.0)
            ls["pools"] = cd.get("pools") or []
        except Exception:
            ls["pools"] = []
        panel.root.after(0, _render_pool_choices)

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
        panel.root.withdraw()

        def _check_and_pick():
            cdp_live = False
            try:
                st = panel.http.get_json("/api/tools/browser/cdp-status?cdp_url=http://127.0.0.1:9222", timeout=1.2)
                cdp_live = bool(st.get("connected"))
            except Exception:
                cdp_live = False

            if cdp_live:
                res = {}
                err = ""
                try:
                    res = panel.http.post_json("/api/tools/browser/pick-similar", {"cdp_url": "http://127.0.0.1:9222"}, timeout=120.0)
                except Exception as exc:
                    err = str(exc)

                def _done_cdp():
                    panel.root.deiconify()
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

                panel.root.after(0, _done_cdp)
                return

            def _launch_zero_cdp():
                def _on_p1(r1: dict[str, Any]):
                    if r1.get("cancelled"):
                        panel.root.deiconify()
                        if dlg.winfo_exists():
                            dlg.deiconify()
                            dlg.lift()
                        return
                    p1 = (int(r1["x"]), int(r1["y"]))

                    def _on_p2(r2: dict[str, Any]):
                        panel.root.deiconify()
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
                                res2 = panel.http.post_json(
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

                            panel.root.after(0, _apply)

                        threading.Thread(target=_resolve_two, daemon=True).start()

                    open_inline_point_picker(panel.root, _on_p2, hint="免 CDP 识别 (2/2)：点击【第 2 张同类卡片】位置  ·  ESC 取消")

                open_inline_point_picker(panel.root, _on_p1, hint="免 CDP 识别 (1/2)：点击【第 1 张卡片】位置  ·  ESC 取消")

            panel.root.after(0, _launch_zero_cdp)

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
                res = panel.http.post_json("/api/tools/list/preview", {"source_mode": "ocr_items", "query": q, "region": ls["region"]}, timeout=20.0)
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

            panel.root.after(0, _apply)

        threading.Thread(target=_go, daemon=True).start()

    CanvasPillButton(ocr_row, "扫描", preview_ocr_list, icon="eye", bg=C_SUB, hover_bg=C_MUTED_BG, fg=C_BLUE_INK, border=C_BLUE_BORDER, height=30, radius=9, padx=10).pack(side="right", padx=(6, 0))

    # Sub-tab 2.3: Image items
    img_card = tk.Frame(sub_img, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
    img_card.pack(fill="x")
    img_info = tk.Label(img_card, text="框选每张卡片上重复出现的按钮或图标", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
    img_info.pack(side="left", fill="x", expand=True)

    def crop_card_icon():
        dlg.withdraw()
        panel.root.withdraw()

        def _on_c(r: dict[str, Any]):
            panel.root.deiconify()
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

        open_inline_cropper(panel.root, _on_c, save_name=f"card_{int(time.time()) % 10000}")

    CanvasPillButton(img_card, "框选模板", crop_card_icon, icon="crop", bg=C_BLUE, hover_bg=C_BLUE_HOVER, fg="#FFFFFF", parent_bg=C_SUB, height=28, radius=9, padx=10, bold=True).pack(side="right", padx=(8, 0))

    # Sub-tab 2.4: Irregular/Grid step
    grid_card = tk.Frame(sub_grid, bg=C_SUB, highlightbackground=C_BORDER, highlightthickness=1, padx=10, pady=8)
    grid_card.pack(fill="x")
    grid_info = tk.Label(grid_card, text="依次点选前两张卡片", fg=C_SEC, bg=C_SUB, font=(UI_FONT, 8), anchor="w")
    grid_info.pack(side="left", fill="x", expand=True)

    def pick_two_grid_pts():
        dlg.withdraw()
        panel.root.withdraw()

        def _on_p1(r1: dict[str, Any]):
            if r1.get("cancelled"):
                panel.root.deiconify()
                if dlg.winfo_exists():
                    dlg.deiconify()
                return
            ls["pt1"] = (int(r1["x"]), int(r1["y"]))
            ls["first_xy"] = [int(r1["x"]), int(r1["y"])]

            def _on_p2(r2: dict[str, Any]):
                panel.root.deiconify()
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

            open_inline_point_picker(panel.root, _on_p2, hint="步骤 2/2：左键点击【第 2 张同类卡片】位置  ·  ESC 取消")

        open_inline_point_picker(panel.root, _on_p1, hint="步骤 1/2：左键点击【第 1 张卡片】位置  ·  ESC 取消")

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
        panel.root.withdraw()

        def _on_rg(r: dict[str, Any]):
            panel.root.deiconify()
            if dlg.winfo_exists():
                dlg.deiconify()
                dlg.lift()
            if not r.get("cancelled") and r.get("region"):
                ls["region"] = r["region"]
                rg = r["region"]
                if dlg.winfo_exists():
                    reg_lbl.config(text=f"✓ 已限定列表区 ({rg['left']},{rg['top']}) {rg['width']}×{rg['height']}", fg=C_GREEN_INK)

        open_inline_cropper(panel.root, _on_rg)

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
        panel.post_bg(
            "/api/tools/recorder/insert-step",
            payload,
            lambda _r: (
                panel.step_lbl.config(
                    text=(
                        f"已进入循环，可填入变量"
                        if tt in ("data_pool", "text_lines")
                        else ("卡片内录制：请在第1张卡内操作" if (tt == "cards" and ls["card_action"] == "in_card") else "循环中：请示范处理第1项")
                    ),
                    fg=C_GREEN_INK,
                ),
                panel.resume(),
            ),
        )

    CanvasPillButton(footer, "取消", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=30, radius=15, padx=14).pack(side="left")
    CanvasPillButton(footer, "进入循环体录制", on_enter_loop, icon="loop", bg=C_GREEN_INK, hover_bg="#166534", fg="#FFFFFF", parent_bg=C_SUB, height=30, radius=15, padx=16, bold=True).pack(side="right")
    finalize_size()
