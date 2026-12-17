"""Screen action recorder, live variable extraction, mid-recording assistance, and floating toolbox endpoints."""
from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.core.overlay_tools import run_pick_point_subprocess, toolbox_manager
from app.core.recorder import recorder
from app.core.runner import runner
from app.core.web_engine import check_cdp_status, pick_web_element_over_cdp
from app.core.window_engine import list_windows
from app.database import db

router = APIRouter()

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


@router.get("/recorder/status")
def recorder_status(compact: bool = False):
    return recorder.status(compact=compact)


@router.post("/recorder/start")
def recorder_start(req: RecorderStartReq = RecorderStartReq()):
    try:
        if not list_windows():
            raise HTTPException(409, "未检测到可录制的桌面窗口。请在已登录的 Windows 桌面启动 Runfold。")
        st = recorder.start(**req.model_dump(exclude={"show_pill"}))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "无法访问桌面或启动键鼠监听。请确认桌面已解锁并在当前用户会话中重试。") from exc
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
    live_secret_key: str = ""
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
def recorder_insert_step(req: RecorderInsertReq, request: Request):
    """Mid-recording director injection with nested scope stack, card-relative offset, & seamless live click/type!"""
    if not recorder.is_recording:
        raise HTTPException(status_code=409, detail="录制已结束")
    if req.live_secret_key:
        # The native picker sends a reference only. Keep plaintext out of both
        # the context response and the recorded step, even on a paired client.
        from app.api.remote import local_only

        local_only(request)
        step = req.steps[0] if len(req.steps) == 1 else {}
        params = step.get("params")
        if (step.get("type") != "text_input" or not isinstance(params, dict)
                or params.get("text") != "{{secret." + req.live_secret_key + "}}"
                or req.live_type_text or req.live_click_only or req.live_click_web_selector):
            raise HTTPException(422, "预览凭据与录制步骤不匹配")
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
        text = req.live_type_text
        if req.live_secret_key:
            text = db.get_secret_value(req.live_secret_key)
            if not text:
                raise HTTPException(409, "凭据不可用，请检查后重新选择")
        if text:
            if (cx is None or cy is None) and not req.live_click_web_selector and st.get("last_click_xy"):
                cx, cy = st["last_click_xy"]
            InputEngine(human_like=False).smart_input(
                text, mode="auto", click_x=cx, click_y=cy,
                clear_before=req.live_clear_before, press_enter=req.live_press_enter,
            )
        elif req.live_click_only and not req.live_click_web_selector:
            InputEngine(human_like=False).click(cx, cy, button="left", clicks=1)

    if req.live_click_only and not req.live_click_web_selector and (req.live_click_x is None or req.live_click_y is None):
        raise HTTPException(status_code=422, detail="缺少点击坐标")
    if req.live_type_text or req.live_secret_key or req.live_click_web_selector or req.live_click_only:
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
def recorder_context_data(response: Response):
    """Returns pools (with schema field names & linked paths) + variables/secrets for the Floating Recording Director Bar."""
    response.headers["Cache-Control"] = "private, no-store"
    bindings = recorder.active_pool_bindings()
    all_pools = db.list_pools(with_samples=True)
    pools_by_id = {p["id"]: p for p in all_pools}
    pools_out = []
    for pl in all_pools:
        sample_val = pl["sample_value"]
        schema_fields = pl.get("fields") or []
        if schema_fields:
            fields: list[str] = []
            for f in schema_fields:
                fkey = f["field_key"]
                if f["field_type"] == "link" and not f.get("config", {}).get("allow_multiple"):
                    target_pl = pools_by_id.get(f.get("config", {}).get("target_pool_id", ""))
                    t_fields = target_pl.get("fields") or [] if target_pl else []
                    if t_fields:
                        for tf in t_fields:
                            if tf["field_type"] not in ("link", "lookup", "rollup"):
                                fields.append(f"{fkey}.{tf['field_key']}")
                        continue
                fields.append(fkey)
        else:
            fields = list(sample_val.keys()) if isinstance(sample_val, dict) else []
        pools_out.append(
            {
                "id": pl["id"],
                "name": pl["name"],
                "mode": pl["mode"],
                "available_count": pl["available_count"],
                "fields": fields,
                "schema_fields": schema_fields,
                "views": pl.get("views") or [],
                "sample_value": sample_val,
                "loop_var": bindings.get(pl["id"]) or bindings.get(pl["name"]),
            }
        )
    vars_list = db.list_variables(reveal_secrets=False)
    plain_vars = {item["key"]: item["value"] for item in vars_list if not item["is_secret"]}
    live_vars = recorder.status(compact=True)["live_vars"]
    return {
        "pools": pools_out,
        "variables": vars_list,
        "live_vars": live_vars,
        "preview_values": {**plain_vars, **live_vars},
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
    status = recorder.status(compact=True)
    return {
        **db.toolbox_summary(),
        "active_runs": [
            {"run_id": run["run_id"], "current_step_name": run.get("current_step_name", "")}
            for run in runner.active_runs_info()
        ],
        "recorder": {key: status[key] for key in ("recording", "paused", "save_failed", "step_count")},
    }

