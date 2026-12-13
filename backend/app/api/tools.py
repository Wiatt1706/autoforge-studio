from __future__ import annotations
import time
from typing import Any, Optional
from urllib.parse import quote
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import SERVER_PORT, get_lan_ips
from app.core.list_filter import describe_filter, normalize_filter, split_items
from app.core.overlay_tools import (
    run_crop_region_subprocess,
    run_highlight_rects_async,
    run_pick_control_subprocess,
    run_pick_list_subprocess,
    run_pick_point_subprocess,
    toolbox_manager,
)
from app.core.relay_client import relay_client
from app.core.recorder import recorder
from app.core.runner import runner
from app.core.tunnel_engine import tunnel_manager
from app.core.vision_engine import VisionEngine, capture_to_base64_jpeg
from app.core.web_engine import (
    check_cdp_status,
    launch_browser_with_cdp,
    pick_list_items_over_cdp,
    pick_similar_web_elements_over_cdp,
    pick_web_element_over_cdp,
    verify_web_selector_over_cdp,
    inspect_web_detection_over_cdp,
)
from app.core.window_engine import UIAEngine, list_windows
from app.database import db

router = APIRouter(prefix="/api/tools", tags=["tools"])


class CropRequest(BaseModel):
    save_as_template: bool = True
    name: str = ""
    window_title: str = ""
    hwnd: int = 0
    auto_hide_studio: bool = True


class PickTargetReq(BaseModel):
    window_title: str = ""
    hwnd: int = 0
    process_pattern: str = ""
    auto_hide_studio: bool = True


class RecorderStartReq(BaseModel):
    record_delays: bool = True
    min_delay_ms: int = 400
    delay_mode: str = "wait_step"  # wait_step | inline
    auto_window_activate: bool = True
    use_relative_coords: bool = False
    capture_thumbnails: bool = True
    ignore_studio: bool = True
    show_pill: bool = True
    target_workflow_id: Optional[str] = None
    insert_after_step_id: Optional[str] = None


class ToolboxOpenReq(BaseModel):
    workflow_id: str = ""


class ImageMatchTestReq(BaseModel):
    template: str
    confidence: float = 0.82
    window_title: str = ""
    grayscale: bool = False
    multi_scale: bool = False


class OCRScanReq(BaseModel):
    window_title: str = ""
    region: Optional[dict[str, int]] = None
    min_confidence: float = 0.45


class LaunchCDPReq(BaseModel):
    fullscreen: bool = False
    channel: str = "chrome"
    port: int = 9222
    use_dedicated_profile: bool = True
    start_url: str = "https://cn.bing.com"


class WebPickReq(BaseModel):
    cdp_url: str = "http://127.0.0.1:9222"
    tab_index: Optional[int] = None


class WebVerifyReq(WebPickReq):
    selector: str = ""
    parent_selector: str = ""
    parent_index: Optional[int] = None


