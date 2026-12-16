"""Step actions, conditions and waits used for both test runs and full workflows."""
from __future__ import annotations

import json
import os
import random
import re
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable, Optional

from app.config import THUMBNAILS_DIR
from app.core.approval_engine import approval_manager
from app.core.extracted_text import clean_extracted_text
from app.core.list_loop import execute_list_items
from app.core.run_context import (
    SkipRemainingError, StopRequestedError, TakeoverRecordError, _LoopBreakSignal,
    _LoopContinueSignal, _LoopFrame, _TEMPLATE_RE, _coerce_input_text,
    _maybe_parse_json_container, _safe_int, render_template,
)
from app.core.input_engine import (
    REMOTE_DESKTOP_PROCESSES, get_clipboard_text, get_cursor_pos, is_remote_desktop_foreground,
    is_running_as_admin, set_clipboard_text,
)
from app.core.runtime_display import display_text
from app.core.readiness import poll_until, wait_for_patch, wait_for_screen
from app.core.script_sdk import ExecutionContext
from app.core.vision_engine import capture_to_file
from app.core.web_engine import WebAccessRestricted
from app.core.workflow_contract import parse_args
from app.core.window_engine import activate_window, find_window, resolve_coords, wait_window
from app.database import db
from app.models import WorkflowSettings, WorkflowStep

if TYPE_CHECKING:
    from app.core.runner import ActiveRunHandle


