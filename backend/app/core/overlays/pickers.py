"""Shared virtual screen capture and standalone interactive pickers."""
from __future__ import annotations

import json
import time
from typing import Any, Optional

from app.config import TEMPLATES_DIR
from app.core.input_engine import ensure_dpi_aware


def capture_virtual_screen():
    import mss
    from PIL import Image

    with mss.mss() as sct:
        mon = sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return img, int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])


def _picker_canvas(*, dim: bool = False):
    import tkinter as tk
    from PIL import ImageEnhance, ImageTk

    time.sleep(0.04)
    img, vx, vy, vw, vh = capture_virtual_screen()

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(cursor="crosshair", bg="black")

    canvas = tk.Canvas(root, width=vw, height=vh, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)
    background = ImageEnhance.Brightness(img).enhance(0.42) if dim else img
    # Keep the Tk image alive for the entire selection, even after this function returns.
    canvas.background_image = ImageTk.PhotoImage(background, master=canvas)
    canvas.create_image(0, 0, anchor="nw", image=canvas.background_image)
    return root, canvas, img, vx, vy, vw, vh


def _run_selection(root, canvas, on_cancel, on_key=None):
    """Share mouse capture, foreground focus and the global Escape fallback."""
    canvas.bind("<Button-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    if on_key:
        root.bind_all("<Key>", on_key)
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


def _target_handle(target_hwnd_str: str) -> int:
    from app.core.window_engine import user32

    try:
        target_hwnd = int(target_hwnd_str or 0)
    except Exception:
        target_hwnd = 0

    if not target_hwnd:
        try:
            target_hwnd = int(user32.GetForegroundWindow() or 0)
        except Exception:
            target_hwnd = 0
    return target_hwnd


def _print_point(state: dict[str, Any], target_title: str = "") -> None:
    from app.core.window_engine import get_window_at_point, UIAEngine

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
    if "rgb" in state:
        out.update(rgb=state["rgb"], hex=state["hex"])
    print(json.dumps(out, ensure_ascii=False))


def pick_point() -> None:
    ensure_dpi_aware()
    from PIL import ImageTk

    root, canvas, img, vx, vy, vw, vh = _picker_canvas()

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
        loupe_tk = ImageTk.PhotoImage(crop, master=canvas)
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
    _run_selection(root, canvas, on_cancel)
    _print_point(state)


def pick_control(target_hwnd_str: str = "0", target_title: str = "") -> None:
    """
    DevTools-style Interactive Desktop UIA Control Picker:
    Pre-snapshots the popped target window's UIA control rectangles for 60fps zero-lag hover boxes,
    shows live control type / name / AutomationId tag, and captures exact UIA metadata on left click.
    """
    ensure_dpi_aware()
    from app.core.window_engine import UIAEngine

    target_hwnd = _target_handle(target_hwnd_str)

    controls_cache: list[dict[str, Any]] = []
    if target_hwnd:
        try:
            controls_cache = UIAEngine().snapshot_visible_controls(target_hwnd, max_depth=6, max_nodes=420)
        except Exception:
            controls_cache = []

    root, canvas, img, vx, vy, vw, vh = _picker_canvas()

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
    _run_selection(root, canvas, on_cancel)
    _print_point(state, target_title)


def pick_list(target_hwnd_str: str = "0", target_title: str = "") -> None:
    """
    Interactive DESKTOP list picker (mirrors the browser DevTools picker):
      - hovering any row live-highlights EVERY sibling item that the loop will iterate
      - ↑/↓ (or W/S) moves the item level outward / inward
      - left click confirms, right click / ESC cancels
    """
    ensure_dpi_aware()
    from app.core.window_engine import UIAEngine

    target_hwnd = _target_handle(target_hwnd_str)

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

    root, canvas, img, vx, vy, vw, vh = _picker_canvas()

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
    _run_selection(root, canvas, on_cancel, on_key)

    if state.get("cancelled"):
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return
    print(json.dumps(state.get("result") or {"cancelled": True}, ensure_ascii=False))


def highlight_rects(payload_json: str = "") -> None:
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


def bind_crop_drag(canvas, img, origin, drag, selection, on_complete, *, badge_top):
    """Use the same selection bounds and minimum size inside and outside the recorder."""
    from PIL import ImageTk

    vx, vy = origin
    sel_img_id, sel_rect, dim_badge = selection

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
            tk_sub = ImageTk.PhotoImage(sub, master=canvas)
            drag["crop_ref"] = tk_sub
            canvas.coords(sel_img_id, x0, y0)
            canvas.itemconfig(sel_img_id, image=tk_sub)
            canvas.coords(sel_rect, x0, y0, x1, y1)
            canvas.coords(dim_badge, x0, max(badge_top, y0 - 22))
            canvas.itemconfig(dim_badge, text=f"{w} × {h}  ({vx+x0}, {vy+y0})")

    def on_up(e):
        if not drag["active"]:
            return
        drag["active"] = False
        drag["x1"], drag["y1"] = int(e.x), int(e.y)
        x0, x1 = sorted((drag["x0"], drag["x1"]))
        y0, y1 = sorted((drag["y0"], drag["y1"]))
        if (x1 - x0) >= 6 and (y1 - y0) >= 6:
            on_complete()

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)


def crop_result(img, origin, drag, save_name, *, include_window=False):
    vx, vy = origin
    x0, x1 = sorted((drag["x0"], drag["x1"]))
    y0, y1 = sorted((drag["y0"], drag["y1"]))
    cropped = img.crop((x0, y0, x1, y1))
    w, h = cropped.size
    abs_left, abs_top = vx + x0, vy + y0

    if include_window:
        from app.core.window_engine import get_window_at_point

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
        TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
        out_path = TEMPLATES_DIR / safe
        cropped.save(str(out_path), format="PNG")
        filename = safe

    out = {
        "cancelled": False,
        "region": {"left": abs_left, "top": abs_top, "width": w, "height": h},
        "width": w,
        "height": h,
        "filename": filename,
    }
    if include_window:
        out["source_window"] = source_window
    return out


def crop_region(save_name: str = "") -> None:
    ensure_dpi_aware()

    root, canvas, img, vx, vy, vw, vh = _picker_canvas(dim=True)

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

    def on_complete():
        drag["done"] = True
        root.quit()

    def on_cancel(_e=None):
        drag["done"] = False
        root.quit()

    bind_crop_drag(canvas, img, (vx, vy), drag, (sel_img_id, sel_rect, dim_badge), on_complete, badge_top=58)
    _run_selection(root, canvas, on_cancel)

    if not drag["done"]:
        print(json.dumps({"cancelled": True}, ensure_ascii=False))
        return

    out = crop_result(img, (vx, vy), drag, save_name, include_window=True)
    print(json.dumps(out, ensure_ascii=False))