@router.post("/pick-point")
def pick_screen_point(req: Optional[PickTargetReq] = None):
    try:
        r = req or PickTargetReq()
        return run_pick_point_subprocess(
            window_title=r.window_title,
            hwnd=r.hwnd,
            process_pattern=r.process_pattern,
            auto_hide_studio=r.auto_hide_studio,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/pick-control")
def pick_desktop_control(req: Optional[PickTargetReq] = None):
    """Auto-hide Studio, pop up the target desktop window, and highlight UIA controls live for 1-click selection."""
    try:
        r = req or PickTargetReq()
        return run_pick_control_subprocess(
            window_title=r.window_title,
            hwnd=r.hwnd,
            process_pattern=r.process_pattern,
            auto_hide_studio=r.auto_hide_studio,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/crop-region")
def crop_screen_region(req: CropRequest = CropRequest()):
    try:
        save_name = (req.name.strip() or "template") if req.save_as_template else ""
        if req.save_as_template and save_name == "template":
            import time
            save_name = f"tpl_{int(time.time())}"
        res = run_crop_region_subprocess(
            save_name=save_name,
            window_title=req.window_title,
            hwnd=req.hwnd,
            auto_hide_studio=req.auto_hide_studio,
        )
        if not res.get("cancelled") and req.save_as_template and res.get("filename"):
            tpl = db.create_template(
                name=req.name.strip() or res["filename"].replace(".png", ""),
                filename=res["filename"],
                width=int(res["width"]),
                height=int(res["height"]),
                source_window=res.get("source_window", ""),
            )
            res["template"] = tpl
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/recorder/status")
def recorder_status(compact: bool = False):
    return recorder.status(compact=compact)


@router.post("/recorder/start")
def recorder_start(req: RecorderStartReq = RecorderStartReq()):
    if len(list_windows()) == 0:
        raise HTTPException(
            status_code=409,
            detail="当前后端运行在受限/非交互桌面会话中，无法捕获本机键鼠！请双击项目根目录的「启动_AutoForge.bat」在真实桌面启动服务。",
        )
    if recorder.status(compact=True)["save_failed"]:
        raise HTTPException(status_code=409, detail="请先重试保存或放弃上一段录制")
    st = recorder.start(
        record_delays=req.record_delays,
        min_delay_ms=req.min_delay_ms,
        delay_mode=req.delay_mode,
        auto_window_activate=req.auto_window_activate,
        use_relative_coords=req.use_relative_coords,
        capture_thumbnails=req.capture_thumbnails,
        ignore_studio=req.ignore_studio,
        target_workflow_id=req.target_workflow_id,
        insert_after_step_id=req.insert_after_step_id,
    )
    if req.show_pill:
        toolbox_manager.open_recorder_pill()
    return st


@router.post("/recorder/pause")
def recorder_pause():
    return recorder.pause()


@router.post("/recorder/resume")
def recorder_resume():
    return recorder.resume()


class RecorderInsertReq(BaseModel):
    steps: list[dict[str, Any]]
    enter_branch: str = ""  # "" | "then" | "else" | "loop"
    branch_label: str = ""
    card_anchor: Optional[list[int]] = None
    card_relative: bool = False
    live_vars_update: Optional[dict[str, str]] = None
    live_type_text: str = ""
    live_click_only: bool = False
    live_click_x: Optional[int] = None
    live_click_y: Optional[int] = None
    live_click_web_selector: str = ""
    live_cdp_url: str = "http://127.0.0.1:9222"
    live_clear_before: bool = False
    live_press_enter: bool = False


class RecorderScopeReq(BaseModel):
    branch: str = "main"  # main | pop | then | else | loop
    step_id: str = ""
    label: str = ""
    action: str = ""  # "" | pop | root | switch_branch | push
    card_anchor: Optional[list[int]] = None
    card_relative: bool = False


class RecorderLiveApprovalReq(BaseModel):
    title: str = "请查看截图并反馈"
    prompt: str = "请查看截图后在手机客户端回复内容，服务端将自动填入目标位置并继续执行"
    approval_type: str = "text_input"  # text_input | click_point | confirm
    capture_mode: str = "region"  # region | full_screen | window
    region: Optional[dict[str, int]] = None
    window_title: str = ""
    save_to: str = "client_feedback"
    auto_type_desktop: bool = True
    auto_click_point: bool = True
    target_x: Optional[int] = None
    target_y: Optional[int] = None
    clear_before: bool = False
    press_enter: bool = False
    timeout_sec: int = 300
    defer_apply: bool = False


class RecorderApplyFeedbackReq(BaseModel):
    approval_type: str = "text_input"
    text: str = ""
    point: Optional[dict[str, Any]] = None
    auto_type_desktop: bool = True
    auto_click_point: bool = True
    target_x: Optional[int] = None
    target_y: Optional[int] = None
    clear_before: bool = False
    press_enter: bool = False


class RecorderLiveExtractReq(BaseModel):
    mode: str = "ocr_region"  # ocr_region | web_element | uia_element | clipboard
    region: Optional[dict[str, int]] = None
    window_title: str = ""
    cdp_url: str = "http://127.0.0.1:9222"
    clean_mode: str = "trim"  # trim | single_line | digits | alnum | raw
    send_copy: bool = False
    point: Optional[dict[str, int]] = None  # optional pre-picked {x, y} from in-process picker


class RecorderCommitExtractReq(BaseModel):
    mode: str = "ocr_region"  # ocr_region | web_element | uia_element | clipboard
    var_name: str = "result_1"
    live_text: str = ""
    clean_mode: str = "trim"
    region: Optional[dict[str, int]] = None
    window_title: str = ""
    process_name: str = ""
    control_name: str = ""
    automation_id: str = ""
    control_type: str = ""
    selector: str = ""
    extract_type: str = "inner_text"
    send_copy: bool = False
    copy_to_clipboard: bool = True
    push_pool_name: str = ""
    live_push_to_pool: bool = False


_live_apr_cancel_ev = None


@router.post("/recorder/insert-step")
def recorder_insert_step(req: RecorderInsertReq):
    """Mid-recording director injection with nested scope stack, card-relative offset, & seamless live click/type!"""
    if not recorder.is_recording:
        raise HTTPException(status_code=409, detail="录制已结束")
    options = dict(
        enter_branch=req.enter_branch, branch_label=req.branch_label,
        card_anchor=req.card_anchor, card_relative=req.card_relative,
        live_vars_update=req.live_vars_update,
    )

    def preview(st):
        from app.core.input_engine import InputEngine
        time.sleep(0.12)
        if req.live_click_web_selector:
            from app.core.web_engine import WebSession
            url = req.live_cdp_url or "http://127.0.0.1:9222"
            session = WebSession(default_mode="cdp", default_cdp_url=url)
            try:
                session.connect(mode="cdp", cdp_url=url)
                session.click_nth(req.live_click_web_selector, 0)
            finally:
                session.close()
        cx, cy = req.live_click_x, req.live_click_y
        if req.live_type_text:
            if (cx is None or cy is None) and not req.live_click_web_selector and st.get("last_click_xy"):
                cx, cy = st["last_click_xy"]
            InputEngine(human_like=False).smart_input(
                req.live_type_text, mode="auto", click_x=cx, click_y=cy,
                clear_before=req.live_clear_before, press_enter=req.live_press_enter,
            )
        elif req.live_click_only and not req.live_click_web_selector:
            InputEngine(human_like=False).click(cx, cy, button="left", clicks=1)

    if req.live_click_only and not req.live_click_web_selector and (req.live_click_x is None or req.live_click_y is None):
        raise HTTPException(status_code=422, detail="缺少点击坐标")
    if req.live_type_text or req.live_click_web_selector or req.live_click_only:
        return recorder.insert_with_preview(req.steps, preview, **options)
    return recorder.insert_steps(req.steps, **options)


@router.post("/recorder/scope")
def recorder_set_scope(req: RecorderScopeReq):
    return recorder.set_scope(
        branch=req.branch,
        step_id=req.step_id,
        label=req.label,
        action=req.action,
        card_anchor=req.card_anchor,
        card_relative=req.card_relative,
    )


@router.post("/recorder/live-extract")
def recorder_live_extract(req: RecorderLiveExtractReq):
    """
    Immediately extract data from the live screen / web page / clipboard during recording,
    so the user can preview the exact extracted result AND reuse it in the next step!
    """
    from app.core.vision_engine import VisionEngine, clean_extracted_text
    from app.core.input_engine import InputEngine, get_clipboard_text

    if req.mode == "ocr_region":
        vis = VisionEngine()
        txt = vis.read_text(
            region=req.region,
            window_title=req.window_title,
            clean_mode=req.clean_mode,
        )
        return {"ok": True, "mode": "ocr_region", "text": txt, "region": req.region}

    if req.mode in ("web_element", "uia_element"):
        # 1. If CDP is already live and mode is web_element (and no pre-picked point), use Playwright DOM picker!
        if req.mode == "web_element" and not req.point:
            cdp_st = check_cdp_status(req.cdp_url)
            if cdp_st.get("connected"):
                picked = pick_web_element_over_cdp(cdp_url=req.cdp_url)
                if picked.get("cancelled"):
                    return {"ok": False, "cancelled": True, "text": ""}
                raw_val = picked.get("value") or picked.get("text") or ""
                tag = str(picked.get("tag") or "").lower()
                ex_type = "value" if tag in ("input", "textarea") and picked.get("value") else "inner_text"
                cleaned = clean_extracted_text(str(raw_val), req.clean_mode)
                return {
                    "ok": True,
                    "mode": "web_element",
                    "via": "cdp",
                    "text": cleaned,
                    "selector": picked.get("selector", ""),
                    "extract_type": ex_type,
                    "tag": tag,
                }

        # 2. Zero-CDP Hybrid Universal Picker (works on regular Chrome/Edge/360/Electron/Desktop with ZERO CDP flags!)
        from app.core.window_engine import UIAEngine, get_window_at_point
        if req.point and "x" in req.point and "y" in req.point:
            px, py = int(req.point["x"]), int(req.point["y"])
            win = get_window_at_point(px, py)
            uia_info = {}
            try:
                uia_info = UIAEngine().control_from_point(px, py)
            except Exception:
                uia_info = {}
        else:
            picked_pt = run_pick_point_subprocess()
            if picked_pt.get("cancelled"):
                return {"ok": False, "cancelled": True, "text": ""}
            px, py = int(picked_pt.get("x", 0)), int(picked_pt.get("y", 0))
            win = picked_pt.get("window") or get_window_at_point(px, py)
            uia_info = picked_pt.get("uia") or {}

        rect = uia_info.get("rect") or {}
        rw = int(rect.get("width", 0) or 0)
        rh = int(rect.get("height", 0) or 0)
        # Only trust UIA bounding rect when it is a focused element (not a giant page container)
        if 10 <= rw <= 560 and 8 <= rh <= 160:
            elem_region = {
                "left": max(0, int(rect.get("left", px - 60)) - 2),
                "top": max(0, int(rect.get("top", py - 20)) - 2),
                "width": rw + 4,
                "height": rh + 4,
            }
        else:
            elem_region = {"left": max(0, px - 120), "top": max(0, py - 22), "width": 240, "height": 44}

        raw_val = (uia_info.get("value") or uia_info.get("name") or "").strip()
        aid = str(uia_info.get("automation_id") or "").strip()
        cname = str(uia_info.get("name") or "").strip()
        ctype = str(uia_info.get("control_type") or "").strip()
        # NEVER treat DocumentControl (entire webpage root) as a stable single-value UIA target!
        has_stable_uia = (
            ctype != "DocumentControl"
            and (bool(aid) or (ctype in ("EditControl", "ComboBoxControl") and bool(cname)))
        )

        # If we will execute as `ocr_region` at runtime, run OCR on `elem_region` right now so preview == runtime 100% WYSIWYG!
        used_ocr = False
        if not has_stable_uia or not raw_val:
            try:
                vis = VisionEngine()
                ocr_txt = vis.read_text(region=elem_region, clean_mode="raw")
                if ocr_txt.strip():
                    raw_val = ocr_txt
                    used_ocr = True
            except Exception:
                pass
        cleaned = clean_extracted_text(str(raw_val), req.clean_mode)
        effective_mode = "uia_element" if (has_stable_uia and not used_ocr) else "ocr_region"
        return {
            "ok": True,
            "mode": effective_mode,
            "via": "uia" if effective_mode == "uia_element" else "uia_region_ocr",
            "text": cleaned,
            "region": elem_region,
            "window_title": (win.get("title") or "") if win else "",
            "process_name": (win.get("process") or "") if win else "",
            "control_name": cname,
            "automation_id": aid,
            "control_type": ctype,
            "label": aid or cname or ctype or "网页元素",
        }

    if req.mode == "clipboard":
        if req.send_copy:
            inp = InputEngine(human_like=False)
            time.sleep(0.12)
            inp.hotkey("ctrl+c")
            time.sleep(0.18)
        raw = get_clipboard_text()
        cleaned = clean_extracted_text(raw, req.clean_mode)
        return {"ok": True, "mode": "clipboard", "text": cleaned}

    raise HTTPException(400, f"不支持的提取模式: {req.mode}")


@router.post("/recorder/commit-extract")
def recorder_commit_extract(req: RecorderCommitExtractReq):
    """
    Commit an extracted result step into the active recording, cache its live value as a reusable
    variable, copy to clipboard (so pressing Ctrl+V automatically binds `{{var_name}}`!),
    and optionally append to a Data Pool.
    """
    from app.core.input_engine import set_clipboard_text

    vname = (req.var_name or "result_1").strip()
    preview_short = (req.live_text or "").replace("\n", " ")[:16]
    steps_to_add: list[dict[str, Any]] = []

    if req.mode == "ocr_region":
        steps_to_add.append(
            {
                "name": f"提取屏幕结果 → {{{{{vname}}}}}" + (f" ({preview_short})" if preview_short else ""),
                "type": "ocr_read",
                "params": {
                    "region": req.region,
                    "window_title": req.window_title,
                    "save_to": vname,
                    "clean_mode": req.clean_mode,
                    "copy_to_clipboard": req.copy_to_clipboard,
                },
            }
        )
    elif req.mode == "uia_element":
        steps_to_add.append(
            {
                "name": f"提取网页/控件内容 → {{{{{vname}}}}}" + (f" ({preview_short})" if preview_short else ""),
                "type": "uia_get_text",
                "comment": "免 CDP 原生元素读取（支持普通 Chrome/Edge/桌面软件，失败时自动降级到区域 OCR）",
                "params": {
                    "window_title": req.window_title,
                    "process_name": req.process_name,
                    "control_name": req.control_name,
                    "automation_id": req.automation_id,
                    "control_type": req.control_type,
                    "fallback_region": req.region,
                    "clean_mode": req.clean_mode,
                    "save_to": vname,
                    "copy_to_clipboard": req.copy_to_clipboard,
                },
            }
        )
    elif req.mode == "web_element":
        steps_to_add.append(
            {
                "name": f"提取网页元素 → {{{{{vname}}}}}" + (f" ({preview_short})" if preview_short else ""),
                "type": "web_extract",
                "params": {
                    "selector": req.selector,
                    "extract_type": req.extract_type or "inner_text",
                    "save_to": vname,
                    "clean_mode": req.clean_mode,
                    "copy_to_clipboard": req.copy_to_clipboard,
                },
            }
        )
    else:
        if req.send_copy:
            steps_to_add.append(
                {
                    "name": "复制选中内容 (CTRL+C)",
                    "type": "hotkey",
                    "params": {"keys": "ctrl+c"},
                }
            )
        steps_to_add.append(
            {
                "name": f"读取剪贴板 → {{{{{vname}}}}}" + (f" ({preview_short})" if preview_short else ""),
                "type": "clipboard_get",
                "params": {
                    "save_to": vname,
                    "clean_mode": req.clean_mode,
                },
            }
        )

    if req.push_pool_name:
        steps_to_add.append(
            {
                "name": f"写入数据池「{req.push_pool_name}」← {{{{{vname}}}}}",
                "type": "pool_push",
                "params": {
                    "pool_name": req.push_pool_name,
                    "value": f"{{{{{vname}}}}}",
                },
            }
        )
        if req.live_push_to_pool and req.live_text:
            try:
                pl = db.get_pool(req.push_pool_name, include_items=False)
                if pl:
                    db.push_pool_items(pl["id"], [req.live_text])
            except Exception:
                pass

    recorder.insert_steps(steps_to_add)
    recorder.set_live_var(vname, req.live_text)
    if req.copy_to_clipboard and req.live_text:
        try:
            set_clipboard_text(req.live_text)
        except Exception:
            pass
    return {"ok": True, "var_name": vname, "live_text": req.live_text, "recorder": recorder.status()}


@router.post("/recorder/live-approval")
def recorder_live_approval(req: RecorderLiveApprovalReq):
    """
    Execute a REAL Mobile Client approval roundtrip mid-recording!
    1. Captures cropped region/screen -> pushes to Runfold Mobile immediately
    2. Waits until user submits feedback on phone (or cancels)
    3. Writes feedback right into the exact target (target_x, target_y) input box (or clicks returned point!)
    4. Inserts the reusable `human_approval` step into the active recording!
    """
    global _live_apr_cancel_ev
    import threading
    from app.core.approval_engine import approval_manager
    from app.core.input_engine import InputEngine

    cancel_ev = threading.Event()
    _live_apr_cancel_ev = cancel_ev

    def _check_cancel():
        if cancel_ev.is_set():
            raise RuntimeError("已取消本次实时手机协助")

    if not recorder.is_recording:
        raise HTTPException(status_code=409, detail="录制已结束")
    st = recorder.status(compact=True)
    tx, ty = req.target_x, req.target_y
    if (tx is None or ty is None) and st.get("last_click_xy"):
        tx, ty = int(st["last_click_xy"][0]), int(st["last_click_xy"][1])

    apr_res = approval_manager.request_approval(
        run_id="live_record",
        workflow_id=st.get("target_workflow_id") or "",
        workflow_name="录制中实时手机协助",
        title=req.title,
        prompt=req.prompt,
        approval_type=req.approval_type,
        capture_mode=req.capture_mode,
        region=req.region,
        window_title=req.window_title,
        timeout_sec=req.timeout_sec,
        stop_checker=_check_cancel,
    )

    # Insert the reusable step into recording
    step = {
        "name": f"📱 {req.title}",
        "type": "human_approval",
        "params": {
            "title": req.title,
            "prompt": req.prompt,
            "approval_type": req.approval_type,
            "capture_mode": req.capture_mode,
            "region": req.region,
            "window_title": req.window_title,
            "save_to": req.save_to or "client_feedback",
            "auto_type_desktop": req.auto_type_desktop if req.approval_type == "text_input" else False,
            "auto_click_point": req.auto_click_point if req.approval_type == "click_point" else False,
            "target_x": tx,
            "target_y": ty,
            "clear_before": req.clear_before,
            "press_enter": req.press_enter,
            "timeout_sec": req.timeout_sec,
            "on_reject": "fail",
        },
    }
    _check_cancel()
    if apr_res.get("approved"):
        recorder.insert_steps([step], expected_session=st["session_id"])

    # Apply the phone's live feedback right onto the desktop (unless caller hides its modal first and calls /apply-feedback)
    if apr_res.get("approved") and not req.defer_apply:
        inp = InputEngine(human_like=False)
        time.sleep(0.15)
        if req.approval_type == "text_input" and req.auto_type_desktop and apr_res.get("text"):
            inp.smart_input(
                str(apr_res["text"]),
                mode="auto",
                click_x=tx,
                click_y=ty,
                clear_before=req.clear_before,
                press_enter=req.press_enter,
            )
        elif req.approval_type == "click_point" and req.auto_click_point and apr_res.get("point"):
            pt = apr_res["point"]
            inp.click(int(pt["x"]), int(pt["y"]))

    return {
        "ok": True,
        "approval": apr_res,
        "target_x": tx,
        "target_y": ty,
        "recorder": recorder.status(),
    }


@router.post("/recorder/apply-feedback")
def recorder_apply_feedback(req: RecorderApplyFeedbackReq):
    """Apply live mobile feedback onto an unobstructed desktop window after the floating modal closes."""
    from app.core.input_engine import InputEngine

    st = recorder.status()
    was_paused = st.get("paused", False)
    if not was_paused:
        recorder.pause()
    try:
        inp = InputEngine(human_like=False)
        time.sleep(0.12)
        tx, ty = req.target_x, req.target_y
        if (tx is None or ty is None) and st.get("last_click_xy"):
            tx, ty = int(st["last_click_xy"][0]), int(st["last_click_xy"][1])
        if req.approval_type == "text_input" and req.auto_type_desktop and req.text:
            inp.smart_input(
                str(req.text),
                mode="auto",
                click_x=tx,
                click_y=ty,
                clear_before=req.clear_before,
                press_enter=req.press_enter,
            )
        elif req.approval_type == "click_point" and req.auto_click_point and req.point:
            inp.click(int(req.point["x"]), int(req.point["y"]))
    finally:
        if not was_paused:
            recorder.resume()
    return {"ok": True}


@router.post("/recorder/cancel-live-approval")
def recorder_cancel_live_approval():
    global _live_apr_cancel_ev
    if _live_apr_cancel_ev:
        _live_apr_cancel_ev.set()
    return {"ok": True}


@router.post("/recorder/undo")
def recorder_undo():
    return recorder.undo_last_step()


@router.get("/recorder/context-data")
def recorder_context_data():
    """Returns pools (with sample JSON field names) + variables/secrets for the Floating Recording Director Bar."""
    bindings = recorder.active_pool_bindings()
    pools_out = []
    for pl in db.list_pools():
        detail = db.get_pool(pl["id"], include_items=True) or pl
        items = detail.get("items") or []
        avail_items = [it for it in items if it.get("status") == "available"]
        sample_item = avail_items[0] if avail_items else (items[0] if items else None)
        sample_val = sample_item["value"] if sample_item else None
        fields = list(sample_val.keys()) if isinstance(sample_val, dict) else []
        pools_out.append(
            {
                "id": pl["id"],
                "name": pl["name"],
                "mode": pl["mode"],
                "available_count": pl["available_count"],
                "fields": fields,
                "sample_value": sample_val,
                "loop_var": bindings.get(pl["id"]) or bindings.get(pl["name"]),
            }
        )
    vars_list = db.list_variables(reveal_secrets=False)
    plain_vars, secret_vars = db.get_all_vars_and_secrets()
    live_vars = recorder.status().get("live_vars", {})
    return {
        "pools": pools_out,
        "variables": vars_list,
        "live_vars": live_vars,
        "preview_values": {**plain_vars, **{f"secret.{k}": v for k, v in secret_vars.items()}, **live_vars},
    }


@router.post("/recorder/stop")
def recorder_stop(discard: bool = False):
    try:
        res = recorder.stop(discard=discard)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="录制尚未保存，已保留步骤，请重试") from exc
    wf_id = res.get("target_workflow_id")
    if wf_id:
        wf = db.get_workflow(wf_id)
        if wf:
            res["workflow"] = wf.model_dump()
    return res


@router.get("/toolbox/status")
def toolbox_status():
    return {"open": toolbox_manager.is_toolbox_open()}


@router.post("/toolbox/open")
def toolbox_open(req: ToolboxOpenReq = ToolboxOpenReq()):
    return toolbox_manager.open_toolbox(req.workflow_id)


@router.post("/toolbox/close")
def toolbox_close():
    return toolbox_manager.close_toolbox()


@router.get("/widget-state")
def widget_state():
    """Lightweight state feed polled by the Always-On-Top Native Floating Debug Toolbox."""
    wfs = [{"id": w.id, "name": w.name, "mode": w.mode} for w in db.list_workflows()]
    stats = db.get_stats()
    return {
        "workflows": wfs,
        "active_runs": runner.active_runs_info(),
        "recorder": recorder.status(),
        "pending_approvals": stats.get("pending_approvals", 0),
    }


@router.get("/mobile-info")
def mobile_info():
    """Returns Cloud Relay + Public Tunnel + LAN URLs so Mobile App works on both Wi-Fi & 4G/5G cellular."""
    ips = get_lan_ips()
    cfg = db.get_global_config()
    pin = (cfg.mobile_pin or "").strip()
    primary_ip = ips[0]
    lan_base = f"http://{primary_ip}:{SERVER_PORT}/mobile"
    suffix = f"?pin={quote(pin, safe='')}" if pin else ""
    lan_url = lan_base + suffix
    best_url, access_mode = tunnel_manager.get_best_mobile_url()
    relay_st = relay_client.status()
    if relay_st["connected"] and relay_st["mobile_url"]:
        best_url = relay_st["mobile_url"]
        access_mode = "cloud_relay"
    t_status = tunnel_manager.status()
    return {
        "port": SERVER_PORT,
        "lan_ips": ips,
        "primary_ip": primary_ip,
        "mobile_url": best_url,
        "lan_url": lan_url,
        "base_mobile_url": lan_base,
        "all_urls": [f"http://{ip}:{SERVER_PORT}/mobile" + suffix for ip in ips],
        "access_mode": access_mode,  # cloud_relay | tunnel | custom_public | lan
        "public_base_url": cfg.public_base_url or "",
        "pin_enabled": bool(pin),
        "mobile_pin": pin,
        "device_id": relay_st["device_id"],
        "device_name": relay_st["device_name"],
        "tunnel": t_status,
        "relay": relay_st,
        "pending_approvals": db.get_stats().get("pending_approvals", 0),
    }


class RelayConnectReq(BaseModel):
    relay_url: Optional[str] = None
    secret: Optional[str] = None


@router.get("/relay/status")
def relay_status():
    return relay_client.status()


@router.post("/relay/connect")
def relay_connect(req: RelayConnectReq = RelayConnectReq()):
    try:
        st = relay_client.start(relay_url=req.relay_url, secret=req.secret)
        return {**st, "mobile_info": mobile_info()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/relay/disconnect")
def relay_disconnect():
    st = relay_client.stop()
    return {**st, "mobile_info": mobile_info()}


@router.get("/tunnel/status")
def tunnel_status():
    return tunnel_manager.status()


@router.post("/tunnel/start")
def tunnel_start():
    try:
        st = tunnel_manager.start(port=SERVER_PORT)
        return {**st, "mobile_info": mobile_info()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/tunnel/stop")
def tunnel_stop():
    st = tunnel_manager.stop()
    return {**st, "mobile_info": mobile_info()}


@router.post("/tunnel/check")
def tunnel_check():
    tunnel_manager.check_now()
    return {"mobile_info": mobile_info()}


class AutostartReq(BaseModel):
    enabled: bool


@router.get("/env-check")
def env_check():
    from app.core.env_check import check_system_environment
    return check_system_environment()


@router.get("/autostart")
def get_autostart():
    from app.core.env_check import get_autostart_enabled
    return {"enabled": get_autostart_enabled()}


@router.post("/autostart")
def toggle_autostart(req: AutostartReq):
    from app.core.env_check import set_autostart_enabled
    try:
        return set_autostart_enabled(req.enabled)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/firewall/allow-lan")
def allow_lan_firewall():
    from app.core.env_check import add_lan_firewall_rule
    return add_lan_firewall_rule()


@router.get("/windows")
def get_windows():
    return list_windows()


@router.get("/uia/tree/{hwnd}")
def inspect_uia_tree(hwnd: int, max_depth: int = 4):
    try:
        return UIAEngine().inspect_window_tree(hwnd, max_depth=min(6, max(1, max_depth)))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/screen-preview")
def screen_preview(window_title: str = ""):
    try:
        return capture_to_base64_jpeg(window_title=window_title, max_width=1440, quality=78)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/vision/match-test")
def test_image_match(req: ImageMatchTestReq):
    try:
        eng = VisionEngine()
        matches = eng.find_image(
            template=req.template,
            confidence=req.confidence,
            window_title=req.window_title,
            grayscale=req.grayscale,
            multi_scale=req.multi_scale,
            find_all=True,
        )
        return {"found": bool(matches), "matches": matches or []}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/vision/ocr-scan")
def ocr_scan(req: OCRScanReq = OCRScanReq()):
    try:
        eng = VisionEngine()
        items = eng.scan_ocr(region=req.region, window_title=req.window_title, min_confidence=req.min_confidence)
        full_text = "\n".join(str(it.get("text", "")) for it in items if it.get("text"))
        return {"count": len(items), "items": items, "full_text": full_text}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/browser/cdp-status")
def browser_cdp_status(cdp_url: str = "http://127.0.0.1:9222"):
    return check_cdp_status(cdp_url)


@router.post("/browser/launch-cdp")
def browser_launch_cdp(req: LaunchCDPReq = LaunchCDPReq()):
    try:
        return launch_browser_with_cdp(
            channel=req.channel,
            port=req.port,
            use_dedicated_profile=req.use_dedicated_profile,
            start_url=req.start_url,
            fullscreen=req.fullscreen,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/browser/pick-element")
def browser_pick_element(req: WebPickReq = WebPickReq()):
    try:
        return pick_web_element_over_cdp(cdp_url=req.cdp_url, tab_index=req.tab_index)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/browser/verify-selector")
def browser_verify_selector(req: WebVerifyReq):
    """配置期校验：该选择器能否命中、是否可见可点，并在页面上高亮回显。"""
    try:
        return verify_web_selector_over_cdp(
            cdp_url=req.cdp_url,
            tab_index=req.tab_index,
            selector=req.selector,
            parent_selector=req.parent_selector,
            parent_index=req.parent_index,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/browser/detection-report")
def browser_detection_report(req: WebPickReq = WebPickReq()):
    """配置期环境体检：列出站点实际可采集的自动化信号与风险项。"""
    try:
        return inspect_web_detection_over_cdp(cdp_url=req.cdp_url, tab_index=req.tab_index)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/browser/pick-similar")
def browser_pick_similar(req: WebPickReq = WebPickReq()):
    """2-click interactive similar-card selector capturer over CDP."""
    try:
        return pick_similar_web_elements_over_cdp(cdp_url=req.cdp_url, tab_index=req.tab_index)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class ListPickWebReq(BaseModel):
    cdp_url: str = "http://127.0.0.1:9222"
    tab_index: Optional[int] = None
    tab_match: str = ""
    auto_hide_studio: bool = True
    mode: str = "items"  # items = 选循环项；inner = 在已保存的循环项内部选点击目标
    selector: str = ""


class ListPickDesktopReq(BaseModel):
    window_title: str = ""
    hwnd: int = 0
    process_pattern: str = ""
    auto_hide_studio: bool = True


class ListPreviewReq(BaseModel):
    source_mode: str = "ocr_items"  # web_cards | uia_items | ocr_items | image_items | grid_step
    selector: str = ""
    cdp_url: str = "http://127.0.0.1:9222"
    tab_index: Optional[int] = None
    tab_match: str = ""
    query: str = ""
    exact: bool = False
    template: str = ""
    confidence: float = 0.82
    region: Optional[dict[str, int]] = None
    window_title: str = ""
    window_hwnd: int = 0
    uia_control_type: str = "ListItemControl,DataItemControl,TreeItemControl"
    uia_control_name: str = ""
    uia_class_name: str = ""
    uia_automation_id: str = ""
    uia_container: Optional[dict[str, Any]] = None
    uia_size: Optional[dict[str, int]] = None
    start_x: int = 0
    start_y: int = 0
    step_x: int = 0
    step_y: int = 90
    count: int = 6
    filter: Optional[Any] = None
    highlight: bool = False
    highlight_ms: int = 6000


@router.get("/browser/tabs")
def browser_tabs(cdp_url: str = "http://127.0.0.1:9222"):
    """List open browser tabs so the user can pick the target window/tab before capturing list items."""
    from app.core.web_engine import WebSession

    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url)
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url)
        tabs = sess.list_tabs()
        return {"ok": True, "tabs": tabs, "count": len(tabs)}
    except Exception as e:
        return {"ok": False, "tabs": [], "count": 0, "detail": f"无法连接浏览器调试端口：{e}"}
    finally:
        try:
            sess.close()
        except Exception:
            pass


@router.post("/list/pick-web")
def pick_list_web(req: ListPickWebReq):
    """
    Activate the chosen browser tab and run the single-click list picker: hovering live-highlights EVERY
    element the derived selector matches (exactly what the loop will iterate); ↑/↓ adjusts the item level.
    """
    try:
        res = pick_list_items_over_cdp(
            cdp_url=req.cdp_url,
            tab_index=req.tab_index,
            tab_match=req.tab_match,
            auto_hide_studio=req.auto_hide_studio,
            mode=req.mode,
            selector=req.selector,
        )
        return res or {"cancelled": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/list/pick-desktop")
def pick_list_desktop(req: ListPickDesktopReq):
    """
    Pop up the chosen desktop window and run the interactive list picker: hovering any row live-highlights
    EVERY sibling item that will be looped; ↑/↓ adjusts the item level; click confirms.
    """
    try:
        return run_pick_list_subprocess(
            window_title=req.window_title,
            hwnd=req.hwnd,
            process_pattern=req.process_pattern,
            auto_hide_studio=req.auto_hide_studio,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _rect_from_hit(h: dict[str, Any]) -> dict[str, int]:
    r = h.get("rect")
    if isinstance(r, dict) and r.get("width"):
        return {"left": int(r["left"]), "top": int(r["top"]), "width": int(r["width"]), "height": int(r["height"])}
    if h.get("left") is not None and h.get("width"):
        return {"left": int(h["left"]), "top": int(h["top"]), "width": int(h["width"]), "height": int(h["height"])}
    cx, cy = int(h.get("cx", 0)), int(h.get("cy", 0))
    return {"left": cx - 16, "top": cy - 10, "width": 32, "height": 20}


@router.post("/list/preview")
def preview_list_items(req: ListPreviewReq):
    """
    Preview the items a loop_list step would iterate — INCLUDING the configured filter — and optionally
    highlight them live (green = enters the loop, grey = filtered out).
    """
    mode = (req.source_mode or "ocr_items").strip()
    fspec = normalize_filter(req.filter)
    try:
        # ── desktop UIA ────────────────────────────────────────────────────────────────
        if mode == "uia_items":
            hits = UIAEngine().find_list_items(
                window_title=req.window_title,
                control_type=req.uia_control_type,
                control_name=req.uia_control_name,
                region=req.region,
                class_name=req.uia_class_name,
                automation_id=req.uia_automation_id,
                container=req.uia_container,
                size=req.uia_size,
            )
            items = [
                {
                    "index": i,
                    "text": h.get("text") or "",
                    "name": h.get("name") or "",
                    "automation_id": h.get("automation_id") or "",
                    "control_type": h.get("control_type") or "",
                    "class_name": h.get("class_name") or "",
                    "cx": h.get("cx"),
                    "cy": h.get("cy"),
                    "rect": _rect_from_hit(h),
                }
                for i, h in enumerate(hits)
            ]
            passed, rejected = split_items(items, fspec)
            highlighted = False
            if req.highlight and items:
                run_highlight_rects_async(
                    rects=[{"rect": it["rect"], "pass": it in passed} for it in items],
                    duration_ms=req.highlight_ms,
                    title=req.window_title or "桌面窗口",
                )
                highlighted = True
            return {
                "ok": True,
                "count": len(items),
                "pass_count": len(passed),
                "filtered_count": len(rejected),
                "samples": [f"{(it['text'] or it['control_type'])[:36]} ({it['cx']},{it['cy']})" for it in passed[:6]],
                "first_xy": [passed[0]["cx"], passed[0]["cy"]] if passed else None,
                "items": [{**it, "pass": it in passed} for it in items[:40]],
                "highlighted": highlighted,
                "filter_desc": describe_filter(fspec),
            }

        # ── browser DOM ────────────────────────────────────────────────────────────────
        if mode == "web_cards":
            if not req.selector.strip():
                return {"ok": False, "count": 0, "items": [], "detail": "请先点击「选择元素」拾取列表项，或手动填写选择器"}
            from app.core.web_engine import WebSession

            sess = WebSession(default_mode="cdp", default_cdp_url=req.cdp_url)
            try:
                sess.connect(mode="cdp", cdp_url=req.cdp_url)
                tab = sess.resolve_target_page(tab_index=req.tab_index, tab_match=req.tab_match)
                items = sess.query_list_items(req.selector)
                passed, rejected = split_items(items, fspec)
                highlighted = False
                if req.highlight and items:
                    try:
                        sess.highlight_list_items(
                            marks=[
                                {
                                    "uid": it.get("uid", ""),
                                    "index": it.get("index", i),
                                    "selector": req.selector,
                                    "pass": it in passed,
                                }
                                for i, it in enumerate(items)
                            ],
                            duration_ms=req.highlight_ms,
                        )
                        highlighted = True
                    except Exception:
                        highlighted = False
                return {
                    "ok": True,
                    "count": len(items),
                    "pass_count": len(passed),
                    "filtered_count": len(rejected),
                    "samples": [it["text"][:48] for it in passed[:6]],
                    "first_xy": None,
                    "tab": tab,
                    "items": [
                        {
                            "index": it.get("index", i),
                            "text": it.get("text", ""),
                            "href": it.get("href", ""),
                            "id": it.get("did", ""),
                            "attrs": it.get("attrs", {}),
                            "pass": it in passed,
                        }
                        for i, it in enumerate(items[:40])
                    ],
                    "highlighted": highlighted,
                    "filter_desc": describe_filter(fspec),
                }
            finally:
                sess.close()

        eng = VisionEngine()

        # ── OCR text items ─────────────────────────────────────────────────────────────
        if mode == "ocr_items":
            if not req.query.strip():
                return {"ok": False, "count": 0, "samples": [], "detail": "请输入卡片按钮文字"}
            hits = eng.find_all_texts(
                query=req.query,
                region=req.region,
                window_title=req.window_title,
                exact=req.exact,
            )
            items = [
                {"index": i, "text": h.get("text", ""), "cx": h.get("cx"), "cy": h.get("cy"), "rect": _rect_from_hit(h)}
                for i, h in enumerate(hits)
            ]
            passed, rejected = split_items(items, fspec)
            highlighted = False
            if req.highlight and items:
                run_highlight_rects_async(
                    rects=[{"rect": it["rect"], "pass": it in passed} for it in items],
                    duration_ms=req.highlight_ms,
                    title=req.window_title or "屏幕",
                )
                highlighted = True
            return {
                "ok": True,
                "count": len(items),
                "pass_count": len(passed),
                "filtered_count": len(rejected),
                "samples": [f"{it['text']} ({it['cx']},{it['cy']})" for it in passed[:6]],
                "first_xy": [passed[0]["cx"], passed[0]["cy"]] if passed else None,
                "items": [{**it, "pass": it in passed} for it in items[:40]],
                "highlighted": highlighted,
                "filter_desc": describe_filter(fspec),
            }

        # ── image template items ───────────────────────────────────────────────────────
        if mode == "image_items":
            if not req.template.strip():
                return {"ok": False, "count": 0, "samples": [], "detail": "请先框选卡片特征按钮"}
            hits = eng.find_image(
                template=req.template,
                confidence=req.confidence,
                region=req.region,
                window_title=req.window_title,
                find_all=True,
            ) or []
            items = [
                {"index": i, "text": "", "cx": h.get("cx"), "cy": h.get("cy"), "rect": _rect_from_hit(h)}
                for i, h in enumerate(hits)
            ]
            passed, rejected = split_items(items, fspec)
            highlighted = False
            if req.highlight and items:
                run_highlight_rects_async(
                    rects=[{"rect": it["rect"], "pass": it in passed} for it in items],
                    duration_ms=req.highlight_ms,
                    title=req.window_title or "屏幕",
                )
                highlighted = True
            return {
                "ok": True,
                "count": len(items),
                "pass_count": len(passed),
                "filtered_count": len(rejected),
                "samples": [f"卡片 #{i + 1} ({it['cx']},{it['cy']})" for i, it in enumerate(passed[:6])],
                "first_xy": [passed[0]["cx"], passed[0]["cy"]] if passed else None,
                "items": [{**it, "pass": it in passed} for it in items[:40]],
                "highlighted": highlighted,
                "filter_desc": describe_filter(fspec),
            }

        if mode == "grid_step":
            pts = [
                [req.start_x + req.step_x * i, req.start_y + req.step_y * i]
                for i in range(max(1, min(30, req.count)))
            ]
            return {
                "ok": True,
                "count": len(pts),
                "pass_count": len(pts),
                "filtered_count": 0,
                "samples": [f"#{i + 1} ({x},{y})" for i, (x, y) in enumerate(pts[:6])],
                "first_xy": pts[0] if pts else None,
                "items": [],
                "highlighted": False,
                "filter_desc": describe_filter(fspec),
            }

        return {"ok": False, "count": 0, "samples": [], "detail": f"未知列表模式: {mode}"}
    except Exception as e:
        return {"ok": False, "count": 0, "samples": [], "detail": str(e)}


class TwoPointListResolveReq(BaseModel):
    p1: list[int]
    p2: list[int]
    region: Optional[dict[str, int]] = None


@router.post("/list/resolve-two-points")
def resolve_two_points_list(req: TwoPointListResolveReq):
    """
    Zero-CDP Universal 2-Click Card/List Resolver (same seamless Zero-CDP trick as Extract Web Element!).
    Works on ANY regular Chrome/Edge (opened from Windows Search), Desktop app, or Remote Desktop:
    1. Reads concise button/label text at both clicked cards via UIA + tight-box OCR.
    2. If both points share the same repeating button text (e.g. '立即沟通' / '打招呼' / '查看'),
       automatically resolves to resilient `ocr_items` mode and counts all live cards on screen!
    3. Otherwise automatically resolves to `grid_step` with exact (step_x, step_y) stride!
    """
    if len(req.p1) < 2 or len(req.p2) < 2:
        return {"ok": False, "detail": "需要提供第 1 张和第 2 张卡片的点击坐标"}
    x1, y1 = int(req.p1[0]), int(req.p1[1])
    x2, y2 = int(req.p2[0]), int(req.p2[1])

    from app.core.window_engine import UIAEngine
    vis = VisionEngine()
    uia = UIAEngine()

    def _probe_label(px: int, py: int) -> str:
        # 1. Try UIA concise leaf text first
        try:
            info = uia.control_from_point(px, py) or {}
            ctype = str(info.get("control_type") or "")
            if ctype != "DocumentControl":
                cand = str(info.get("name") or info.get("value") or "").strip()
                if 1 <= len(cand) <= 18 and "\n" not in cand:
                    return cand
        except Exception:
            pass
        # 2. Tight OCR box around clicked point
        try:
            box = {"left": max(0, px - 68), "top": max(0, py - 18), "width": 136, "height": 36}
            txt = vis.read_text(region=box, clean_mode="single_line")
            if 1 <= len(txt) <= 18:
                return txt
        except Exception:
            pass
        return ""

    t1 = _probe_label(x1, y1)
    t2 = _probe_label(x2, y2)

    # Case A: Both clicked spots share the same repeating button/entry label -> resilient `ocr_items`!
    common_q = ""
    if t1 and t2:
        n1, n2 = t1.strip().lower(), t2.strip().lower()
        if n1 == n2:
            common_q = t1.strip()
        elif len(n1) >= 2 and n1 in n2:
            common_q = t1.strip()
        elif len(n2) >= 2 and n2 in n1:
            common_q = t2.strip()

    if common_q and len(common_q) <= 16:
        try:
            hits = vis.find_all_texts(query=common_q, region=req.region, exact=False)
            if len(hits) >= 2:
                return {
                    "ok": True,
                    "via": "zero_cdp_ocr",
                    "resolved_mode": "ocr_items",
                    "query": common_q,
                    "count": len(hits),
                    "first_xy": [x1, y1],
                    "samples": [f"{h['text']} ({h['cx']},{h['cy']})" for h in hits[:6]],
                    "summary": f"免 CDP 识别到 {len(hits)} 个「{common_q}」入口（自动找字遍历，滚屏/数量变化均适用）",
                }
        except Exception:
            pass

    # Case B: Cards have distinct titles (e.g. '张三' vs '李四') -> exact `grid_step` stride!
    dx = x2 - x1
    dy = y2 - y1
    est_count = 6
    if abs(dy) >= 24:
        est_count = max(3, min(15, int(680 // max(24, abs(dy)))))
    elif abs(dx) >= 40:
        est_count = max(3, min(10, int(1200 // max(40, abs(dx)))))
    samples = [s for s in (t1, t2) if s]
    return {
        "ok": True,
        "via": "zero_cdp_grid",
        "resolved_mode": "grid_step",
        "start_x": x1,
        "start_y": y1,
        "step_x": dx,
        "step_y": dy,
        "count": est_count,
        "first_xy": [x1, y1],
        "samples": samples,
        "summary": f"免 CDP 步进识别成功：首卡 ({x1},{y1}) · 间距 Δ({dx:+d},{dy:+d})px"
        + (f"（样本：{' / '.join(samples[:2])}）" if samples else ""),
    }