class StepExecutor(ABC):
    """Run individual steps. Nested branches re-enter the runner for the usual stop and retry checks."""

    @abstractmethod
    def _run_steps_list(
        self,
        steps: list[WorkflowStep],
        ctx: ExecutionContext,
        settings: WorkflowSettings,
        handle: Optional[ActiveRunHandle],
        emit_log: Callable[..., None],
        depth: int = 0,
        workflow_id: str = "",
    ) -> int:
        """Execute a sequence using the current workflow's debugging and error policy."""

    def _exec_python_code(self, code: str, ctx: ExecutionContext) -> None:
        ns: dict[str, Any] = {
            "ctx": ctx,
            "vars": ctx.vars,
            "secrets": ctx.secrets,
            "log": ctx.log,
            "sleep": ctx.sleep,
            "time": time,
            "json": json,
            "re": re,
            "random": random,
            "os": os,
            "__name__": "__autoforge_script__",
        }
        compiled = compile(code, "<autoforge_script>", "exec")
        exec(compiled, ns, ns)

    def _eval_expr(self, expr: str, ctx: ExecutionContext) -> Any:
        # IMPORTANT: In Python 3, generator expressions & comprehensions inside eval()
        # resolve free variables against `globals`, NOT `locals`. Passing a single unified
        # globals dict ensures `any(... vars.get(...) for k in ...)` sees ctx.vars cleanly
        # instead of falling back to Python's builtin `vars()` function!
        env: dict[str, Any] = {
            "__builtins__": __builtins__,
            "ctx": ctx,
            "vars": ctx.vars,
            "secrets": ctx.secrets,
            "len": len,
            "int": int,
            "float": float,
            "str": str,
            "bool": bool,
            "list": list,
            "dict": dict,
            "min": min,
            "max": max,
            "sum": sum,
            "any": any,
            "all": all,
            "re": re,
            **ctx.vars,
        }
        return eval(expr, env, env)

    @staticmethod
    def _reserve_web_action(ctx: ExecutionContext, settings: WorkflowSettings) -> None:
        ctx.web.wait_for_action_slot(settings.web_action_interval_ms, ctx.sleep,
                                     limit=settings.web_action_limit, stop_text=settings.web_stop_text)

    def _execute_step_core(
        self,
        step: WorkflowStep,
        ctx: ExecutionContext,
        settings: WorkflowSettings,
        handle: Optional[ActiveRunHandle],
        depth: int,
        emit_log: Optional[Callable[..., None]] = None,
        workflow_id: str = "",
        next_step: Optional[WorkflowStep] = None,
    ) -> Any:
        log_fn = emit_log or (lambda m, lvl="info", *_a: ctx.log(m, lvl))
        raw_params = step.params or {}
        if step.type == "pool_push":
            # Parse structured templates before inserting OCR text containing quotes or newlines.
            raw = raw_params.get("value")
            if isinstance(raw, str) and raw.lstrip().startswith(("{", "[")) and not _TEMPLATE_RE.fullmatch(raw.strip()):
                try:
                    raw_params = {**raw_params, "value": json.loads(raw)}
                except json.JSONDecodeError:
                    pass  # A template may also have unquoted numeric placeholders.
        if step.type in ("python_script", "condition_if"):
            p = dict(raw_params)
        else:
            p = render_template(raw_params, ctx.vars, ctx.secrets)

        t = step.type

        # ---- 1. Mouse & Keyboard ----
        if t == "mouse_move":
            x, y = resolve_coords(
                int(p.get("rel_x", p.get("x", 0))) if p.get("relative_to_window") else int(p.get("x", 0)),
                int(p.get("rel_y", p.get("y", 0))) if p.get("relative_to_window") else int(p.get("y", 0)),
                window_title=str(p.get("window_title", "")),
                relative_to_window=bool(p.get("relative_to_window", False)),
            )
            return ctx._input_engine.move_to(x, y, jitter_px=int(p.get("jitter_px", 0)))

        if t == "mouse_click":
            if p.get("activate_window") and p.get("window_title"):
                activate_window(
                    title_pattern=str(p["window_title"]),
                    timeout_sec=3.0,
                    allow_studio_host=bool(p.get("allow_studio_host", False)),
                )

            # Smart Browser Tab Click: prefer exact UIA TabItem match (immune to tab reordering!), fallback to (x, y)
            tab_name = str(p.get("tab_name") or "").strip()
            if tab_name:
                proc_pat = str(p.get("process_pattern") or "").strip()
                try:
                    if proc_pat:
                        activate_window(process_pattern=proc_pat, timeout_sec=2.5, allow_studio_host=True)
                        ctx.sleep(0.10)
                    ctx.uia.click_control(
                        process_name=proc_pat,
                        control_name=tab_name,
                        control_type="TabItemControl",
                        timeout_sec=1.8,
                        button=str(p.get("button", "left")),
                        clicks=int(p.get("clicks", 1)),
                        input_engine=ctx._input_engine,
                    )
                    return {"tab_clicked": tab_name, "via": "uia"}
                except (StopRequestedError, TakeoverRecordError):
                    raise
                except Exception:
                    # Gracefully fall back to recorded coordinates if tab title changed
                    pass

            x, y = self._click_position(p, ctx)
            if p.get("ready_patch") and p.get("check_ready", True) and settings.smart_pacing:
                remote = is_remote_desktop_foreground()
                deadline = time.perf_counter() + (7.5 if remote else 2.8)
                wait_for_patch(ctx, THUMBNAILS_DIR / str(p["ready_patch"]), lambda: (x, y), deadline)
                ctx.check_stop()

            return ctx._input_engine.click(
                x, y,
                button=str(p.get("button", "left")),
                clicks=int(p.get("clicks", 1)),
                jitter_px=int(p.get("jitter_px", 0)),
                hold_ms=int(p.get("hold_ms", 0)),
            )

        if t == "mouse_drag":
            use_rel = bool(p.get("relative_to_window", False))
            wt = str(p.get("window_title", ""))
            if use_rel and wt:
                activate_window(title_pattern=wt, timeout_sec=3.0, allow_studio_host=bool(p.get("allow_studio_host", False)))
            x1, y1 = resolve_coords(
                int(p.get("rel_x1", p.get("x1", 0))) if use_rel else int(p.get("x1", 0)),
                int(p.get("rel_y1", p.get("y1", 0))) if use_rel else int(p.get("y1", 0)),
                window_title=wt,
                relative_to_window=use_rel,
            )
            x2, y2 = resolve_coords(
                int(p.get("rel_x2", p.get("x2", 0))) if use_rel else int(p.get("x2", 0)),
                int(p.get("rel_y2", p.get("y2", 0))) if use_rel else int(p.get("y2", 0)),
                window_title=wt,
                relative_to_window=use_rel,
            )
            ctx._input_engine.drag(
                x1,
                y1,
                x2,
                y2,
                button=str(p.get("button", "left")),
                duration_sec=float(p.get("duration_sec", 0.45)),
            )
            return True

        if t == "mouse_scroll":
            use_rel = bool(p.get("relative_to_window", False))
            wt = str(p.get("window_title", ""))
            if use_rel and wt:
                activate_window(title_pattern=wt, timeout_sec=3.0, allow_studio_host=bool(p.get("allow_studio_host", False)))
            x = int(p["x"]) if p.get("x") not in (None, "") else None
            y = int(p["y"]) if p.get("y") not in (None, "") else None
            if use_rel and wt and p.get("rel_x") not in (None, "") and p.get("rel_y") not in (None, ""):
                x, y = resolve_coords(
                    int(p["rel_x"]),
                    int(p["rel_y"]),
                    window_title=wt,
                    relative_to_window=True,
                )
            ctx._input_engine.scroll(
                clicks=int(p.get("clicks", -3)),
                x=x,
                y=y,
                horizontal=bool(p.get("horizontal", False)),
            )
            return True

        if t == "key_press":
            ctx._input_engine.key_press(str(p.get("key", "enter")), count=int(p.get("count", 1)), hold_ms=int(p.get("hold_ms", 0)))
            return True

        if t == "hotkey":
            ctx._input_engine.hotkey(str(p.get("keys", "ctrl+c")))
            return True

        # ---- 2. Smart Input Box Control ----
        if t == "text_input":
            cx, cy = None, None
            if p.get("click_first"):
                use_rel = bool(p.get("relative_to_window", False))
                rx = int(p.get("rel_x", p.get("x", 0))) if use_rel else int(p.get("x", 0))
                ry = int(p.get("rel_y", p.get("y", 0))) if use_rel else int(p.get("y", 0))
                cx, cy = resolve_coords(rx, ry, window_title=str(p.get("window_title", "")), relative_to_window=use_rel)
            final_text = _coerce_input_text(raw_params.get("text"), p.get("text", ""), log_fn, step.id, step.name)
            if is_remote_desktop_foreground() and not is_running_as_admin():
                log_fn(
                    "⚠ 检测到当前前台为向日葵/远程桌面软件，而本服务非管理员权限；若输入被系统拦截，请右键「启动_Runfold.bat」以管理员身份运行",
                    "warn",
                    step.id,
                    step.name,
                )
            ctx._input_engine.smart_input(
                text=final_text,
                mode=str(p.get("mode", "auto")),
                click_x=cx,
                click_y=cy,
                clear_before=bool(p.get("clear_before", False)),
                press_enter=bool(p.get("press_enter", False)),
                char_delay_ms=int(p.get("char_delay_ms", 20)),
                restore_clipboard=bool(p.get("restore_clipboard", True)),
            )
            return True

        if t == "clipboard_set":
            set_clipboard_text(str(p.get("text", "")))
            return True

        if t == "clipboard_get":
            txt = clean_extracted_text(get_clipboard_text(), str(p.get("clean_mode", "trim")))
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = txt
            return txt

        # ---- 3. Window & Desktop UIA ----
        if t == "file_search":
            key = str(p.get("save_to") or "file_path").strip() or "file_path"
            ctx.vars.pop(key, None)
            result = ctx.find_file(
                str(p.get("directory") or ""), str(p.get("pattern") or ""),
                recursive=bool(p.get("recursive", True)), mode=str(p.get("mode") or "unique"),
                open_result=bool(p.get("open_result")), timeout_sec=float(p.get("timeout_sec", 30)),
            )
            ctx.vars[key] = result
            return result

        if t == "app_launch":
            target = str(p.get("target", ""))
            args = str(p.get("args", ""))
            pid = ctx.window.launch(target, args)
            if p.get("wait_ms"):
                ctx.sleep(int(p["wait_ms"]) / 1000.0)
            return {"pid": pid}

        if t == "window_activate":
            move_rect = None
            if p.get("resize_w") and p.get("resize_h"):
                move_rect = (int(p.get("move_x", 0)), int(p.get("move_y", 0)), int(p["resize_w"]), int(p["resize_h"]))
            win_res = activate_window(
                title_pattern=str(p.get("title_pattern", "")),
                process_pattern=str(p.get("process_pattern", "")),
                timeout_sec=float(p.get("timeout_sec", 5.0)),
                maximize=bool(p.get("maximize", False)),
                move_rect=move_rect,
                allow_studio_host=bool(p.get("allow_studio_host", False)),
            )
            if win_res and win_res.get("title"):
                ctx._last_window_title = str(p.get("title_pattern") or win_res["title"])
            return win_res

        if t == "window_wait":
            win_res = wait_window(
                title_pattern=str(p.get("title_pattern", "")),
                process_pattern=str(p.get("process_pattern", "")),
                state=str(p.get("state", "appear")),
                timeout_sec=float(p.get("timeout_sec", 15.0)),
            )
            if win_res and win_res.get("title"):
                ctx._last_window_title = str(p.get("title_pattern") or win_res["title"])
            return win_res

        if t == "uia_click":
            wt = str(p.get("window_title", "")) or getattr(ctx, "_last_window_title", "")
            if wt:
                ctx._last_window_title = wt
            return ctx.uia.click_control(
                window_title=wt,
                process_name=str(p.get("process_name", "")),
                control_name=str(p.get("control_name", "")),
                automation_id=str(p.get("automation_id", "")),
                control_type=str(p.get("control_type", "")),
                class_name=str(p.get("class_name", "")),
                index=int(p.get("index", 0)),
                timeout_sec=float(p.get("timeout_sec", 5.0)),
                use_invoke=bool(p.get("use_invoke", False)),
                button=str(p.get("button", "left")),
                clicks=int(p.get("clicks", 1)),
                input_engine=ctx._input_engine,
            )

        if t == "uia_set_text":
            wt = str(p.get("window_title", "")) or getattr(ctx, "_last_window_title", "")
            if wt:
                ctx._last_window_title = wt
            final_text = _coerce_input_text(raw_params.get("text"), p.get("text", ""), log_fn, step.id, step.name)
            return ctx.uia.set_text(
                text=final_text,
                window_title=wt,
                process_name=str(p.get("process_name", "")),
                control_name=str(p.get("control_name", "")),
                automation_id=str(p.get("automation_id", "")),
                control_type=str(p.get("control_type", "")),
                class_name=str(p.get("class_name", "")),
                index=int(p.get("index", 0)),
                timeout_sec=float(p.get("timeout_sec", 5.0)),
                method=str(p.get("method", "auto")),
                clear_before=bool(p.get("clear_before", True)),
                press_enter=bool(p.get("press_enter", False)),
                input_engine=ctx._input_engine,
            )

        if t == "uia_get_text":
            wt = str(p.get("window_title", "")) or getattr(ctx, "_last_window_title", "")
            if wt:
                ctx._last_window_title = wt
            val = ""
            try:
                val = ctx.uia.get_text(
                    window_title=wt,
                    process_name=str(p.get("process_name", "")),
                    control_name=str(p.get("control_name", "")),
                    automation_id=str(p.get("automation_id", "")),
                    control_type=str(p.get("control_type", "")),
                    index=int(p.get("index", 0)),
                    timeout_sec=float(p.get("timeout_sec", 4.0)),
                )
            except (StopRequestedError, TakeoverRecordError):
                raise
            except Exception:
                if p.get("fallback_region"):
                    log_fn("UIA 未直接命中控件，已自动降级为原位置区域 OCR 提取", "warn", step.id, step.name)
                    val = ctx.vision.read_text(region=p["fallback_region"], clean_mode="raw")
                else:
                    raise
            if p.get("clean_mode"):
                val = clean_extracted_text(str(val), str(p["clean_mode"]))
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = val
            if p.get("copy_to_clipboard") and val:
                set_clipboard_text(str(val))
            return val

        # ---- 4. Vision & OCR ----
        if t == "image_click":
            res = ctx.vision.click_image(
                template=str(p.get("template", "")),
                timeout_sec=float(p.get("timeout_sec", 8.0)),
                confidence=float(p.get("confidence", 0.82)),
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
                grayscale=bool(p.get("grayscale", False)),
                multi_scale=bool(p.get("multi_scale", False)),
                offset_x=int(p.get("offset_x", 0)),
                offset_y=int(p.get("offset_y", 0)),
                button=str(p.get("button", "left")),
                clicks=int(p.get("clicks", 1)),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = res
            return res

        if t == "image_wait":
            res = ctx.vision.wait_image(
                template=str(p.get("template", "")),
                timeout_sec=float(p.get("timeout_sec", 10.0)),
                confidence=float(p.get("confidence", 0.82)),
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
                state=str(p.get("state", "appear")),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = res or {"found": False}
            if res is None and p.get("fail_on_timeout", True):
                raise TimeoutError(f"等待图像 {p.get('template')} 超时")
            return res

        if t == "ocr_click":
            res = ctx.vision.click_text(
                query=str(p.get("query", "")),
                timeout_sec=float(p.get("timeout_sec", 8.0)),
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
                exact=bool(p.get("exact", False)),
                use_regex=bool(p.get("use_regex", False)),
                index=int(p.get("index", 0)),
                offset_x=int(p.get("offset_x", 0)),
                offset_y=int(p.get("offset_y", 0)),
                button=str(p.get("button", "left")),
                clicks=int(p.get("clicks", 1)),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = res
            return res

        if t == "ocr_read":
            txt = ctx.vision.read_text(
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
                clean_mode=str(p.get("clean_mode", "trim")),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = txt
            if p.get("copy_to_clipboard") and txt:
                set_clipboard_text(txt)
            return txt

        if t == "screenshot":
            cap = capture_to_file(
                filename=p.get("filename") or None,
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = cap["path"]
            return cap

        # ---- 5. Web Automation ----
        if t in ("web_goto", "web_click", "web_input", "web_select", "web_scroll", "web_eval_js", "http_request") or (
            t == "web_switch_tab" and p.get("new_url")
        ):
            self._reserve_web_action(ctx, settings)

        if t == "web_connect":
            res = ctx.web.connect(
                window_state=p.get("window_state", "keep"),
                mode=str(p.get("mode", settings.browser_mode)),
                cdp_url=str(p.get("cdp_url", settings.cdp_url)),
                channel=str(p.get("channel", settings.browser_channel)),
                headless=bool(p.get("headless", settings.headless)),
                profile_name=str(p.get("profile_name", "default")),
                human_level=str(p.get("human_level") or settings.human_level),
                stealth_level=str(p.get("stealth_level") or settings.stealth_level),
            )
            log_fn(
                f"浏览器已连接（{res.get('mode')}）：拟人感 {res.get('human_level')}，反检测 {res.get('stealth_level')}",
                "info",
                step.id,
                step.name,
            )
            for warn in res.get("warnings") or []:
                log_fn(f"⚠ {warn}", "warn", step.id, step.name)
            return res

        if t == "web_goto":
            return ctx.web.goto(
                window_state=p.get("window_state", "keep"),
                url=str(p.get("url", "")),
                wait_until=str(p.get("wait_until", "domcontentloaded")),
                timeout_ms=int(p.get("timeout_ms", 30000)),
            )

        if t == "web_click":
            card = ctx.current_card if p.get("within_current_card") else None
            raw_cands = p.get("selector_candidates") or p.get("selectorCandidates") or []
            candidates = [str(c) for c in raw_cands] if isinstance(raw_cands, list) else []
            res = ctx.web.click(
                selector=str(p.get("selector", "")),
                button=str(p.get("button", "left")),
                clicks=_safe_int(p.get("clicks"), 1),
                force=bool(p.get("force", False)),
                timeout_ms=_safe_int(p.get("timeout_ms"), 10000),
                parent_selector=str(card.get("selector", "")) if card else "",
                parent_index=card.get("index") if card else None,
                selector_candidates=candidates,
                parent_uid=str(card.get("uid", "")) if card else "",
            )
            method = str((res or {}).get("click_method", "click"))
            if method == "force":
                log_fn(
                    f"⚠ 目标被遮挡或不可直接点击，已降级为强制坐标点击：{p.get('selector', '')}",
                    "warn",
                    step.id,
                    step.name,
                )
            elif method == "dispatch":
                log_fn(
                    f"⚠ 目标被浮层遮挡，已改用 DOM 事件派发（该事件的 isTrusted=false，站点理论上可识别）：{p.get('selector', '')}",
                    "warn",
                    step.id,
                    step.name,
                )
            elif method == "human":
                ptr = (res or {}).get("pointer") or {}
                log_fn(
                    f"拟人点击完成（落点 {ptr.get('x')}, {ptr.get('y')}）",
                    "info",
                    step.id,
                    step.name,
                )
            used = str((res or {}).get("selector_used") or "")
            if used and used != str(p.get("selector", "")):
                log_fn(f"主选择器未命中，已自愈为候选选择器：{used}", "info", step.id, step.name)
            if (res or {}).get("healed"):
                log_fn("目标疑似被遮挡，已通过滚动/悬停自动解除遮挡后点击", "info", step.id, step.name)
            if (res or {}).get("opened_new_tab"):
                log_fn("点击后已自动切换到新打开的标签页", "info", step.id, step.name)
            return res

        if t == "web_input":
            final_text = _coerce_input_text(raw_params.get("text"), p.get("text", ""), log_fn, step.id, step.name)
            card = ctx.current_card if p.get("within_current_card") else None
            raw_cands = p.get("selector_candidates") or p.get("selectorCandidates") or []
            candidates = [str(c) for c in raw_cands] if isinstance(raw_cands, list) else []
            res = ctx.web.input_text(
                selector=str(p.get("selector", "")),
                text=final_text,
                input_mode=str(p.get("input_mode", "fill")),
                clear_before=bool(p.get("clear_before", True)),
                press_enter=bool(p.get("press_enter", False)),
                delay_ms=_safe_int(p.get("delay_ms"), 35),
                timeout_ms=_safe_int(p.get("timeout_ms"), 10000),
                parent_selector=str(card.get("selector", "")) if card else "",
                parent_index=card.get("index") if card else None,
                selector_candidates=candidates,
                parent_uid=str(card.get("uid", "")) if card else "",
            )
            want = str(p.get("input_mode", "fill"))
            got = str((res or {}).get("input_mode") or want)
            if got != want:
                label = "真实逐字键入" if got == "type" else got
                log_fn(
                    f"严格反检测模式：为避免 fill/粘贴的无按键序列特征，已改为{label}",
                    "info",
                    step.id,
                    step.name,
                )
            return res

        if t == "web_wait":
            return ctx.web.wait_for(
                selector=str(p.get("selector", "")),
                state=str(p.get("state", "visible")),
                timeout_ms=int(p.get("timeout_ms", 15000)),
            )

        if t == "web_extract":
            card = ctx.current_card if p.get("within_current_card") else None
            val = ctx.web.extract(
                selector=str(p.get("selector", "")),
                extract_type=str(p.get("extract_type", "inner_text")),
                attr_name=str(p.get("attr_name", "")),
                timeout_ms=int(p.get("timeout_ms", 10000)),
                parent_selector=str(card.get("selector", "")) if card else "",
                parent_index=card.get("index") if card else None,
                parent_uid=str(card.get("uid", "")) if card else "",
            )
            if isinstance(val, str):
                val = clean_extracted_text(val, str(p.get("clean_mode", "trim")))
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = val
            if p.get("copy_to_clipboard") and val is not None:
                set_clipboard_text(val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))
            return val

        if t == "web_select":
            return ctx.web.select_option(
                selector=str(p.get("selector", "")),
                value=str(p.get("value", "")),
                label=str(p.get("label", "")),
            )

        if t == "web_eval_js":
            val = ctx.web.eval_js(str(p.get("script", "")))
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = val
            return val

        if t == "web_switch_tab":
            idx = int(p["index"]) if p.get("index") not in (None, "") else None
            return ctx.web.switch_tab(
                match=str(p.get("match", "")),
                index=idx,
                new_url=str(p.get("new_url", "")),
            )

        if t == "web_scroll":
            ctx.web.scroll(delta_y=int(p.get("delta_y", 500)), selector=str(p.get("selector", "")))
            return True

        # ---- 6. Human Approval & Consumable Data Pools ----
        if t == "human_approval":
            from app.core.runner import runner as _runner

            apr_type = str(p.get("approval_type", "text_input"))
            allow_takeover = apr_type == "remote_takeover" or p.get("allow_takeover", True) is not False
            default_capture = "full_screen" if apr_type == "remote_takeover" else "full_screen"
            capture_mode = str(p.get("capture_mode") or default_capture)

            if handle:
                handle.paused_reason = "approval"
                handle.step_states[step.id] = {"status": "waiting_approval"}
                handle.refresh_hud(detail=str(p.get("title") or step.name))
            log_fn(
                f"📱 已发送{'远程接管屏幕' if apr_type == 'remote_takeover' else '审批/人工协助'}请求至手机端「{p.get('title', step.name)}」，挂起等待处理...",
                "warn",
                step.id,
                step.name,
            )

            opts = p.get("options") or []
            if isinstance(opts, str):
                opts = [o.strip() for o in opts.split(",") if o.strip()]

            def _bind_takeover(rec: dict[str, Any]) -> None:
                if handle and allow_takeover:
                    handle.approval_takeover = {
                        "id": rec["id"],
                        "title": rec.get("title", ""),
                        "prompt": rec.get("prompt", ""),
                        "approval_type": apr_type,
                    }
                    handle.refresh_hud(detail=f"等待手机处理 · {rec.get('title') or step.name}")

            try:
                apr_res = approval_manager.request_approval(
                    run_id=ctx.run_id,
                    workflow_id=workflow_id,
                    workflow_name=handle.workflow_name if handle else "",
                    title=str(p.get("title") or step.name),
                    prompt=str(p.get("prompt", "")),
                    approval_type=apr_type,
                    options=opts,
                    capture_mode=capture_mode,
                    window_title=str(p.get("window_title", "")),
                    region=p.get("region"),
                    web_selector=str(p.get("web_selector", "")),
                    web_session=ctx.web,
                    step_id=step.id,
                    step_name=step.name,
                    timeout_sec=int(p.get("timeout_sec", 300)),
                    notify_webhook=str(p.get("notify_webhook", "")),
                    stop_checker=handle.check_stop if handle else None,
                    on_created=_bind_takeover,
                    takeover_active=(lambda: _runner.is_remote_connected_for(ctx.run_id)) if handle else None,
                )
            finally:
                if handle:
                    handle.approval_takeover = None
                    _runner.disconnect_remote_for(ctx.run_id)
                    if handle.human_guard:
                        handle.human_guard.arm_grace(0.75)
                    handle.paused_reason = ""
                    handle.refresh_hud()

            save_var = str(p.get("save_to") or "captcha_code")
            ctx.vars[save_var] = apr_res.get("text", "")
            ctx.vars[f"{save_var}_approved"] = bool(apr_res.get("approved", False))
            if apr_res.get("point"):
                ctx.vars[f"{save_var}_point"] = apr_res["point"]
            if apr_res.get("extra_vars"):
                ctx.vars.update(apr_res["extra_vars"])

            if not apr_res.get("approved", True):
                on_reject = str(p.get("on_reject", "fail"))
                if on_reject == "skip_remaining":
                    raise SkipRemainingError(f"审批「{p.get('title')}」被拒绝，结束流程")
                elif on_reject == "fail":
                    raise RuntimeError(f"审批「{p.get('title')}」被人工拒绝")
                return apr_res

            # Optional convenience: auto-click returned point (supports BOTH web viewport click-captchas & desktop pixels!)
            if p.get("auto_click_point") and apr_res.get("point"):
                pt = apr_res["point"]
                if pt.get("is_web_viewport"):
                    ctx.web._ensure_page().mouse.click(int(pt["x"]), int(pt["y"]))
                else:
                    ctx._input_engine.click(int(pt["x"]), int(pt["y"]))
                log_fn(f"已自动点击手机端标定的坐标 ({pt['x']}, {pt['y']})", "success", step.id, step.name)

            # Optional convenience: auto-fill returned text into web selector or exact target desktop input box!
            if p.get("auto_input_selector") and apr_res.get("text"):
                ctx.web.input_text(str(p["auto_input_selector"]), str(apr_res["text"]), input_mode="fill", clear_before=bool(p.get("clear_before", True)), press_enter=bool(p.get("press_enter", False)))
            elif p.get("auto_type_desktop") and apr_res.get("text"):
                tx = int(p["target_x"]) if p.get("target_x") not in (None, "") else None
                ty = int(p["target_y"]) if p.get("target_y") not in (None, "") else None
                ctx._input_engine.smart_input(
                    str(apr_res["text"]),
                    mode="auto",
                    click_x=tx,
                    click_y=ty,
                    clear_before=bool(p.get("clear_before", False)),
                    press_enter=bool(p.get("press_enter", False)),
                )

            log_fn(f"✅ 收到客户端回传：{save_var} = {apr_res.get('text') or apr_res.get('point') or '已批准'}", "success", step.id, step.name)
            return apr_res

        if t == "pool_pop":
            pool_name = str(p.get("pool_name", "")).strip()
            view_id = str(p.get("view_id", "")).strip()
            row_id = str(p.get("row_id", "") or "").strip()
            item = ctx.pool.read_item(pool_name, fresh=p.get("fresh") is True, view_id=view_id, row_id=row_id)
            save_var = str(p.get("save_to") or "pool_item")
            if item is None:
                ctx.vars[save_var] = None
                ctx.vars[f"{save_var}_id"] = ""
                ctx.vars[f"{save_var}_empty"] = True
                on_empty = str(p.get("on_empty", "skip_remaining"))
                if on_empty == "skip_remaining":
                    raise SkipRemainingError(f"数据池「{pool_name}」已全部消费完毕")
                elif on_empty == "fail":
                    raise RuntimeError(f"数据池「{pool_name}」为空，无法获取下一条配置")
                return {"empty": True, "pool": pool_name}
            val = _maybe_parse_json_container(item["value"])
            ctx.vars[save_var] = val
            ctx.vars[f"{save_var}_id"] = item["id"]
            ctx.vars[f"{save_var}_empty"] = False
            ctx.vars[f"{save_var}_remaining"] = item["remaining"]
            if item.get("reused"):
                log_fn(f"复用数据池「{pool_name}」本轮数据", "info", step.id, step.name)
                return item
            log_fn(f"📦 从数据池「{pool_name}」取出条目 (剩余 {item['remaining']} 条): {str(item['raw_text'])[:60]}", "info", step.id, step.name)
            return item

        if t == "pool_push":
            pool_name = str(p.get("pool_name", "")).strip()
            cells = p.get("cells")
            if isinstance(cells, dict) and len(cells) > 0:
                created = db.create_pool_row(pool_name, cells)
                save_var = str(p.get("save_to") or "").strip()
                if save_var:
                    ctx.vars[save_var] = db._wrap_runtime_value(created.get("pool_id") or pool_name, created["id"], created["value"])
                    ctx.vars[f"{save_var}_id"] = created["id"]
                log_fn(f"➕ 已新增一行到「{pool_name}」(#{created['seq']})", "info", step.id, step.name)
                return {"added": 1, "pool": pool_name, "row_id": created["id"]}
            val = p.get("value", "")
            if isinstance(val, str):
                try:
                    val = json.loads(val)
                except Exception:
                    pass
            res = db.push_pool_items(pool_name, val if isinstance(val, list) else [val])
            save_var = str(p.get("save_to") or "").strip()
            if save_var and res.get("item_ids"):
                ctx.vars[f"{save_var}_id"] = res["item_ids"][0]
            return {"added": res["added"], "pool": pool_name}

        if t == "pool_update":
            pool_name = str(p.get("pool_name", "")).strip()
            row_id = str(p.get("row_id", "") or "").strip()
            if not row_id:
                row_id = ctx.pool.current_row_id(pool_name)
            if not row_id:
                raise ValueError(f"无法确定要更新的数据行（请指定行 ID 或将步骤放在数据表循环内部）")
            cells = p.get("cells")
            if isinstance(cells, str):
                try:
                    cells = json.loads(cells)
                except Exception:
                    cells = None
            status_val = str(p.get("status") or "").strip() or None
            err_val = p.get("last_error")
            updated = db.patch_pool_row(
                pool_name,
                row_id,
                cells=cells if isinstance(cells, dict) else None,
                status=status_val,
                last_error=str(err_val) if err_val is not None else None,
            )
            if not updated:
                raise RuntimeError(f"未找到目标记录行: {row_id}")
            log_fn(f"📝 已更新数据表「{pool_name}」第 #{updated['seq']} 行", "info", step.id, step.name)
            return {"updated": True, "pool": pool_name, "row_id": row_id}

        if t == "pool_find":
            pool_name = str(p.get("pool_name", "")).strip()
            field_key = str(p.get("field_key", "")).strip()
            op = str(p.get("op", "eq") or "eq")
            target_val = p.get("value", "")
            status_filter = str(p.get("status", "") or "").strip()
            save_var = str(p.get("save_to") or "found_row").strip() or "found_row"
            matches = db.find_pool_rows(
                pool_name,
                field_ident=field_key,
                op=op,
                value=target_val,
                status=status_filter,
                limit=1,
            )
            if matches:
                hit = matches[0]
                ctx.vars[save_var] = hit.get("runtime_value", hit.get("value"))
                ctx.vars[f"{save_var}_id"] = hit["id"]
                ctx.vars[f"{save_var}_found"] = True
                log_fn(f"🔍 在「{pool_name}」命中记录 #{hit['seq']}", "info", step.id, step.name)
                return {"found": True, "row_id": hit["id"], "pool": pool_name}
            if p.get("create_if_missing"):
                default_cells = p.get("default_cells")
                if not isinstance(default_cells, dict):
                    default_cells = {}
                if field_key and field_key not in default_cells:
                    default_cells = {field_key: target_val, **default_cells}
                created = db.create_pool_row(pool_name, default_cells)
                ctx.vars[save_var] = db._wrap_runtime_value(pool_name, created["id"], created["value"])
                ctx.vars[f"{save_var}_id"] = created["id"]
                ctx.vars[f"{save_var}_found"] = False
                log_fn(f"🔍 未命中，已在「{pool_name}」自动新建记录 #{created['seq']}", "info", step.id, step.name)
                return {"found": False, "created": True, "row_id": created["id"], "pool": pool_name}
            ctx.vars[save_var] = None
            ctx.vars[f"{save_var}_id"] = ""
            ctx.vars[f"{save_var}_found"] = False
            if p.get("on_missing") == "fail":
                raise RuntimeError(f"数据表「{pool_name}」中未找到 {field_key} {op} {target_val!r} 的记录")
            return {"found": False, "pool": pool_name}

        # ---- 7. Control Flow & Data ----
        if t in ("random_choice", "step_group"):
            children = step.children
            result = {}
            if t == "random_choice":
                selected = ctx.choose_entry(
                    [s.name if s.enabled else None for s in children], step.id,
                    avoid_repeat=bool(p.get("avoid_repeat", True)), save_to=str(p.get("save_to", "entry")).strip(),
                )
                child = children[selected - 1]
                children = [child]
                result = {"index": selected, "name": child.name}
                log_fn(f"随机选中第 {selected} 个入口「{child.name}」", "info", step.id, step.name)
            if handle and t == "random_choice":
                handle.entry_path.append(f"入口 {selected} · {display_text(child.name)}")
            try:
                self._run_steps_list(children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
            finally:
                if handle and t == "random_choice":
                    handle.entry_path.pop()
            return result

        if t == "wait":
            use_smart = bool(p.get("smart_wait", False))
            raw_ms = int(p.get("ms", 1000))
            min_ms = p.get("min_ms")
            max_ms = p.get("max_ms")
            # Auto-engage smart pacing for legacy waits without an explicit mode (>=1500ms) when smart_pacing is enabled & not an explicit random range
            if "smart_wait" not in p and getattr(settings, "smart_pacing", True) and raw_ms >= 1500 and min_ms in (None, "") and max_ms in (None, ""):
                use_smart = True

            if use_smart:
                return self._execute_smart_wait(p, raw_ms, next_step, ctx, log_fn, step)

            if min_ms not in (None, "") and max_ms not in (None, ""):
                ms = random.randint(int(min_ms), max(int(min_ms), int(max_ms)))
            else:
                ms = raw_ms
            ctx.sleep(ms / 1000.0)
            return {"slept_ms": ms}

        if t == "set_var":
            key = str(p.get("key", "var1"))
            if p.get("is_expression"):
                val = self._eval_expr(str(raw_params.get("value", "")), ctx)
            else:
                val = p.get("value", "")
            ctx.vars[key] = val
            return {key: val}

        if t == "loop_control":
            act = str(p.get("action") or "continue").strip().lower()
            if act == "break":
                log_fn("⏹ 触发跳出当前循环 (break)", "info", step.id, step.name)
                if handle:
                    handle.step_states[step.id] = {"status": "ok", "duration_ms": 0}
                raise _LoopBreakSignal()
            log_fn("⏭ 跳过本轮剩余步骤，继续下一项 (continue)", "info", step.id, step.name)
            if handle:
                handle.step_states[step.id] = {"status": "ok", "duration_ms": 0}
            raise _LoopContinueSignal()

        if t == "condition_if":
            cond, desc = self._eval_structured_condition(p, ctx)
            log_fn(f"条件 [{desc}] → {'成立 (走满足分支)' if cond else '不成立 (走否则分支)'}", "info", step.id, step.name)
            branch = step.children if cond else step.else_children
            if branch:
                self._run_steps_list(branch, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
            return {"condition": cond, "desc": desc}

        if t == "loop_list":
            return self._execute_loop_list(step, p, ctx, settings, handle, depth, log_fn, workflow_id=workflow_id)

        if t == "loop":
            return self._execute_generic_loop(step, p, raw_params, ctx, settings, handle, depth, log_fn, workflow_id=workflow_id)

        if t == "http_request":
            headers = p.get("headers") or {}
            if isinstance(headers, str):
                headers = json.loads(headers) if headers.strip() else {}
            body = p.get("body")
            if isinstance(body, str) and body.strip():
                try:
                    body = json.loads(body)
                except Exception:
                    pass
            res = ctx.http.request(
                method=str(p.get("method", "GET")),
                url=str(p.get("url", "")),
                headers=headers,
                json_body=body if body else None,
            )
            if res["status"] in (403, 429):
                raise WebAccessRestricted(res["status"])
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = res["data"]
            return res

        if t == "call_workflow":
            sub_id = str(p.get("workflow_id", "")).strip()
            if not sub_id:
                raise ValueError("未指定要调用的子流程")
            raw_vars = raw_params.get("variables")
            # 整体引用一个变量（渲染后可能直接是 JSON 对象）时用渲染结果；
            # 否则解析原始 JSON 文本，避免值里的引号被模板渲染破坏 JSON 结构。
            if isinstance(raw_vars, str) and _TEMPLATE_RE.fullmatch(raw_vars.strip()):
                candidate = p.get("variables")
            else:
                candidate = raw_vars
            sub_vars, args_err = parse_args(candidate)
            if args_err:
                raise ValueError(args_err)
            save_to = str(p.get("save_to") or "").strip()
            return ctx.call_workflow(sub_id, sub_vars or {}, save_to=save_to)

        if t == "log_message":
            log_fn(str(p.get("message", "")), str(p.get("level", "info")), step.id, step.name)
            return True

        # ---- 8. Dynamic Python & AI ----
        if t == "python_script":
            self._exec_python_code(str(p.get("code", "")), ctx)
            return True

        if t == "ai_ask":
            reply = ctx.ai.ask(
                prompt=str(p.get("prompt", "")),
                system=str(p.get("system", "你是精准高效的自动化数字员工决策助手。")),
                model=str(p.get("model", "")),
                expect_json=bool(p.get("expect_json", False)),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = reply
            return reply

        if t == "ai_vision":
            res = ctx.ai.see(
                prompt=str(p.get("prompt", "")),
                region=p.get("region"),
                window_title=str(p.get("window_title", "")),
                model=str(p.get("model", "")),
            )
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = res
            if p.get("auto_click") and res.get("found"):
                ctx._input_engine.click(int(res["x"]), int(res["y"]))
                res["clicked"] = True
            return res

        if t == "ai_agent":
            from app.core.ai_agent import run_bounded_agent

            def _update_hud(text: str) -> None:
                if handle:
                    handle.hud_context = text
                    handle.refresh_hud(reason="running")

            res = run_bounded_agent(
                ctx,
                goal=str(p.get("goal", "")),
                success_criteria=str(p.get("success_criteria", "")),
                scope=str(p.get("scope", "auto") or "auto"),
                max_steps=int(p.get("max_steps", 12) or 12),
                stagnation_limit=int(p.get("stagnation_limit", 3) or 3),
                allow_human_fallback=bool(p.get("allow_human_fallback", True)),
                allow_pool_access=bool(p.get("allow_pool_access", True)),
                model=str(p.get("model", "")),
                window_title=str(p.get("window_title", "")),
                log_fn=lambda msg, lvl="info": log_fn(msg, lvl, step.id, step.name),
                hud_fn=_update_hud if handle else None,
                reserve_web_action=lambda: self._reserve_web_action(ctx, settings),
            )
            save_var = str(p.get("save_to") or "agent_result").strip() or "agent_result"
            ctx.vars[save_var] = res
            if p.get("fail_if_unsuccessful", True) and not res.get("success"):
                raise RuntimeError(f"AI 自主代理未达成目标：{res.get('summary') or '超出尝试限制'}")
            return res

        raise ValueError(f"不支持的步骤类型: {t}")

    def _eval_structured_condition(self, p: dict[str, Any], ctx: ExecutionContext) -> tuple[bool, str]:
        """
        Unified visual + expression condition evaluator for `condition_if` and `loop(while)`.
        Supports: `var_check`, `screen_text`, `screen_image`, `web_element`, and raw Python `expr`.
        """
        ctype = str(p.get("cond_type") or "expr").strip().lower()
        negate = bool(p.get("negate", False))

        if ctype == "var_check":
            vname = str(p.get("var_name") or "card_text").strip()
            op = str(p.get("op") or "contains").strip()
            tgt = render_template(p.get("target", ""), ctx.vars, ctx.secrets)
            ok = ctx.check_var(vname, op=op, target=tgt)
            op_lbl = {
                "contains": "包含", "not_contains": "不包含", "contains_any": "包含任一词",
                "not_contains_any": "均不包含", "equals": "等于", "not_equals": "不等于",
                "not_empty": "非空", "is_empty": "为空", "gt": ">", "gte": "≥",
                "lt": "<", "lte": "≤", "regex": "匹配正则",
            }.get(op, op)
            desc = f"变量 {vname} {op_lbl}" + (f" 「{str(tgt)[:24]}」" if op not in ("not_empty", "is_empty") else "")
        elif ctype == "screen_text":
            q = str(render_template(p.get("query", ""), ctx.vars, ctx.secrets))
            mm = str(p.get("match_mode") or "exists")
            cur_card = bool(p.get("use_current_card_region", False))
            reg = p.get("region") if isinstance(p.get("region"), dict) else None
            ok = ctx.check_screen_text(
                query=q,
                match_mode=mm,
                region=reg,
                current_card=cur_card,
                window_title=str(p.get("window_title") or ""),
                exact=bool(p.get("exact", False)),
            )
            scope_lbl = "当前卡片内" if cur_card else ("指定区域" if reg else "屏幕")
            desc = f"{scope_lbl}{'未出现' if mm == 'not_exists' else '出现'}文字「{q[:24]}」"
        elif ctype == "screen_image":
            tpl = str(p.get("template") or "")
            conf = float(p.get("confidence", 0.82) or 0.82)
            mm = str(p.get("match_mode") or "exists")
            cur_card = bool(p.get("use_current_card_region", False))
            reg = p.get("region") if isinstance(p.get("region"), dict) else None
            ok = ctx.check_image(
                template=tpl,
                confidence=conf,
                match_mode=mm,
                region=reg,
                current_card=cur_card,
                window_title=str(p.get("window_title") or ""),
            )
            desc = f"{'未出现' if mm == 'not_exists' else '出现'}图片「{tpl[:20]}」"
        elif ctype == "web_element":
            sel = str(render_template(p.get("selector", ""), ctx.vars, ctx.secrets))
            mm = str(p.get("match_mode") or "exists")
            tgt = str(render_template(p.get("target", ""), ctx.vars, ctx.secrets))
            wcard = bool(p.get("within_current_card", False))
            ok = ctx.check_web(selector=sel, match_mode=mm, target=tgt, within_current_card=wcard)
            desc = f"网页元素 {sel[:24]} ({mm})"
        else:
            expr = str(p.get("expression") or "True").strip() or "True"
            ok = bool(self._eval_expr(expr, ctx))
            desc = expr[:42]

        if negate:
            ok = not ok
            desc = f"非({desc})"
        return ok, desc

    def _execute_generic_loop(
        self,
        step: WorkflowStep,
        p: dict[str, Any],
        raw_params: dict[str, Any],
        ctx: ExecutionContext,
        settings: WorkflowSettings,
        handle: Optional[ActiveRunHandle],
        depth: int,
        log_fn: Callable[..., None],
        workflow_id: str = "",
    ) -> dict[str, Any]:
        """
        Universal Nestable Loop Engine (`loop`):
        Supports 5 modes:
          - `data_pool`: Iterate dynamic Data Pool rows into `{{item_var}}` (supports `{{row.field}}`!)
          - `text_lines`: Iterate inline multi-line keywords/values
          - `for_each`: Iterate list variable (or JSON/multi-line string variable)
          - `times`: Fixed N iterations
          - `while`: Repeat while visual/expression condition holds
        Preserves outer `loop_index` across arbitrary nesting depth & honors `continue`/`break` + `max_items`!
        """
        loop_mode = str(p.get("loop_mode") or "times").strip().lower()
        item_var = str(p.get("item_var") or ("row" if loop_mode == "data_pool" else "item")).strip() or "item"
        on_item_error = str(p.get("on_item_error") or "continue_item").strip()
        raw_max = p.get("max_items", p.get("max_iterations", 50))
        max_cap = 500 if int(raw_max or 0) <= 0 else max(1, min(500, int(raw_max)))

        frame = _LoopFrame(ctx, item_var)
        iterations = 0
        failed_items = 0

        def _run_one_iteration(idx_num: int, label_str: str, pool_row: Optional[dict] = None) -> str:
            """Returns 'ok' | 'continue' | 'break'."""
            nonlocal failed_items
            ctx.vars["loop_index"] = idx_num
            frame.sync()
            log_fn(f"▶ 循环第 {idx_num + 1} 轮{f'：{label_str}' if label_str else ''}", "info", step.id, step.name)
            try:
                if step.children:
                    with ctx.pool.iteration(str(p.get("pool_name") or ""), pool_row):
                        self._run_steps_list(step.children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
                return "ok"
            except _LoopContinueSignal:
                return "continue"
            except _LoopBreakSignal:
                return "break"
            except (StopRequestedError, SkipRemainingError, TakeoverRecordError, WebAccessRestricted, ValueError):
                # Never silently swallow configuration errors (ValueError) like missing selector/sub-workflow!
                raise
            except Exception as item_err:
                if on_item_error == "continue_item":
                    failed_items += 1
                    log_fn(f"⚠ 第 {idx_num + 1} 轮执行异常，已跳过继续下一轮：{item_err}", "warn", step.id, step.name)
                    return "continue"
                raise

        try:
            if loop_mode == "data_pool":
                pool_name = str(p.get("pool_name") or "").strip()
                view_id = str(p.get("view_id") or "").strip()
                if not pool_name:
                    raise ValueError("请在循环步骤中选择一个动态数据池")
                for idx in range(max_cap):
                    if handle:
                        handle.check_stop()
                    item = db.pop_pool_item(pool_name, run_id=ctx.run_id, view_id=view_id)
                    if item is None:
                        log_fn(f"📦 数据池「{pool_name}」已全部遍历完毕（共 {iterations} 条）", "info", step.id, step.name)
                        break
                    val = _maybe_parse_json_container(item["value"])
                    ctx.vars[item_var] = val
                    ctx.vars[f"{item_var}_id"] = item["id"]
                    ctx.vars[f"{item_var}_remaining"] = item["remaining"]
                    sig = _run_one_iteration(idx, f"「{pool_name}」(余{item['remaining']})", item)
                    iterations += 1
                    if sig == "break":
                        break
                log_fn(f"✓ 数据池循环完成：共执行 {iterations} 轮" + (f"（跳过异常 {failed_items} 轮）" if failed_items else ""), "success", step.id, step.name)
                return {"iterations": iterations, "failed_items": failed_items, "loop_mode": loop_mode}

            if loop_mode == "text_lines":
                raw_txt = str(p.get("items_text") or "")
                lines_list = [ln.strip() for ln in raw_txt.replace("\r\n", "\n").splitlines() if ln.strip()]
                for idx, val in enumerate(lines_list[:max_cap]):
                    if handle:
                        handle.check_stop()
                    ctx.vars[item_var] = val
                    sig = _run_one_iteration(idx, val[:32])
                    iterations += 1
                    if sig == "break":
                        break
                log_fn(f"✓ 清单循环完成：共执行 {iterations} 轮", "success", step.id, step.name)
                return {"iterations": iterations, "failed_items": failed_items, "loop_mode": loop_mode}

            if loop_mode == "for_each":
                items_raw = p.get("items")
                if isinstance(items_raw, str):
                    resolved = ctx.resolve_var_path(items_raw)
                    items_obj = resolved if resolved not in ("", None) else _maybe_parse_json_container(items_raw)
                else:
                    items_obj = items_raw
                if isinstance(items_obj, str):
                    items_list = [ln.strip() for ln in items_obj.replace("\r\n", "\n").splitlines() if ln.strip()]
                elif isinstance(items_obj, list):
                    items_list = items_obj
                elif isinstance(items_obj, dict):
                    items_list = list(items_obj.values())
                else:
                    items_list = list(items_obj) if items_obj else []
                for idx, item in enumerate(items_list[:max_cap]):
                    if handle:
                        handle.check_stop()
                    ctx.vars[item_var] = item
                    sig = _run_one_iteration(idx, str(item)[:32])
                    iterations += 1
                    if sig == "break":
                        break
                return {"iterations": iterations, "failed_items": failed_items, "loop_mode": loop_mode}

            if loop_mode == "while":
                cond_params = dict(raw_params)
                if not cond_params.get("cond_type"):
                    cond_params["cond_type"] = "expr"
                while iterations < max_cap:
                    if handle:
                        handle.check_stop()
                    ok, desc = self._eval_structured_condition(cond_params, ctx)
                    if not ok:
                        log_fn(f"While 条件 [{desc}] 不再成立，循环结束（共 {iterations} 轮）", "info", step.id, step.name)
                        break
                    sig = _run_one_iteration(iterations, desc[:28])
                    iterations += 1
                    if sig == "break":
                        break
                return {"iterations": iterations, "failed_items": failed_items, "loop_mode": loop_mode}

            # Default: `times`
            times = max(0, min(500, int(p.get("times", 3) or 0)))
            for idx in range(times):
                if handle:
                    handle.check_stop()
                sig = _run_one_iteration(idx, f"第 {idx + 1}/{times} 次")
                iterations += 1
                if sig == "break":
                    break
            return {"iterations": iterations, "failed_items": failed_items, "loop_mode": "times"}
        finally:
            frame.close()

    def _execute_loop_list(
        self,
        step: WorkflowStep,
        p: dict[str, Any],
        ctx: ExecutionContext,
        settings: WorkflowSettings,
        handle: Optional[ActiveRunHandle],
        depth: int,
        log_fn: Callable[..., None],
        workflow_id: str = "",
    ) -> dict[str, Any]:
        """遍历列表卡片（动态元素循环）—— 外层包装：为本层循环建立独立变量作用域。"""
        item_var = str(p.get("item_var") or "card_text").strip() or "card_text"
        frame = _LoopFrame(ctx, item_var)
        try:
            return execute_list_items(
                self, step, p, ctx, settings, handle, depth, log_fn, workflow_id,
                activate_window=activate_window, get_cursor_pos=get_cursor_pos,
            )
        finally:
            frame.close()

    @staticmethod
    def _click_position(p: dict[str, Any], ctx: ExecutionContext) -> tuple[int, int]:
        if p.get("relative_to_card") and ctx.current_card and ctx.current_card.get("x") is not None:
            x = int(ctx.current_card["x"]) + int(p.get("card_offset_x", 0) or 0)
            y = int(ctx.current_card["y"]) + int(p.get("card_offset_y", 0) or 0)
        else:
            relative = bool(p.get("relative_to_window"))
            x, y = resolve_coords(
                int(p.get("rel_x", p.get("x", 0))) if relative else int(p.get("x", 0)),
                int(p.get("rel_y", p.get("y", 0))) if relative else int(p.get("y", 0)),
                window_title=str(p.get("window_title", "")), relative_to_window=relative,
            )
        return x + int(p.get("offset_x", 0)), y + int(p.get("offset_y", 0))

    def _execute_smart_wait(
        self,
        p: dict[str, Any],
        raw_ms: int,
        next_step: Optional[WorkflowStep],
        ctx: ExecutionContext,
        log_fn: Callable[..., None],
        step: WorkflowStep,
    ) -> dict[str, Any]:
        start = time.perf_counter()
        kind = next_step.type if next_step else ""
        target = render_template(next_step.params, ctx.vars, ctx.secrets) if next_step and kind in (
            "mouse_click", "window_activate", "window_wait"
        ) else {}
        proc = str(target.get("process_pattern") or "")
        title = str(target.get("title_pattern") or "")
        remote = is_remote_desktop_foreground() or any(rp in proc.lower() for rp in REMOTE_DESKTOP_PROCESSES)
        limit = _safe_int(p.get("max_wait_ms"), 10000)
        floor = max(0, _safe_int(p.get("min_ms"), 360 if remote else 240))
        idle = max(0, _safe_int(p.get("idle_cap_ms"), 3200 if remote else 1400))
        deadline = start + limit / 1000
        if floor >= limit:
            raise ValueError("智能等待的最短缓冲必须小于超时时间")
        marker = str(p["ready_text"] if p.get("ready_text") is not None else "").strip().casefold()
        if not marker and str(step.params.get("ready_text") or "").strip():
            raise ValueError("就绪文字为空，请检查引用的变量")
        window_target = kind in ("window_activate", "window_wait") and (title or proc)
        patch_target = kind == "mouse_click" and target.get("ready_patch") and target.get("check_ready", True) and not (
            target.get("tab_name") or target.get("activate_window")
        )
        self_waiting = kind in ("image_click", "image_wait", "ocr_click", "uia_click", "uia_set_text",
                                "uia_get_text", "web_wait", "web_click", "web_input", "web_select", "web_extract")
        if floor and (marker or window_target or patch_target or self_waiting):
            ctx.sleep(min(floor / 1000, max(0, deadline - time.perf_counter())))

        if marker:
            exact = bool(p.get("ready_exact"))
            ready_window = str(p.get("ready_window_title") or "").strip()
            if not ready_window and str(step.params.get("ready_window_title") or "").strip():
                raise ValueError("就绪窗口标题为空，请检查引用的变量")
            window_visible = False

            def text_visible() -> bool:
                nonlocal window_visible
                region = p.get("ready_region")
                if ready_window:
                    win = find_window(title_pattern=ready_window)
                    window_visible = bool(win and win.get("foreground") and not win.get("minimized"))
                    if not window_visible:
                        return False
                    bounds = win["rect"]
                    if region:
                        # The crop is in absolute desktop coordinates. Never scan outside the target.
                        left, top = max(region["left"], bounds["left"]), max(region["top"], bounds["top"])
                        right = min(r["left"] + r["width"] for r in (region, bounds))
                        bottom = min(r["top"] + r["height"] for r in (region, bounds))
                        if right <= left or bottom <= top:
                            return False
                        region = dict(left=left, top=top, width=right-left, height=bottom-top)
                    else:
                        region = bounds
                items = ctx.vision.scan_ocr(region=region)
                texts = (item["text"].strip().casefold() for item in items)
                return any(text == marker if exact else marker in text for text in texts)

            if not poll_until(ctx, deadline, text_visible, interval=0.2, max_interval=0.5):
                if ready_window and not window_visible:
                    raise TimeoutError(f"等待就绪窗口出现在前台超时（{limit}ms），请检查窗口标题和遮挡")
                raise TimeoutError(f"等待指定文字出现超时（{limit}ms）")
            reason = "text_visible"
        elif window_target:
            closing = kind == "window_wait" and target.get("state") == "close"

            def window_ready() -> bool:
                found = find_window(title_pattern=title, process_pattern=proc,
                                    allow_studio_host=bool(target.get("allow_studio_host")))
                return bool(found) != closing

            if not poll_until(ctx, deadline, window_ready):
                raise TimeoutError(f"等待目标窗口{'关闭' if closing else '出现'}超时（{limit}ms）")
            reason = "window_closed" if closing else "window_ready"
        elif patch_target:
            wait_for_patch(ctx, THUMBNAILS_DIR / str(target["ready_patch"]),
                           lambda: self._click_position(target, ctx), deadline)
            reason = "visual_anchor_ready"
        elif self_waiting:
            # The action has its own lookup and timeout. Avoid a second OCR/UIA scan
            # and don't wait for unrelated animations before an explicit target check.
            reason = "next_step_wait"
        else:
            guard = min(raw_ms, max(idle, 2400) if remote else idle)
            wait_for_screen(ctx, deadline, start + guard / 1000, remote, not_before=start + floor / 1000)
            reason = "screen_tiles_stable"

        elapsed = int((time.perf_counter() - start) * 1000)
        saved = max(0, raw_ms - elapsed)
        if saved > 300:
            detail = "下一步自行等待目标" if reason == "next_step_wait" else "满足等待条件"
            log_fn(f"智能等待 {elapsed}ms，{detail}，原停顿 {raw_ms}ms", "info", step.id, step.name)
        return {"slept_ms": elapsed, "smart": True, "reason": reason, "saved_ms": saved}
