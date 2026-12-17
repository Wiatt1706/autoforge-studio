"""Insert recorded variables, pool data and credentials."""
from __future__ import annotations

import threading
import tkinter as tk
from typing import Any, Optional

from app.core.overlays.recorder import RecorderPanel
from app.core.overlays.widgets import (
    C_AMBER_INK, C_AMBER_TINT, C_BG, C_BLUE_BORDER, C_BLUE_INK, C_BLUE_TINT, C_BORDER, C_CYAN_INK,
    C_CYAN_TINT, C_GREEN_INK, C_GREEN_TINT, C_INK, C_MUTED, C_MUTED_BG, C_RED_INK, C_SEC, C_SUB,
    CanvasPillButton, CanvasSegmentControl, CanvasToggleSwitch, MONO_FONT, RoundedInput, UI_FONT,
)


def open_panel(panel: RecorderPanel, prefer_extracted: bool = False):
    if panel.close_if_open("vars"):
        return
    dlg, body, footer, close_me, finalize_size = panel.create_sheet(
        "vars",
        "插入数据",
        "点击一行，填入当前输入框",
        width=540,
        accent_color=C_GREEN_INK,
    )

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

    def inject_var_now(expr: str, live_val: str, label: str, extra_steps: Optional[list[dict]] = None,
                       secret_key: str = ""):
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
        panel.post_bg(
            "/api/tools/recorder/insert-step",
            {
                "steps": steps,
                "live_type_text": live_val,
                "live_secret_key": secret_key,
                "live_clear_before": clear_toggle.get(),
                "live_press_enter": enter_toggle.get(),
            },
            lambda _r: (panel.step_lbl.config(text=f"已填入 {label}", fg=C_GREEN_INK), panel.resume()),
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
                inject_var_now(item["expr"], item["live_val"], item["label"], item.get("extra_steps"),
                               item.get("secret_key", ""))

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
            cd = panel.http.get_json("/api/tools/recorder/context-data", timeout=5.0)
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
                if fields:
                    for f in fields:
                        top_key = f.split(".", 1)[0]
                        raw_v = sample.get(top_key, "") if isinstance(sample, dict) else ""
                        sval = "" if isinstance(raw_v, (dict, list)) else str(raw_v)
                        s_short = sval.replace("\n", " ")[:32]
                        items.append({
                            "cat": "pool",
                            "badge": "本轮" if current else "数据表",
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
                val = "" if is_sec else str(previews.get(k, ""))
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
                    "secret_key": k if is_sec else "",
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

        panel.root.after(0, _hydrate)

    threading.Thread(target=_fetch, daemon=True).start()
    CanvasPillButton(footer, "关闭", lambda: close_me(resume=True), bg=C_BG, hover_bg=C_MUTED_BG, fg=C_SEC, border=C_BORDER, parent_bg=C_SUB, height=28, radius=14, padx=14).pack(side="right")
    finalize_size()
