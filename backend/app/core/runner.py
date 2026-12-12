from __future__ import annotations
import asyncio
import json
import os
import random
import re
import threading
import time
import traceback
from typing import Any, Callable, Optional

from app.config import SERVER_PORT, THUMBNAILS_DIR
from app.core.ai_bridge import AIBridge
from app.core.approval_engine import approval_manager
from app.core.list_filter import describe_filter, eval_filter, normalize_filter, split_items
from app.core.input_engine import (
    HumanInterventionGuard,
    InputEngine,
    REMOTE_DESKTOP_PROCESSES,
    get_clipboard_text,
    get_cursor_pos,
    is_remote_desktop_foreground,
    is_running_as_admin,
    set_clipboard_text,
)
from app.core.overlay_tools import RuntimeHUDProcess
from app.core.recorder import recorder
from app.core.code_sync import python_to_steps
from app.core.script_sdk import ExecutionContext
from app.core.vision_engine import VisionEngine, capture_to_file
from app.core.web_engine import WebSession
from app.core.workflow_contract import collect_outputs, parse_args, resolve_inputs
from app.core.window_engine import (
    UIAEngine,
    activate_window,
    find_window,
    minimize_studio_windows,
    resolve_coords,
    restore_studio_windows,
    wait_window,
)
from app.database import db, utc_now_iso
from app.models import Workflow, WorkflowSettings, WorkflowStep


class StopRequestedError(Exception):
    """Raised immediately when emergency stop (F12 / API / HUD) is triggered."""


class TakeoverRecordError(Exception):
    """Raised cleanly when user chooses mid-run/mid-debug Takeover & Continue Recording."""


class SkipRemainingError(Exception):
    """Raised cleanly when a step chooses skip_remaining (e.g., empty data pool or rejected approval)."""


class _LoopContinueSignal(Exception):
    """Internal control-flow signal: skip rest of current iteration in the innermost enclosing loop."""


class _LoopBreakSignal(Exception):
    """Internal control-flow signal: exit the innermost enclosing loop cleanly."""


class EventBroadcaster:
    """Thread-safe async WebSocket hub pushing real-time telemetry to connected Desktop, Mobile, and Cloud Relay clients."""

    def __init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._clients: set[Any] = set()
        self._hooks: list[Callable[[str, dict[str, Any]], None]] = []

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def add_hook(self, fn: Callable[[str, dict[str, Any]], None]) -> None:
        if fn not in self._hooks:
            self._hooks.append(fn)

    def add(self, ws: Any) -> None:
        self._clients.add(ws)

    def remove(self, ws: Any) -> None:
        self._clients.discard(ws)

    def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        for hook in list(self._hooks):
            try:
                hook(event_type, payload)
            except Exception:
                pass
        if not self._loop or not self._clients:
            return
        msg = json.dumps({"type": event_type, "data": payload}, ensure_ascii=False, default=str)

        async def _send_all():
            dead = []
            for ws in list(self._clients):
                try:
                    await ws.send_text(msg)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self._clients.discard(ws)

        try:
            asyncio.run_coroutine_threadsafe(_send_all(), self._loop)
        except Exception:
            pass


broadcaster = EventBroadcaster()
approval_manager.set_broadcaster(broadcaster)

# Matches {{var}}, {{pool_item.连接地址}}, {{secret.密码}}, {{items.0.name}} — full Unicode/Chinese key support!
_TEMPLATE_RE = re.compile(r"\{\{\s*([^\{\}]+?)\s*\}\}")


def render_template(value: Any, variables: dict[str, Any], secrets_map: dict[str, str]) -> Any:
    if isinstance(value, str):
        if "{{" not in value:
            return value
        m_full = _TEMPLATE_RE.fullmatch(value.strip())
        if m_full:
            resolved = _lookup_path(m_full.group(1), variables, secrets_map)
            if resolved is not None:
                return resolved

        def _repl(m: re.Match) -> str:
            res = _lookup_path(m.group(1), variables, secrets_map)
            return "" if res is None else str(res)

        return _TEMPLATE_RE.sub(_repl, value)
    if isinstance(value, dict):
        return {k: render_template(v, variables, secrets_map) for k, v in value.items()}
    if isinstance(value, list):
        return [render_template(v, variables, secrets_map) for v in value]
    return value


_MISSING = object()

# 一层循环会写入 ctx.vars 的"循环作用域"变量（嵌套时必须逐层隔离，否则内层会污染外层）
_LOOP_PUBLISHED_FIXED_KEYS = (
    "loop_index",
    "card_index",
    "item_index",
    "item_href",
    "item_id",
    "item_attrs",
    "item_name",
    "item_automation_id",
    "item_control_type",
    "item_class_name",
    "item_text",
    "card_x",
    "card_y",
    "card_left",
    "card_top",
    "card_width",
    "card_height",
)


class _LoopFrame:
    """一层循环的变量作用域。

    - 进入时快照本层会发布的变量，退出（含异常）时原样还原 → 任意层嵌套互不污染
    - 每一层把自己的当前项同步到帧，发布 `{{loops.N.变量}}`（0=最外层）与 `{{outer.变量}}`（上一层），
      内层循环因此可以安全读取外层当前项
    """

    def __init__(self, ctx: ExecutionContext, item_var: str) -> None:
        self.ctx = ctx
        self.keys = tuple(_LOOP_PUBLISHED_FIXED_KEYS) + (item_var, f"{item_var}_remaining")
        self.values: dict[str, Any] = {}
        self.snapshot = {k: ctx.vars.get(k, _MISSING) for k in self.keys}
        self.prev_loops = ctx.vars.get("loops", _MISSING)
        self.prev_outer = ctx.vars.get("outer", _MISSING)
        frames = getattr(ctx, "_loop_frames", None)
        if frames is None:
            frames = []
            ctx._loop_frames = frames
        self.frames = frames
        frames.append(self)
        self._publish_stack()

    def _publish_stack(self) -> None:
        self.ctx.vars["loops"] = [f.values for f in self.frames]
        self.ctx.vars["outer"] = self.frames[-2].values if len(self.frames) >= 2 else {}

    def sync(self) -> None:
        """把本层当前已发布的变量同步进帧（供 {{loops.N.x}} / {{outer.x}} 读取）。"""
        for k in self.keys:
            if k in self.ctx.vars:
                self.values[k] = self.ctx.vars[k]
            else:
                self.values.pop(k, None)

    def close(self) -> None:
        for k, v in self.snapshot.items():
            if v is _MISSING:
                self.ctx.vars.pop(k, None)
            else:
                self.ctx.vars[k] = v
        try:
            self.frames.remove(self)
        except ValueError:
            pass
        if self.prev_loops is _MISSING:
            self.ctx.vars.pop("loops", None)
        else:
            self.ctx.vars["loops"] = self.prev_loops
        if self.prev_outer is _MISSING:
            self.ctx.vars.pop("outer", None)
        else:
            self.ctx.vars["outer"] = self.prev_outer


def _sync_loop_frame(ctx: ExecutionContext) -> None:
    frames = getattr(ctx, "_loop_frames", None)
    if frames:
        frames[-1].sync()


def _restore_loop_scope_after_children(ctx: ExecutionContext, pre_page: Any, pre_win: str) -> None:
    """子步骤（尤其内层循环）可能切走浏览器标签页或目标窗口，跑完后把作用域交还给本层循环。"""
    try:
        if pre_page is not None and not pre_page.is_closed():
            ctx.web._page = pre_page
    except Exception:
        pass
    if pre_win:
        ctx._last_window_title = pre_win


def _maybe_parse_json_container(obj: Any) -> Any:
    if isinstance(obj, str):
        s = obj.strip()
        if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")):
            try:
                return json.loads(s)
            except Exception:
                pass
    return obj


def _lookup_path(path: str, variables: dict[str, Any], secrets_map: dict[str, str]) -> Any:
    clean = path.strip()
    if clean.startswith("secret."):
        return secrets_map.get(clean[7:].strip(), "")
    if clean.startswith("env."):
        return os.environ.get(clean[4:].strip(), "")
    parts = [pt.strip() for pt in clean.split(".") if pt.strip()]
    cur: Any = variables
    for part in parts:
        cur = _maybe_parse_json_container(cur)
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _safe_int(val: Any, default: int) -> int:
    """步骤参数可能被清空或写成字符串，安全转 int，非法值回退默认值。"""
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _coerce_input_text(raw_template: Any, rendered_val: Any, log_fn: Callable[..., None], step_id: str, step_name: str) -> str:
    """
    Safely convert rendered template value to plain text for input boxes:
    - Rejects accidental raw dict/JSON dumps (if 1-key dict, unwraps cleanly; if multi-key dict, raises actionable error!)
    - Rejects unresolved {{...}} placeholders so garbage templates never get typed into target apps!
    """
    if isinstance(rendered_val, dict):
        if len(rendered_val) == 1:
            only_k, only_v = next(iter(rendered_val.items()))
            log_fn(f"提示：变量为单字段对象，已自动提取字段「{only_k}」的值", "info", step_id, step_name)
            return "" if only_v is None else str(only_v)
        keys_preview = ", ".join(list(rendered_val.keys())[:5])
        raise ValueError(
            f"输入内容解析结果是 JSON 对象而非单值（包含字段：{keys_preview}），请指定具体字段如 {{{{pool_item.{next(iter(rendered_val.keys()))}}}}}"
        )
    if isinstance(rendered_val, list):
        return ", ".join(str(x) for x in rendered_val)
    text = "" if rendered_val is None else str(rendered_val)
    if isinstance(raw_template, str) and _TEMPLATE_RE.search(raw_template):
        if not text.strip():
            log_fn(
                f"⚠ 输入模板「{raw_template.strip()[:40]}」未解析出任何内容（变量未定义或变量名不匹配），本次将输入空文本",
                "warn",
                step_id,
                step_name,
            )
        elif _TEMPLATE_RE.search(text):
            raise ValueError(f"模板变量未解析成功：{text}（请检查前置数据池取值 pool_pop 或变量名拼写）")
    return text


def _find_step_by_id(steps: list[WorkflowStep], step_id: str) -> Optional[WorkflowStep]:
    for s in steps:
        if s.id == step_id:
            return s
        c1 = _find_step_by_id(s.children or [], step_id)
        if c1:
            return c1
        c2 = _find_step_by_id(s.else_children or [], step_id)
        if c2:
            return c2
    return None


class ActiveRunHandle:
    """Live runtime controller supporting Breakpoints, Step-Over, Pause-On-Error, and Live Retry."""

    def __init__(
        self,
        run_id: str,
        workflow_id: str,
        workflow_name: str,
        failsafe_corner: bool = False,
        debug_mode: bool = False,
        pause_on_error: bool = False,
    ) -> None:
        self.run_id = run_id
        self.workflow_id = workflow_id
        self.workflow_name = workflow_name
        self.failsafe_corner = failsafe_corner
        self.debug_mode = debug_mode
        self.pause_on_error = pause_on_error

        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()  # Set = running; Clear = paused

        # Live interactive debugger state
        self.step_over_once = False
        self.debug_action: str = "continue"  # continue | step_over | retry | skip
        self.paused_reason: str = ""  # "" | "manual" | "breakpoint" | "step_over" | "error" | "approval" | "human_intervention"
        self.current_step_id: str = ""
        self.current_step_name: str = ""
        self.step_index: int = 0
        self.step_total: int = 0
        self.last_error: str = ""
        self.step_states: dict[str, dict[str, Any]] = {}
        self.live_vars: dict[str, Any] = {}

        self.hud: Optional[RuntimeHUDProcess] = None
        self.human_guard: Optional[HumanInterventionGuard] = None
        self.minimized_studio_hwnds: list[int] = []
        self.takeover_record_requested: bool = False
        self.takeover_after_step_id: str = ""
        self.started_at = time.time()

    def _progress_str(self) -> str:
        return f"{self.step_index}/{self.step_total}" if self.step_total > 0 else ""

    def check_stop(self) -> None:
        if self.takeover_record_requested:
            raise TakeoverRecordError("已切换为接管续录模式")
        if self.stop_event.is_set():
            raise StopRequestedError("任务已被紧急停止")
        if self.failsafe_corner:
            x, y = get_cursor_pos()
            if x <= 2 and y <= 2:
                self.stop_event.set()
                raise StopRequestedError("触发左上角安全防线 (0,0)，任务紧急停止")
        while not self.pause_event.is_set():
            if self.takeover_record_requested:
                raise TakeoverRecordError("已切换为接管续录模式")
            if self.stop_event.is_set():
                raise StopRequestedError("任务在暂停期间被停止")
            time.sleep(0.06)

    def pause_and_wait_debug(self, reason: str, step_id: str, step_name: str, error_msg: str = "", vars_snapshot: Optional[dict[str, Any]] = None) -> str:
        """Suspend execution in-place while keeping live browser & variables intact until user Resume / Step / Retry / Skip / Takeover / Stop."""
        self.paused_reason = reason
        self.current_step_id = step_id
        self.current_step_name = step_name
        self.last_error = error_msg
        if vars_snapshot is not None:
            self.live_vars = dict(vars_snapshot)
        self.debug_action = "continue"
        self.pause_event.clear()

        self.step_states[step_id] = {
            "status": "error_paused" if reason == "error" else "paused",
            "reason": reason,
            "error": error_msg,
        }
        if self.hud:
            lbl = (
                f"出错暂停: {step_name}"
                if reason == "error"
                else (f"人工接管暂停: {step_name}" if reason == "human_intervention" else f"断点暂停: {step_name}")
            )
            self.hud.update(lbl, self._progress_str(), paused=True, reason=reason, step_id=step_id)

        broadcaster.emit(
            "debug_paused",
            {
                "run_id": self.run_id,
                "workflow_id": self.workflow_id,
                "step_id": step_id,
                "step_name": step_name,
                "reason": reason,
                "error": error_msg,
                "variables": self.live_vars,
            },
        )

        while not self.pause_event.is_set():
            if self.takeover_record_requested:
                raise TakeoverRecordError("已切换为接管续录模式")
            if self.stop_event.is_set():
                raise StopRequestedError("调试已停止")
            time.sleep(0.06)

        self.paused_reason = ""
        return self.debug_action

    def request_human_pause(self, detail: str = "检测到人工操作键鼠") -> None:
        """Triggered immediately by HumanInterventionGuard when user physically touches mouse/keyboard."""
        if not self.pause_event.is_set() or self.stop_event.is_set() or self.takeover_record_requested:
            return
        self.paused_reason = "human_intervention"
        self.last_error = detail
        self.pause_event.clear()
        sid = self.current_step_id
        sname = self.current_step_name or "当前步骤"
        if sid:
            self.step_states[sid] = {"status": "paused", "reason": "human_intervention", "error": detail}
        if self.hud:
            self.hud.update(f"✋ {detail} · 停在「{sname}」", self._progress_str(), paused=True, reason="human_intervention", step_id=sid)
        db.add_run_log(self.run_id, "warn", f"✋ {detail}，已自动断点暂停在「{sname}」——可点浮窗「继续」或「接管续录」", step_id=sid or None, step_name=sname)
        broadcaster.emit(
            "debug_paused",
            {
                "run_id": self.run_id,
                "workflow_id": self.workflow_id,
                "step_id": sid,
                "step_name": sname,
                "reason": "human_intervention",
                "error": detail,
                "variables": self.live_vars,
            },
        )

    def request_takeover_record(self) -> bool:
        """Stop execution cleanly right here and hand off directly into Recorder Pill inserting after current step!"""
        self.takeover_after_step_id = self.current_step_id or ""
        self.takeover_record_requested = True
        self.pause_event.set()
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "takeover_record"})
        return True

    def restore_studio(self) -> None:
        restore_studio_windows(self.minimized_studio_hwnds)
        self.minimized_studio_hwnds = []

    def pause(self) -> None:
        self.paused_reason = "manual"
        self.pause_event.clear()
        if self.hud:
            self.hud.update(f"已暂停: {self.current_step_name or '等待继续'}", self._progress_str(), paused=True, reason="manual", step_id=self.current_step_id)
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "paused"})

    def resume(self) -> None:
        self.step_over_once = False
        self.debug_action = "continue"
        self.paused_reason = ""
        if self.human_guard:
            self.human_guard.arm_grace(0.75)
        self.pause_event.set()
        if self.hud:
            self.hud.update(self.current_step_name or "恢复执行...", self._progress_str(), paused=False, reason="running", step_id=self.current_step_id)
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "running"})

    def step_over(self) -> None:
        self.step_over_once = True
        self.debug_action = "step_over"
        self.paused_reason = ""
        if self.human_guard:
            self.human_guard.arm_grace(0.75)
        self.pause_event.set()
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "running"})

    def retry_current(self) -> None:
        self.debug_action = "retry"
        self.paused_reason = ""
        if self.human_guard:
            self.human_guard.arm_grace(0.75)
        self.pause_event.set()
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "running"})

    def skip_current(self) -> None:
        self.debug_action = "skip"
        self.paused_reason = ""
        if self.human_guard:
            self.human_guard.arm_grace(0.75)
        self.pause_event.set()
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "running"})

    def stop(self) -> None:
        self.stop_event.set()
        self.pause_event.set()
        broadcaster.emit("run_status", {"run_id": self.run_id, "status": "stopping"})


_DESKTOP_STEP_TYPES = {
    "mouse_click",
    "mouse_move",
    "mouse_drag",
    "mouse_scroll",
    "key_press",
    "hotkey",
    "text_input",
    "clipboard_set",
    "clipboard_get",
    "app_launch",
    "window_activate",
    "window_wait",
    "uia_click",
    "uia_set_text",
    "uia_get_text",
    "image_click",
    "image_wait",
    "ocr_click",
    "ocr_read",
    "screenshot",
    "ai_vision",
}

_DESKTOP_SCRIPT_MARKERS = (
    "ctx.mouse",
    "ctx.keyboard",
    "ctx.input",
    "ctx.window",
    "ctx.uia",
    "ctx.vision",
    "ctx.ocr",
    "ctx.ai.see",
    "headless=False",
    'mode="cdp"',
    "mode='cdp'",
)


def classify_workflow_concurrency(workflow: Workflow) -> str:
    """
    Classify whether a workflow requires exclusive physical desktop mouse/keyboard access
    ('exclusive_desktop') or can safely execute concurrently in the background ('parallel_background').
    """
    mode = getattr(workflow.settings, "concurrency_mode", "auto") or "auto"
    if mode in ("exclusive_desktop", "parallel_background"):
        return mode

    if workflow.mode == "script":
        code = workflow.script_code or ""
        if any(marker in code for marker in _DESKTOP_SCRIPT_MARKERS):
            return "exclusive_desktop"
        if "ctx.web." in code and not workflow.settings.headless and "headless=True" not in code:
            return "exclusive_desktop"
        return "parallel_background"

    def _scan(steps: list[WorkflowStep]) -> bool:
        for s in steps:
            if not s.enabled:
                continue
            if s.type in _DESKTOP_STEP_TYPES:
                return True
            if s.type.startswith("web_") and not workflow.settings.headless:
                if s.type == "web_connect" and s.params.get("headless"):
                    pass
                else:
                    return True
            if s.type == "loop_list":
                lp = s.params or {}
                if lp.get("source_mode") != "web_cards" or not workflow.settings.headless:
                    return True
            if s.type == "human_approval":
                p = s.params or {}
                if (
                    p.get("auto_type_desktop")
                    or p.get("auto_click_point")
                    or p.get("capture_mode", "full_screen") in ("full_screen", "region", "window")
                ):
                    return True
            if s.children and _scan(s.children):
                return True
            if s.else_children and _scan(s.else_children):
                return True
        return False

    return "exclusive_desktop" if _scan(workflow.steps or []) else "parallel_background"


class QueuedJob:
    def __init__(
        self,
        run_id: str,
        workflow: Workflow,
        lane: str,
        priority: int,
        seq: int,
        trigger_type: str,
        merged_vars: dict[str, Any],
        step_ids: Optional[list[str]],
        debug_mode: bool,
        pause_on_error: bool,
        start_from_step_id: Optional[str],
        stop_after_step_id: Optional[str],
        then_record: bool,
        record_options: dict[str, Any],
    ) -> None:
        self.run_id = run_id
        self.workflow = workflow
        self.lane = lane
        self.priority = max(1, min(9, int(priority)))
        self.seq = seq
        self.trigger_type = trigger_type
        self.merged_vars = merged_vars
        self.step_ids = step_ids
        self.debug_mode = debug_mode
        self.pause_on_error = pause_on_error
        self.start_from_step_id = start_from_step_id
        self.stop_after_step_id = stop_after_step_id
        self.then_record = then_record
        self.record_options = record_options
        self.enqueued_at = time.time()


class WorkflowRunner:
    """Executes visual step workflows & Python scripts with Desktop Mutex, Priority Queue, and Background Pool."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active_runs: dict[str, ActiveRunHandle] = {}
        self._run_lanes: dict[str, str] = {}
        self._desktop_run_id: Optional[str] = None
        self._background_run_ids: set[str] = set()
        self._desktop_queue: list[QueuedJob] = []
        self._background_queue: list[QueuedJob] = []
        self._enqueue_seq: int = 0

    def _max_bg_workers(self) -> int:
        try:
            return max(1, min(16, int(db.get_global_config().max_background_workers or 4)))
        except Exception:
            return 4

    def queue_snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            desktop_run = self._active_runs.get(self._desktop_run_id) if self._desktop_run_id else None
            queued_all = sorted(
                self._desktop_queue + self._background_queue,
                key=lambda j: (0 if j.lane == "exclusive_desktop" else 1, j.priority, j.seq),
            )
            return {
                "desktop_busy": self._desktop_run_id is not None,
                "desktop_run_id": self._desktop_run_id,
                "desktop_workflow_name": desktop_run.workflow_name if desktop_run else "",
                "background_running": len(self._background_run_ids),
                "max_background_workers": self._max_bg_workers(),
                "queued_count": len(queued_all),
                "queued": [
                    {
                        "run_id": j.run_id,
                        "workflow_id": j.workflow.id,
                        "workflow_name": j.workflow.name,
                        "lane": j.lane,
                        "priority": j.priority,
                        "trigger_type": j.trigger_type,
                        "wait_sec": round(now - j.enqueued_at, 1),
                    }
                    for j in queued_all
                ],
            }

    def active_runs_info(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "run_id": h.run_id,
                    "workflow_id": h.workflow_id,
                    "workflow_name": h.workflow_name,
                    "lane": self._run_lanes.get(h.run_id, "exclusive_desktop"),
                    "paused": not h.pause_event.is_set(),
                    "paused_reason": h.paused_reason,
                    "current_step_id": h.current_step_id,
                    "current_step_name": h.current_step_name,
                    "last_error": h.last_error,
                    "debug_mode": h.debug_mode,
                    "step_states": h.step_states,
                    "variables": h.live_vars,
                    "elapsed_sec": round(time.time() - h.started_at, 1),
                }
                for h in self._active_runs.values()
            ]

    def is_workflow_running(self, workflow_id: str) -> bool:
        with self._lock:
            if any(h.workflow_id == workflow_id for h in self._active_runs.values()):
                return True
            if any(j.workflow.id == workflow_id for j in self._desktop_queue):
                return True
            if any(j.workflow.id == workflow_id for j in self._background_queue):
                return True
            return False

    def is_desktop_busy(self) -> bool:
        with self._lock:
            return self._desktop_run_id is not None

    def _get(self, run_id: str) -> Optional[ActiveRunHandle]:
        with self._lock:
            return self._active_runs.get(run_id)

    def cancel_queued(self, run_id: str) -> bool:
        with self._lock:
            for q in (self._desktop_queue, self._background_queue):
                for idx, j in enumerate(q):
                    if j.run_id == run_id:
                        q.pop(idx)
                        db.add_run_log(run_id, "warn", "排队中的任务已被手动取消")
                        db.update_run(run_id, status="stopped", finished_at=utc_now_iso(), error_message="排队阶段被取消")
                        broadcaster.emit("queue_updated", self.queue_snapshot())
                        broadcaster.emit("run_finished", {"run_id": run_id, "workflow_id": j.workflow.id, "status": "stopped", "duration_ms": 0})
                        return True
        return False

    def boost_queued(self, run_id: str) -> bool:
        with self._lock:
            for q in (self._desktop_queue, self._background_queue):
                for j in q:
                    if j.run_id == run_id:
                        j.priority = 1
                        j.seq = -int(time.time() * 1000)
                        q.sort(key=lambda x: (x.priority, x.seq))
                        broadcaster.emit("queue_updated", self.queue_snapshot())
                        return True
        return False

    def stop_run(self, run_id: str) -> bool:
        if self.cancel_queued(run_id):
            return True
        h = self._get(run_id)
        if h:
            h.stop()
            return True
        return False

    def pause_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.pause()
            return True
        return False

    def resume_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.resume()
            return True
        return False

    def step_over_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.step_over()
            return True
        return False

    def retry_step_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.retry_current()
            return True
        return False

    def skip_step_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.skip_current()
            return True
        return False

    def takeover_record_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            return h.request_takeover_record()
        return False

    def restore_studio_for_run(self, run_id: str) -> bool:
        h = self._get(run_id)
        if h:
            h.restore_studio()
            return True
        restore_studio_windows()
        return True

    def stop_all(self) -> int:
        with self._lock:
            count = len(self._active_runs) + len(self._desktop_queue) + len(self._background_queue)
            for h in self._active_runs.values():
                h.stop()
            for q in (self._desktop_queue, self._background_queue):
                while q:
                    j = q.pop(0)
                    db.update_run(j.run_id, status="stopped", finished_at=utc_now_iso(), error_message="全局急停清空队列")
                    broadcaster.emit("run_finished", {"run_id": j.run_id, "workflow_id": j.workflow.id, "status": "stopped", "duration_ms": 0})
            broadcaster.emit("queue_updated", self.queue_snapshot())
            return count

    def _launch_job_locked(self, job: QueuedJob) -> None:
        handle = ActiveRunHandle(
            job.run_id,
            job.workflow.id,
            job.workflow.name,
            failsafe_corner=job.workflow.settings.failsafe_corner,
            debug_mode=job.debug_mode,
            pause_on_error=job.pause_on_error or job.debug_mode,
        )
        handle.live_vars = dict(job.merged_vars)
        self._active_runs[job.run_id] = handle
        self._run_lanes[job.run_id] = job.lane
        if job.lane == "exclusive_desktop":
            self._desktop_run_id = job.run_id
        else:
            self._background_run_ids.add(job.run_id)
        db.update_run(job.run_id, status="running", current_step="启动中...")
        t = threading.Thread(
            target=self._run_worker,
            args=(
                handle,
                job.workflow,
                job.merged_vars,
                job.step_ids,
                job.start_from_step_id,
                job.stop_after_step_id,
                job.then_record,
                job.record_options,
            ),
            daemon=True,
            name=f"AutoForgeRun-{job.run_id}",
        )
        t.start()

    def _dispatch_next_locked(self) -> None:
        if self._desktop_run_id is None and self._desktop_queue:
            self._desktop_queue.sort(key=lambda j: (j.priority, j.seq))
            nxt = self._desktop_queue.pop(0)
            db.add_run_log(nxt.run_id, "info", "桌面执行资源已释放，排队任务开始接力运行")
            self._launch_job_locked(nxt)
        max_bg = self._max_bg_workers()
        while len(self._background_run_ids) < max_bg and self._background_queue:
            self._background_queue.sort(key=lambda j: (j.priority, j.seq))
            nxt = self._background_queue.pop(0)
            db.add_run_log(nxt.run_id, "info", "后台并发槽位已释放，排队任务开始运行")
            self._launch_job_locked(nxt)
        broadcaster.emit("queue_updated", self.queue_snapshot())

    def start_workflow_async(
        self,
        workflow: Workflow,
        override_vars: Optional[dict[str, Any]] = None,
        step_ids: Optional[list[str]] = None,
        trigger_type: str = "manual",
        debug_mode: bool = False,
        pause_on_error: bool = False,
        start_from_step_id: Optional[str] = None,
        stop_after_step_id: Optional[str] = None,
        then_record: bool = False,
        record_options: Optional[dict[str, Any]] = None,
        priority: Optional[int] = None,
        on_conflict: Optional[str] = None,
    ) -> str:
        global_vars, _ = db.get_all_vars_and_secrets()
        merged_vars = {**global_vars, **(workflow.variables or {}), **(override_vars or {})}
        unified_steps = self._resolve_unified_steps(workflow)
        total = len(unified_steps) if unified_steps else (1 if (workflow.script_code or "").strip() else 0)
        lane = classify_workflow_concurrency(workflow)
        prio = int(priority if priority is not None else getattr(workflow.settings, "priority", 5))
        conflict_policy = on_conflict or getattr(workflow.settings, "on_conflict", "queue")

        with self._lock:
            desktop_busy = lane == "exclusive_desktop" and self._desktop_run_id is not None
            bg_busy = lane == "parallel_background" and len(self._background_run_ids) >= self._max_bg_workers()

            if (desktop_busy or bg_busy) and conflict_policy == "skip":
                run_id = db.create_run(workflow.id, workflow.name, trigger_type, total, merged_vars)
                holder = self._active_runs.get(self._desktop_run_id) if self._desktop_run_id else None
                reason = f"跳过执行：桌面键鼠正被「{holder.workflow_name if holder else '其他任务'}」独占"
                db.add_run_log(run_id, "warn", reason)
                db.update_run(run_id, status="stopped", finished_at=utc_now_iso(), error_message=reason)
                broadcaster.emit("toast", {"level": "warn", "message": f"「{workflow.name}」{reason}"})
                return run_id

            run_id = db.create_run(workflow.id, workflow.name, trigger_type, total, merged_vars)
            self._enqueue_seq += 1
            job = QueuedJob(
                run_id=run_id,
                workflow=workflow,
                lane=lane,
                priority=prio,
                seq=self._enqueue_seq,
                trigger_type=trigger_type,
                merged_vars=merged_vars,
                step_ids=step_ids,
                debug_mode=debug_mode,
                pause_on_error=pause_on_error,
                start_from_step_id=start_from_step_id,
                stop_after_step_id=stop_after_step_id,
                then_record=then_record,
                record_options=record_options or {},
            )

            if not desktop_busy and not bg_busy:
                self._launch_job_locked(job)
                broadcaster.emit("queue_updated", self.queue_snapshot())
            else:
                target_q = self._desktop_queue if lane == "exclusive_desktop" else self._background_queue
                target_q.append(job)
                target_q.sort(key=lambda j: (j.priority, j.seq))
                pos = target_q.index(job) + 1
                holder = self._active_runs.get(self._desktop_run_id) if self._desktop_run_id else None
                wait_msg = (
                    f"防撞车保护：桌面正由「{holder.workflow_name if holder else '前置任务'}」占用，已自动进入执行队列第 {pos} 位（优先级 P{job.priority}）"
                    if lane == "exclusive_desktop"
                    else f"后台并发槽位已满，已进入后台队列第 {pos} 位（优先级 P{job.priority}）"
                )
                db.update_run(run_id, status="queued", current_step=f"排队中（第 {pos} 位）")
                db.add_run_log(run_id, "warn", wait_msg)
                broadcaster.emit("queue_updated", self.queue_snapshot())
                broadcaster.emit("toast", {"level": "info", "message": f"⏳ 「{workflow.name}」已加入排队（第 {pos} 位），前序完成后自动接力"})
        return run_id

    def test_single_step(self, step: WorkflowStep, variables: dict[str, Any], settings: WorkflowSettings) -> dict[str, Any]:
        global_vars, secrets_map = db.get_all_vars_and_secrets()
        merged = {**global_vars, **variables}
        logs: list[dict[str, str]] = []

        def _log(msg: str, level: str = "info") -> None:
            logs.append({"level": level, "message": msg})

        dummy_stop = lambda: None
        inp = InputEngine(human_like=settings.human_like, mouse_speed=settings.mouse_speed, stop_checker=dummy_stop)
        vis = VisionEngine(input_engine=inp, stop_checker=dummy_stop)
        uia = UIAEngine()
        web = WebSession(
            default_mode=settings.browser_mode,
            default_cdp_url=settings.cdp_url,
            default_channel=settings.browser_channel,
            default_headless=settings.headless,
            stop_checker=dummy_stop,
            human_level=settings.human_level,
            stealth_level=settings.stealth_level,
            human_like=settings.human_like,
            mouse_speed=settings.mouse_speed,
        )
        ai = AIBridge()
        ctx = ExecutionContext("debug_step", merged, secrets_map, inp, vis, uia, web, ai, _log, dummy_stop)
        t0 = time.perf_counter()
        try:
            res = self._execute_step_core(step, ctx, settings, handle=None, depth=0)
            return {
                "ok": True,
                "duration_ms": int((time.perf_counter() - t0) * 1000),
                "result": res,
                "variables": merged,
                "logs": logs,
            }
        except Exception as e:
            return {
                "ok": False,
                "duration_ms": int((time.perf_counter() - t0) * 1000),
                "error": str(e),
                "traceback": traceback.format_exc(),
                "variables": merged,
                "logs": logs,
            }
        finally:
            web.close()

    def _run_worker(
        self,
        handle: ActiveRunHandle,
        workflow: Workflow,
        variables: dict[str, Any],
        step_ids: Optional[list[str]],
        start_from_step_id: Optional[str],
        stop_after_step_id: Optional[str],
        then_record: bool,
        record_options: dict[str, Any],
    ) -> None:
        run_id = handle.run_id
        settings = workflow.settings
        global_vars, secrets_map = db.get_all_vars_and_secrets()
        t0 = time.perf_counter()

        def emit_log(msg: str, level: str = "info", step_id: Optional[str] = None, step_name: Optional[str] = None) -> None:
            entry = db.add_run_log(run_id, level, msg, step_id=step_id, step_name=step_name)
            broadcaster.emit("run_log", entry)

        broadcaster.emit(
            "run_started",
            {
                "run_id": run_id,
                "workflow_id": workflow.id,
                "workflow_name": workflow.name,
                "mode": workflow.mode,
                "debug_mode": handle.debug_mode,
                "then_record": then_record,
            },
        )
        mode_desc = "断点调试" if handle.debug_mode else ("衔接录制前置回放" if then_record else "正常执行")
        emit_log(f"开始{mode_desc}「{workflow.name}」")

        is_desktop_lane = self._run_lanes.get(run_id, "exclusive_desktop") == "exclusive_desktop"
        # Check if first step intentionally targets a browser tab inside the Runfold Studio window
        first_enabled = next((s for s in (workflow.steps or []) if s.enabled), None)
        first_uses_studio_host = bool(
            first_enabled and (first_enabled.params or {}).get("allow_studio_host")
        )
        if is_desktop_lane:
            # Auto-minimize Studio window into sleek Top-Center Floating Debug Pill so target apps are unobstructed!
            if not first_uses_studio_host:
                handle.minimized_studio_hwnds = minimize_studio_windows()
                if handle.minimized_studio_hwnds:
                    time.sleep(0.18)
            if settings.show_hud or handle.debug_mode:
                handle.hud = RuntimeHUDProcess(workflow.name, f"http://127.0.0.1:{SERVER_PORT}", run_id)
            # Arm physical human intervention auto-breakpoint guard!
            handle.human_guard = HumanInterventionGuard(
                on_intervene=lambda _k, detail: handle.request_human_pause(detail),
                is_paused_fn=lambda: not handle.pause_event.is_set(),
            )
            handle.human_guard.start()
        elif settings.show_hud:
            handle.hud = RuntimeHUDProcess(workflow.name, f"http://127.0.0.1:{SERVER_PORT}", run_id)

        inp = InputEngine(human_like=settings.human_like, mouse_speed=settings.mouse_speed, stop_checker=handle.check_stop)
        vis = VisionEngine(input_engine=inp, stop_checker=handle.check_stop)
        uia = UIAEngine()
        web = WebSession(
            default_mode=settings.browser_mode,
            default_cdp_url=settings.cdp_url,
            default_channel=settings.browser_channel,
            default_headless=settings.headless,
            stop_checker=handle.check_stop,
            human_level=settings.human_level,
            stealth_level=settings.stealth_level,
            human_like=settings.human_like,
            mouse_speed=settings.mouse_speed,
        )
        ai = AIBridge()

        MAX_SUB_WORKFLOW_DEPTH = 12

        def _make_sub_caller(parent_ctx_holder: list[ExecutionContext], base_depth: int) -> Callable[..., dict[str, Any]]:
            def call_sub_workflow(sub_id: str, sub_vars: dict[str, Any], save_to: str = "") -> dict[str, Any]:
                parent_ctx = parent_ctx_holder[0]
                sub_wf = db.get_workflow(sub_id)
                if not sub_wf:
                    raise ValueError(f"找不到子流程: {sub_id}")

                cur_stack = list(getattr(parent_ctx, "_call_stack", []) or [])
                if sub_wf.id in cur_stack:
                    chain_names = []
                    for wid in cur_stack + [sub_wf.id]:
                        w_obj = db.get_workflow(wid)
                        chain_names.append(w_obj.name if w_obj else wid)
                    raise ValueError(f"检测到子流程循环调用：{' → '.join(chain_names)}")
                if len(cur_stack) >= MAX_SUB_WORKFLOW_DEPTH:
                    raise ValueError(f"子流程嵌套深度超过上限 ({MAX_SUB_WORKFLOW_DEPTH} 层)，已中止防死循环")

                emit_log(f"↳ 进入子流程「{sub_wf.name}」")
                # Snapshot outer loop counters so an inner loop inside the sub-workflow never clobbers outer counters!
                has_outer_loop_idx = "loop_index" in parent_ctx.vars
                outer_loop_idx = parent_ctx.vars.get("loop_index")
                has_outer_card_idx = "card_index" in parent_ctx.vars
                outer_card_idx = parent_ctx.vars.get("card_index")

                # Render passed sub_vars templates against live parent_ctx.vars
                rendered_sub_vars = render_template(sub_vars or {}, parent_ctx.vars, secrets_map)
                if not isinstance(rendered_sub_vars, dict):
                    rendered_sub_vars = {}

                declared_inputs = list(getattr(sub_wf, "inputs", None) or [])
                declared_outputs = list(getattr(sub_wf, "outputs", None) or [])
                has_contract = bool(declared_inputs or declared_outputs)

                if has_contract:
                    # 契约模式：只接收声明过的参数，与父流程变量彻底解耦
                    in_values, in_errors, in_extras = resolve_inputs(declared_inputs, rendered_sub_vars)
                    if in_errors:
                        raise ValueError(f"子流程「{sub_wf.name}」入参校验失败：{'；'.join(in_errors)}")
                    if in_extras:
                        emit_log(f"⚠ 子流程「{sub_wf.name}」未声明这些参数，已忽略：{', '.join(in_extras)}", "warn")
                    merged_sub = {
                        **(getattr(parent_ctx, "globals", None) or {}),
                        **(sub_wf.variables or {}),
                        **in_values,
                        "in": dict(in_values),
                    }
                else:
                    # 历史行为：子流程默认值 < 父流程实时变量 < 显式传入参数
                    merged_sub = {**(sub_wf.variables or {}), **parent_ctx.vars, **rendered_sub_vars}

                child_holder: list[ExecutionContext] = []
                child_depth = base_depth + 1
                sub_ctx = ExecutionContext(
                    run_id,
                    merged_sub,
                    secrets_map,
                    inp,
                    vis,
                    uia,
                    web,
                    ai,
                    lambda m, lvl="info": emit_log(m, lvl),
                    handle.check_stop,
                    _make_sub_caller(child_holder, child_depth),
                    workflow_id=sub_wf.id,
                    workflow_name=sub_wf.name,
                    card_stack=parent_ctx._card_stack,
                    last_window_title=getattr(parent_ctx, "_last_window_title", ""),
                    call_stack=cur_stack + [sub_wf.id],
                    global_vars=getattr(parent_ctx, "globals", None),
                )
                sub_ctx.pool = parent_ctx.pool
                child_holder.append(sub_ctx)

                result_vars: dict[str, Any] = {}
                sub_steps = self._resolve_unified_steps(sub_wf)
                try:
                    if sub_steps:
                        self._run_steps_list(
                            sub_steps,
                            sub_ctx,
                            sub_wf.settings,
                            handle,
                            emit_log,
                            depth=child_depth,
                            workflow_id=sub_wf.id,
                        )
                    elif (sub_wf.script_code or "").strip():
                        self._exec_python_code(sub_wf.script_code, sub_ctx)
                except SkipRemainingError as sub_skip:
                    # Isolate skip_remaining to the sub-workflow itself so enclosing loops continue cleanly!
                    emit_log(f"↳ 子流程「{sub_wf.name}」提前结束剩余步骤: {sub_skip}", "info")
                finally:
                    # Propagate produced variables & last active window back to parent context
                    parent_ctx._last_window_title = getattr(sub_ctx, "_last_window_title", "") or getattr(parent_ctx, "_last_window_title", "")
                    if has_contract:
                        # 契约模式：只回写声明过的输出，避免子流程内部变量污染父作用域
                        out_values, out_missing = collect_outputs(declared_outputs, sub_ctx.vars)
                        for mk in out_missing:
                            emit_log(f"⚠ 子流程「{sub_wf.name}」未产出声明的输出「{mk}」", "warn")
                        if save_to:
                            parent_ctx.vars[save_to] = out_values
                        else:
                            parent_ctx.vars.update(out_values)
                        result_vars = dict(out_values)
                    else:
                        for k, v in sub_ctx.vars.items():
                            if k in ("loop_index", "card_index"):
                                continue
                            parent_ctx.vars[k] = v
                        if has_outer_loop_idx:
                            parent_ctx.vars["loop_index"] = outer_loop_idx
                        else:
                            parent_ctx.vars.pop("loop_index", None)
                        if has_outer_card_idx:
                            parent_ctx.vars["card_index"] = outer_card_idx
                        else:
                            parent_ctx.vars.pop("card_index", None)
                        if save_to:
                            parent_ctx.vars[save_to] = dict(sub_ctx.vars)
                        result_vars = dict(sub_ctx.vars)

                emit_log(f"↵ 完成子流程「{sub_wf.name}」", "success")
                return result_vars

            return call_sub_workflow

        root_ctx_holder: list[ExecutionContext] = []
        ctx = ExecutionContext(
            run_id,
            variables,
            secrets_map,
            inp,
            vis,
            uia,
            web,
            ai,
            lambda m, lvl="info": emit_log(m, lvl),
            handle.check_stop,
            _make_sub_caller(root_ctx_holder, 0),
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            call_stack=[workflow.id],
            global_vars=global_vars,
        )
        root_ctx_holder.append(ctx)

        status = "completed"
        err_msg: Optional[str] = None
        shot_file: Optional[str] = None
        completed_count = 0
        last_ran_step_id: Optional[str] = stop_after_step_id

        try:
            unified_steps = self._resolve_unified_steps(workflow)
            if not unified_steps and (workflow.script_code or "").strip():
                if handle.hud:
                    handle.hud.update("运行 Python 代码...", "1/1")
                db.update_run(run_id, current_step="Python 代码")
                self._exec_python_code(workflow.script_code, ctx)
                completed_count = 1
            else:
                target_steps = list(unified_steps)
                if step_ids:
                    id_set = set(step_ids)
                    target_steps = [s for s in target_steps if s.id in id_set]
                if start_from_step_id:
                    idx = next((i for i, s in enumerate(target_steps) if s.id == start_from_step_id), 0)
                    target_steps = target_steps[idx:]
                    emit_log(f"从第 {idx + 1} 步「{target_steps[0].name if target_steps else ''}」开始执行")
                if stop_after_step_id:
                    idx = next((i for i, s in enumerate(target_steps) if s.id == stop_after_step_id), len(target_steps) - 1)
                    target_steps = target_steps[: idx + 1]
                    last_ran_step_id = target_steps[-1].id if target_steps else stop_after_step_id
                    emit_log(f"将在第 {len(target_steps)} 步「{target_steps[-1].name if target_steps else ''}」后停下")
                elif target_steps:
                    last_ran_step_id = target_steps[-1].id

                completed_count = self._run_steps_list(target_steps, ctx, settings, handle, emit_log, workflow_id=workflow.id)

            emit_log(f"前置/任务执行完成，总耗时 {int((time.perf_counter() - t0) * 1000)} ms", "success")

            # ★ Replay-Then-Record handoff!
            if then_record:
                try:
                    import winsound
                    winsound.Beep(880, 140)
                    winsound.Beep(1175, 180)
                except Exception:
                    pass
                emit_log("前置步骤已完整复现！正在开启衔接追加录制（按 ESC 结束录制并自动插入）...", "success")
                broadcaster.emit(
                    "replay_ready_for_record",
                    {
                        "workflow_id": workflow.id,
                        "insert_after_step_id": last_ran_step_id,
                        "completed_steps": completed_count,
                    },
                )
                # Close execution HUD before starting recorder pill
                if handle.hud:
                    handle.hud.close()
                    handle.hud = None
                time.sleep(0.35)
                recorder.start(
                    record_delays=bool(record_options.get("record_delays", True)),
                    min_delay_ms=int(record_options.get("min_delay_ms", 400)),
                    delay_mode=str(record_options.get("delay_mode", "wait_step")),
                    auto_window_activate=bool(record_options.get("auto_window_activate", True)),
                    use_relative_coords=bool(record_options.get("use_relative_coords", False)),
                    capture_thumbnails=bool(record_options.get("capture_thumbnails", True)),
                    ignore_studio=True,
                    target_workflow_id=workflow.id,
                    insert_after_step_id=last_ran_step_id,
                )
                from app.core.overlay_tools import toolbox_manager
                toolbox_manager.open_recorder_pill()
            # Keep persistent Playwright browser open while user records subsequent steps!
            if then_record and web._active_mode == "persistent":
                emit_log("保持浏览器窗口开启供衔接录制，结束录制 (ESC) 后将自动回收会话...", "info")
                while recorder.is_recording and not handle.stop_event.is_set():
                    time.sleep(0.25)
        except TakeoverRecordError:
            status = "stopped"
            err_msg = "人工接管并无缝进入续录模式"
            emit_log("已由人工接管，正在从当前步骤后自动衔接续录（按 ESC 完成并自动插入）...", "success")
            if handle.human_guard:
                handle.human_guard.stop()
                handle.human_guard = None
            if handle.hud:
                handle.hud.close()
                handle.hud = None
            after_id = handle.takeover_after_step_id or last_ran_step_id
            broadcaster.emit(
                "replay_ready_for_record",
                {
                    "workflow_id": workflow.id,
                    "insert_after_step_id": after_id,
                    "completed_steps": completed_count,
                },
            )
            time.sleep(0.25)
            recorder.start(
                record_delays=bool(record_options.get("record_delays", True)),
                min_delay_ms=int(record_options.get("min_delay_ms", 400)),
                delay_mode=str(record_options.get("delay_mode", "wait_step")),
                auto_window_activate=bool(record_options.get("auto_window_activate", True)),
                use_relative_coords=bool(record_options.get("use_relative_coords", False)),
                capture_thumbnails=bool(record_options.get("capture_thumbnails", True)),
                ignore_studio=True,
                target_workflow_id=workflow.id,
                insert_after_step_id=after_id,
            )
            from app.core.overlay_tools import toolbox_manager
            toolbox_manager.open_recorder_pill()
        except SkipRemainingError as e:
            status = "completed"
            emit_log(f"提前结束当前流程: {e}", "warn")
        except StopRequestedError as e:
            status = "stopped"
            err_msg = str(e)
            emit_log(f"任务已停止: {e}", "warn")
        except Exception as e:
            status = "failed"
            err_msg = str(e)
            emit_log(f"执行出错: {e}", "error")
            emit_log(traceback.format_exc(), "error")
            if settings.screenshot_on_error:
                try:
                    cap = capture_to_file(filename=f"err_{run_id}.png")
                    shot_file = cap["filename"]
                    emit_log(f"已自动保存失败现场截图: {shot_file}", "warn")
                except Exception:
                    pass
        finally:
            if handle.human_guard:
                handle.human_guard.stop()
                handle.human_guard = None
            web.close()
            if handle.hud:
                handle.hud.close()
            if handle.minimized_studio_hwnds and not then_record and not handle.takeover_record_requested:
                restore_studio_windows(handle.minimized_studio_hwnds)
                handle.minimized_studio_hwnds = []
            dur_ms = int((time.perf_counter() - t0) * 1000)
            db.update_run(
                run_id,
                status=status,
                finished_at=utc_now_iso(),
                duration_ms=dur_ms,
                completed_steps=completed_count,
                error_message=err_msg,
                screenshot_path=shot_file,
                variables=ctx.vars,
            )
            db.update_workflow_last_run(workflow.id, status)
            with self._lock:
                self._active_runs.pop(run_id, None)
                self._run_lanes.pop(run_id, None)
                if self._desktop_run_id == run_id:
                    self._desktop_run_id = None
                self._background_run_ids.discard(run_id)
                self._dispatch_next_locked()
            broadcaster.emit(
                "run_finished",
                {
                    "run_id": run_id,
                    "workflow_id": workflow.id,
                    "status": status,
                    "duration_ms": dur_ms,
                    "error_message": err_msg,
                    "screenshot_path": shot_file,
                    "step_states": handle.step_states,
                },
            )

    @staticmethod
    def _resolve_unified_steps(workflow: Workflow) -> list[WorkflowStep]:
        """Steps Flow and Code are one unified entity: always resolve executable steps seamlessly."""
        if workflow.steps:
            return list(workflow.steps)
        if (workflow.script_code or "").strip():
            ok, parsed, _, _ = python_to_steps(workflow.script_code, [])
            if ok and parsed:
                return parsed
        return []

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
        completed = 0
        total = len(steps)
        for idx, step in enumerate(steps, 1):
            if handle:
                handle.check_stop()
            if not step.enabled:
                if handle:
                    handle.step_states[step.id] = {"status": "skipped"}
                emit_log(f"跳过已禁用步骤: {step.name}", "info", step.id, step.name)
                continue

            # Interactive Breakpoint or Step-Over Pause BEFORE running step!
            if handle and (step.breakpoint or handle.step_over_once):
                reason = "breakpoint" if step.breakpoint else "step_over"
                handle.step_over_once = False
                emit_log(f"⏸ 调试暂停于步骤「{step.name}」({reason}) — 可查看变量或修改步骤后继续/单步", "warn", step.id, step.name)
                action = handle.pause_and_wait_debug(reason, step.id, step.name, vars_snapshot=ctx.vars)
                if action == "skip":
                    handle.step_states[step.id] = {"status": "skipped"}
                    emit_log(f"调试跳过步骤「{step.name}」", "warn", step.id, step.name)
                    continue

            # Retry loop supporting live step hot-reload on debug retry!
            live_step = step
            while True:
                if handle:
                    handle.check_stop()
                    handle.current_step_id = live_step.id
                    handle.current_step_name = live_step.name
                    handle.step_states[live_step.id] = {"status": "running"}
                    if depth == 0:
                        handle.step_index = idx
                        handle.step_total = total
                        db.update_run(handle.run_id, current_step=live_step.name, completed_steps=completed)
                        if handle.hud:
                            handle.hud.update(live_step.name, f"{idx}/{total}", paused=False, reason="running", step_id=live_step.id)
                    broadcaster.emit(
                        "step_started",
                        {
                            "run_id": handle.run_id,
                            "step_id": live_step.id,
                            "step_name": live_step.name,
                            "index": idx,
                            "total": total,
                            "variables": ctx.vars,
                        },
                    )

                if live_step.delay_before_ms > 0:
                    ctx.sleep(live_step.delay_before_ms / 1000.0)

                attempts = max(1, int(live_step.retry_count) + 1)
                last_err: Optional[Exception] = None
                step_t0 = time.perf_counter()
                res: Any = None

                for attempt in range(1, attempts + 1):
                    try:
                        if handle:
                            handle.check_stop()
                        emit_log(
                            f"执行 [{live_step.type}] {live_step.name}" + (f" (第 {attempt}/{attempts} 次尝试)" if attempt > 1 else ""),
                            "info",
                            live_step.id,
                            live_step.name,
                        )
                        # Only smart waits inspect their successor. Never copy the remaining list.
                        next_enabled = None
                        if live_step.type == "wait":
                            next_enabled = next((steps[j] for j in range(idx, len(steps)) if steps[j].enabled), None)
                        res = self._execute_step_core(
                            live_step,
                            ctx,
                            settings,
                            handle,
                            depth,
                            emit_log,
                            workflow_id=workflow_id,
                            next_step=next_enabled,
                        )
                        last_err = None
                        step_ms = int((time.perf_counter() - step_t0) * 1000)
                        emit_log(f"✓ 完成「{live_step.name}」({step_ms}ms)", "success", live_step.id, live_step.name)
                        if handle:
                            handle.live_vars = dict(ctx.vars)
                            handle.step_states[live_step.id] = {"status": "ok", "duration_ms": step_ms}
                            broadcaster.emit(
                                "step_finished",
                                {
                                    "run_id": handle.run_id,
                                    "step_id": live_step.id,
                                    "status": "ok",
                                    "duration_ms": step_ms,
                                    "result": res,
                                    "variables": ctx.vars,
                                },
                            )
                        break
                    except (StopRequestedError, SkipRemainingError, TakeoverRecordError, _LoopContinueSignal, _LoopBreakSignal):
                        raise
                    except Exception as e:
                        last_err = e
                        if attempt < attempts:
                            emit_log(f"步骤「{live_step.name}」失败，{live_step.retry_interval_ms}ms 后重试: {e}", "warn", live_step.id, live_step.name)
                            ctx.sleep(max(0.1, live_step.retry_interval_ms / 1000.0))

                if last_err is None:
                    break  # Step succeeded!

                # Step failed — handle debug pause_on_error first!
                if handle:
                    handle.step_states[live_step.id] = {"status": "error", "error": str(last_err)}
                    broadcaster.emit(
                        "step_finished",
                        {
                            "run_id": handle.run_id,
                            "step_id": live_step.id,
                            "status": "error",
                            "error": str(last_err),
                            "variables": ctx.vars,
                        },
                    )

                if handle and handle.pause_on_error and live_step.on_error == "fail":
                    emit_log(
                        f"⚠ 调试捕获错误「{live_step.name}」: {last_err} — 现场已冻结！可修改此步骤并保存后点「重试当前步」，或点「跳过/停止」",
                        "error",
                        live_step.id,
                        live_step.name,
                    )
                    action = handle.pause_and_wait_debug("error", live_step.id, live_step.name, error_msg=str(last_err), vars_snapshot=ctx.vars)
                    if action == "retry":
                        # Hot-reload latest saved step from SQLite so user's fix applies immediately!
                        if workflow_id:
                            fresh_wf = db.get_workflow(workflow_id)
                            if fresh_wf:
                                fresh_step = _find_step_by_id(fresh_wf.steps, live_step.id)
                                if fresh_step:
                                    live_step = fresh_step
                                    emit_log(f"已热加载最新保存的步骤配置「{live_step.name}」，重新尝试执行...", "info", live_step.id, live_step.name)
                        continue
                    elif action == "skip":
                        handle.step_states[live_step.id] = {"status": "skipped", "error": str(last_err)}
                        emit_log(f"已跳过出错步骤「{live_step.name}」继续后续步骤", "warn", live_step.id, live_step.name)
                        break
                    else:
                        raise last_err

                if live_step.on_error == "continue":
                    emit_log(f"步骤「{live_step.name}」出错（已忽略并继续）: {last_err}", "warn", live_step.id, live_step.name)
                    break
                elif live_step.on_error == "skip_remaining":
                    emit_log(f"步骤「{live_step.name}」出错，跳过后续步骤: {last_err}", "warn", live_step.id, live_step.name)
                    raise SkipRemainingError(str(last_err))
                else:
                    raise last_err

            completed += 1
            after_ms = settings.default_delay_ms if live_step.delay_after_ms is None else live_step.delay_after_ms
            if after_ms > 0:
                ctx.sleep(after_ms / 1000.0)

        return completed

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
            if p.get("relative_to_card") and ctx.current_card and ctx.current_card.get("x") is not None:
                x = int(ctx.current_card["x"]) + int(p.get("card_offset_x", 0) or 0)
                y = int(ctx.current_card["y"]) + int(p.get("card_offset_y", 0) or 0)
            else:
                use_rel = bool(p.get("relative_to_window", False))
                raw_x = int(p.get("rel_x", p.get("x", 0))) if use_rel else int(p.get("x", 0))
                raw_y = int(p.get("rel_y", p.get("y", 0))) if use_rel else int(p.get("y", 0))
                x, y = resolve_coords(
                    raw_x,
                    raw_y,
                    window_title=str(p.get("window_title", "")),
                    relative_to_window=use_rel,
                )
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
                except Exception:
                    # Gracefully fall back to recorded coordinates if tab title changed
                    pass

            # Pre-click visual readiness guard (especially vital for Remote Desktop / slow app loading!)
            patch_file = p.get("ready_patch")
            if patch_file and (THUMBNAILS_DIR / str(patch_file)).is_file() and getattr(settings, "smart_pacing", True):
                self._wait_click_target_ready(
                    patch_path=str(THUMBNAILS_DIR / str(patch_file)),
                    tx=x + int(p.get("offset_x", 0)),
                    ty=y + int(p.get("offset_y", 0)),
                    ctx=ctx,
                    log_fn=log_fn,
                    step=step,
                )

            return ctx._input_engine.click(
                x + int(p.get("offset_x", 0)),
                y + int(p.get("offset_y", 0)),
                button=str(p.get("button", "left")),
                clicks=int(p.get("clicks", 1)),
                jitter_px=int(p.get("jitter_px", 0)),
                hold_ms=int(p.get("hold_ms", 0)),
            )

        if t == "mouse_drag":
            ctx._input_engine.drag(
                int(p.get("x1", 0)),
                int(p.get("y1", 0)),
                int(p.get("x2", 0)),
                int(p.get("y2", 0)),
                button=str(p.get("button", "left")),
                duration_sec=float(p.get("duration_sec", 0.45)),
            )
            return True

        if t == "mouse_scroll":
            x = int(p["x"]) if p.get("x") not in (None, "") else None
            y = int(p["y"]) if p.get("y") not in (None, "") else None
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
                    "⚠ 检测到当前前台为向日葵/远程桌面软件，而本服务非管理员权限；若输入被系统拦截，请右键「启动_AutoForge.bat」以管理员身份运行",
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
            from app.core.vision_engine import clean_extracted_text
            txt = clean_extracted_text(get_clipboard_text(), str(p.get("clean_mode", "trim")))
            if p.get("save_to"):
                ctx.vars[str(p["save_to"])] = txt
            return txt

        # ---- 3. Window & Desktop UIA ----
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
            from app.core.vision_engine import clean_extracted_text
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
            from app.core.vision_engine import clean_extracted_text
            val = ctx.web.extract(
                selector=str(p.get("selector", "")),
                extract_type=str(p.get("extract_type", "inner_text")),
                attr_name=str(p.get("attr_name", "")),
                timeout_ms=int(p.get("timeout_ms", 10000)),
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
            if handle:
                handle.paused_reason = "approval"
                handle.step_states[step.id] = {"status": "waiting_approval"}
                if handle.hud:
                    handle.hud.update(f"等待手机/客户端审批: {p.get('title', step.name)}", paused=True)
            log_fn(f"📱 已截屏并发送审批/验证码请求至客户端「{p.get('title', step.name)}」，挂起等待回传...", "warn", step.id, step.name)

            opts = p.get("options") or []
            if isinstance(opts, str):
                opts = [o.strip() for o in opts.split(",") if o.strip()]

            apr_res = approval_manager.request_approval(
                run_id=ctx.run_id,
                workflow_id=workflow_id,
                workflow_name=handle.workflow_name if handle else "",
                title=str(p.get("title") or step.name),
                prompt=str(p.get("prompt", "")),
                approval_type=str(p.get("approval_type", "text_input")),
                options=opts,
                capture_mode=str(p.get("capture_mode", "full_screen")),
                window_title=str(p.get("window_title", "")),
                region=p.get("region"),
                web_selector=str(p.get("web_selector", "")),
                web_session=ctx.web,
                step_id=step.id,
                step_name=step.name,
                timeout_sec=int(p.get("timeout_sec", 300)),
                notify_webhook=str(p.get("notify_webhook", "")),
                stop_checker=handle.check_stop if handle else None,
            )
            if handle:
                handle.paused_reason = ""
                if handle.hud:
                    handle.hud.update(f"已收到审批回传，继续执行...", paused=False)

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
            item = ctx.pool.read_item(pool_name, fresh=p.get("fresh") is True)
            save_var = str(p.get("save_to") or "pool_item")
            if item is None:
                ctx.vars[save_var] = None
                ctx.vars[f"{save_var}_empty"] = True
                on_empty = str(p.get("on_empty", "skip_remaining"))
                if on_empty == "skip_remaining":
                    raise SkipRemainingError(f"数据池「{pool_name}」已全部消费完毕")
                elif on_empty == "fail":
                    raise RuntimeError(f"数据池「{pool_name}」为空，无法获取下一条配置")
                return {"empty": True, "pool": pool_name}
            val = _maybe_parse_json_container(item["value"])
            ctx.vars[save_var] = val
            ctx.vars[f"{save_var}_empty"] = False
            ctx.vars[f"{save_var}_remaining"] = item["remaining"]
            if item.get("reused"):
                log_fn(f"复用数据池「{pool_name}」本轮数据", "info", step.id, step.name)
                return item
            log_fn(f"📦 从数据池「{pool_name}」取出条目 (剩余 {item['remaining']} 条): {str(item['raw_text'])[:60]}", "info", step.id, step.name)
            return item

        if t == "pool_push":
            pool_name = str(p.get("pool_name", "")).strip()
            val = p.get("value", "")
            if isinstance(val, str):
                try:
                    val = json.loads(val)
                except Exception:
                    pass
            res = db.push_pool_items(pool_name, val if isinstance(val, list) else [val])
            return {"added": res["added"], "pool": pool_name}

        # ---- 7. Control Flow & Data ----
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
            except (StopRequestedError, SkipRemainingError, TakeoverRecordError, ValueError):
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
                if not pool_name:
                    raise ValueError("请在循环步骤中选择一个动态数据池")
                for idx in range(max_cap):
                    if handle:
                        handle.check_stop()
                    item = db.pop_pool_item(pool_name, run_id=ctx.run_id)
                    if item is None:
                        log_fn(f"📦 数据池「{pool_name}」已全部遍历完毕（共 {iterations} 条）", "info", step.id, step.name)
                        break
                    val = _maybe_parse_json_container(item["value"])
                    ctx.vars[item_var] = val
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
            return self._execute_loop_list_impl(
                step, p, ctx, settings, handle, depth, log_fn, workflow_id=workflow_id
            )
        finally:
            frame.close()

    def _execute_loop_list_impl(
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
        """
        Universal Dynamic List / Card Loop Engine (`loop_list`):
        Supports BOTH Web Similar DOM Cards (`web_cards`) AND Zero-CDP Screen/Desktop/Remote-Desktop Lists
        (`ocr_items`, `image_items`, `grid_step`), with dynamic count, fingerprint deduplication
        (never chat with the same card twice!), auto-scroll pagination, and per-card error isolation!
        """
        source_mode = str(p.get("source_mode") or "web_cards").strip()
        item_var = str(p.get("item_var") or "card_text").strip() or "card_text"
        click_before = bool(p.get("click_before_children", True))
        # 循环项内部的点击目标（如表格行里的「修改」按钮）；为空表示直接点循环项本身
        click_inner = str(p.get("click_inner") or "").strip()
        after_click_wait_ms = max(0, int(p.get("after_click_wait_ms", 600) or 600))
        dedupe = bool(p.get("dedupe", True))
        auto_scroll = bool(p.get("auto_scroll", True))
        scroll_clicks = int(p.get("scroll_clicks", -6) or -6)
        scroll_delta_y = int(p.get("scroll_delta_y", 650) or 650)
        scroll_wait_ms = max(200, int(p.get("scroll_wait_ms", 900) or 900))
        raw_max = int(p.get("max_items", 30) if p.get("max_items") not in (None, "") else 30)
        cap = 500 if raw_max <= 0 else max(1, min(500, raw_max))
        on_item_error = str(p.get("on_item_error") or "continue_item").strip()
        return_mode = str(p.get("return_mode") or "none").strip()
        region = p.get("region") if isinstance(p.get("region"), dict) else None
        raw_window_title = str(p.get("window_title") or "").strip()
        try:
            raw_window_hwnd = int(p.get("window_hwnd") or 0)
        except Exception:
            raw_window_hwnd = 0
        effective_window_title = raw_window_title or (
            getattr(ctx, "_last_window_title", "") if source_mode != "web_cards" else ""
        )
        initial_wait_sec = max(0.0, min(30.0, float(p.get("initial_wait_sec", 3.5) if p.get("initial_wait_sec") not in (None, "") else 3.5)))

        # Filter: only items matching ALL/ANY conditions enter the loop (empty filter = every item).
        filter_spec = normalize_filter(p.get("filter"))
        filter_needs_card_text = any(c["field"] == "card_text" for c in filter_spec["conditions"])
        tab_index = p.get("tab_index")
        tab_match = str(p.get("tab_match") or "").strip()

        seen_fps: set[str] = set()
        dup_counted: set[str] = set()
        filtered_keys: set[str] = set()
        processed = 0
        skipped_dupes = 0
        filtered_out = 0
        failed_items = 0
        empty_scrolls = 0
        active_win_rect: Optional[dict[str, int]] = None

        if filter_spec["enabled"]:
            log_fn(f"🔎 循环过滤条件：{describe_filter(filter_spec)}", "info", step.id, step.name)

        def _summary_tail() -> str:
            return (
                (f"，条件过滤掉 {filtered_out} 项" if filtered_out else "")
                + (f"，跳过重复 {skipped_dupes} 次" if skipped_dupes else "")
                + (f"，异常跳过 {failed_items} 项" if failed_items else "")
            )

        has_prev_loop_idx = "loop_index" in ctx.vars
        prev_loop_idx = ctx.vars.get("loop_index")
        has_prev_card_idx = "card_index" in ctx.vars
        prev_card_idx = ctx.vars.get("card_index")

        def _ensure_target_window(quiet: bool = True) -> Optional[dict[str, int]]:
            """Bring target desktop window to foreground and refresh its live bounds before scanning/scrolling."""
            nonlocal active_win_rect
            if not effective_window_title and not raw_window_hwnd:
                return None
            try:
                w = activate_window(
                    title_pattern=effective_window_title,
                    hwnd=raw_window_hwnd or None,
                    timeout_sec=3.0,
                )
                if w and w.get("rect") and w["rect"].get("width", 0) > 20:
                    active_win_rect = w["rect"]
                    ctx._last_window_title = effective_window_title or str(w.get("title") or "")
                    return active_win_rect
            except Exception as we:
                if not quiet:
                    log_fn(f"⚠ 未能置顶目标窗口「{effective_window_title or raw_window_hwnd}」：{we}", "warn", step.id, step.name)
            return active_win_rect

        def _effective_bounds() -> Optional[dict[str, int]]:
            if region and region.get("width", 0) > 0 and region.get("height", 0) > 0:
                return region
            if active_win_rect and active_win_rect.get("width", 0) > 0 and active_win_rect.get("height", 0) > 0:
                return active_win_rect
            return None

        if (effective_window_title or raw_window_hwnd) and source_mode != "web_cards":
            _ensure_target_window(quiet=False)

        def _restore_outer_indices() -> None:
            if has_prev_loop_idx:
                ctx.vars["loop_index"] = prev_loop_idx
            else:
                ctx.vars.pop("loop_index", None)
            if has_prev_card_idx:
                ctx.vars["card_index"] = prev_card_idx
            else:
                ctx.vars.pop("card_index", None)

        def _make_card_region(cx: int, cy: int, slot_top: Optional[int] = None, slot_bot: Optional[int] = None) -> dict[str, int]:
            if region and region.get("width", 0) > 0 and region.get("height", 0) > 0:
                rl, rt = int(region["left"]), int(region["top"])
                rw, rh = int(region["width"]), int(region["height"])
                t_y = max(rt, (slot_top - 6) if slot_top is not None else (cy - 48))
                b_y = min(rt + rh, (slot_bot + 6) if slot_bot is not None else (cy + 48))
                return {"left": rl, "top": t_y, "width": max(40, rw), "height": max(32, b_y - t_y)}
            t_y = max(0, (slot_top - 6) if slot_top is not None else (cy - 48))
            b_y = (slot_bot + 6) if slot_bot is not None else (cy + 48)
            return {"left": max(0, cx - 220), "top": t_y, "width": 440, "height": max(32, b_y - t_y)}

        def _push_card_ctx(card_dict: dict[str, Any]) -> None:
            reg_c = card_dict.get("region") or {}
            ctx.vars["card_x"] = int(card_dict.get("x", 0) or 0)
            ctx.vars["card_y"] = int(card_dict.get("y", 0) or 0)
            ctx.vars["card_left"] = int(reg_c.get("left", 0) or 0)
            ctx.vars["card_top"] = int(reg_c.get("top", 0) or 0)
            ctx.vars["card_width"] = int(reg_c.get("width", 0) or 0)
            ctx.vars["card_height"] = int(reg_c.get("height", 0) or 0)
            if hasattr(ctx, "_card_stack"):
                ctx._card_stack.append(card_dict)

        def _pop_card_ctx() -> None:
            if hasattr(ctx, "_card_stack") and ctx._card_stack:
                ctx._card_stack.pop()

        def _get_screen_bounds() -> tuple[int, int]:
            try:
                import ctypes
                u32 = ctypes.windll.user32
                return max(800, int(u32.GetSystemMetrics(0))), max(600, int(u32.GetSystemMetrics(1)))
            except Exception:
                return 1920, 1080

        sw_all, sh_all = _get_screen_bounds()

        def _park_mouse_safe(settle_sec: float = 0.12) -> None:
            """
            Park cursor at a neutral hover-free edge before scanning or after scrolling,
            preventing accidental :hover popups/tooltips/menus from obscuring cards or corrupting fingerprints.
            """
            try:
                bounds = _effective_bounds()
                if bounds:
                    rl, rt = int(bounds["left"]), int(bounds["top"])
                    rw, rh = int(bounds["width"]), int(bounds["height"])
                    if rl >= 24:
                        px, py = max(8, rl - 16), max(40, min(sh_all - 40, rt + 16))
                    elif rl + rw <= sw_all - 24:
                        px, py = min(sw_all - 8, rl + rw + 16), max(40, min(sh_all - 40, rt + 16))
                    else:
                        px, py = max(8, rl + 10), max(40, min(sh_all - 40, rt + rh // 2))
                else:
                    # Safe neutral left margin (never (0,0) hot corner, never over center cards)
                    px, py = 10, max(90, min(sh_all - 90, sh_all // 2))
                ctx._input_engine.move(px, py, duration=0.0)
                if settle_sec > 0:
                    ctx.sleep(settle_sec)
            except Exception:
                pass

        def _is_in_safe_viewport(cx: int, cy: int) -> bool:
            """Skip cards clipped within 22px of the bottom/top edge so scroll brings them cleanly into view first."""
            edge_pad = 22
            bounds = _effective_bounds()
            if bounds:
                rt = int(bounds["top"])
                rb = rt + int(bounds["height"])
                return (rt + 8) <= cy <= (rb - edge_pad)
            return 28 <= cy <= (sh_all - 48)

        def _scroll_gutter(fallback_xy: Optional[tuple[int, int]] = None) -> tuple[Optional[int], Optional[int]]:
            """Prefer right-side safe gutter inside the list/window region so scrolling doesn't hover card centers."""
            bounds = _effective_bounds()
            if bounds:
                gx = int(bounds["left"]) + max(16, int(bounds["width"]) - 24)
                gy = int(bounds["top"]) + int(bounds["height"]) // 2
                return gx, gy
            if fallback_xy:
                return fallback_xy
            return sw_all // 2, sh_all // 2

        from app.core.vision_engine import VisionEngine as _VE

        def _smart_scroll_and_align(fallback_xy: Optional[tuple[int, int]] = None) -> bool:
            """
            Closed-loop overlap-safe scroll:
            1. Ensures target desktop window is focused (if configured).
            2. Captures before-scroll thumbnail.
            3. Scrolls with gentle overlap-safe clicks (never skips cards!), then immediately parks mouse safely.
            4. Waits until scrolling animation settles (2 steady frames), and verifies pixels actually moved.
            Returns True if the list visually moved, False if we reached the true bottom!
            """
            if effective_window_title or raw_window_hwnd:
                _ensure_target_window(quiet=True)
            scan_reg = region or None
            before = _VE.capture_region_thumb(region=scan_reg, window_title=effective_window_title)
            # Gentle overlap-safe clicks: default -4 instead of huge jumps so ~35% overlap prevents skipped cards
            gentle_clicks = scroll_clicks if p.get("scroll_clicks") not in (None, "") else -4
            sx, sy = _scroll_gutter(fallback_xy)

            def _do_wheel_and_settle(x_pos: Optional[int], y_pos: Optional[int]) -> float:
                ctx._input_engine.scroll(clicks=gentle_clicks, x=x_pos, y=y_pos)
                _park_mouse_safe(settle_sec=0.14)
                if before is None:
                    ctx.sleep(scroll_wait_ms / 1000.0)
                    return 1.0
                # Poll frame settle (smooth scroll / lazy-load) up to scroll_wait_ms
                deadline = time.time() + max(0.35, scroll_wait_ms / 1000.0)
                prev_f = _VE.capture_region_thumb(region=scan_reg, window_title=effective_window_title)
                while time.time() < deadline:
                    if handle:
                        handle.check_stop()
                    ctx.sleep(0.16)
                    cur_f = _VE.capture_region_thumb(region=scan_reg, window_title=effective_window_title)
                    if _VE.thumb_diff_ratio(prev_f, cur_f) < 0.005:
                        prev_f = cur_f
                        break
                    prev_f = cur_f
                return _VE.thumb_diff_ratio(before, prev_f)

            moved_ratio = _do_wheel_and_settle(sx, sy)
            if moved_ratio < 0.008 and fallback_xy and (sx, sy) != fallback_xy:
                # Gutter may have been outside inner scroll container — retry once at last card coordinate
                moved_ratio = _do_wheel_and_settle(fallback_xy[0], fallback_xy[1])
            return moved_ratio >= 0.008

        # ---- Mode 1: Web Similar DOM Cards (CDP / Playwright) ----
        if source_mode == "web_cards":
            selector = str(p.get("selector") or "").strip()
            if not selector:
                raise ValueError("请先在右侧属性栏拾取或填写网页同类卡片选择器")
            # Pin the user-selected tab/window (index or title/url match) before iterating.
            if tab_index is not None or tab_match:
                try:
                    tab = ctx.web.resolve_target_page(tab_index=tab_index, tab_match=tab_match)
                    log_fn(
                        f"🎯 已定位目标标签页：#{tab.get('index')} {str(tab.get('title') or '')[:30]}",
                        "info",
                        step.id,
                        step.name,
                    )
                except Exception as te:
                    log_fn(f"⚠ 未能定位目标标签页：{te}", "warn", step.id, step.name)
            list_page = ctx.web._ensure_page()
            epoch = 0
            nodupe_keys: set[str] = set()

            def _resolve_web_target(t: dict[str, Any]) -> Optional[dict[str, Any]]:
                """
                Re-scan immediately before acting and resolve the SAME item (uid → fingerprint → index),
                so a re-render / lazy-load between scan and click can never make us click a different card.
                """
                try:
                    fresh = ctx.web.query_list_items(selector)
                except Exception:
                    return t
                if not fresh:
                    return None
                for it in fresh:
                    if t.get("uid") and it.get("uid") == t.get("uid"):
                        return it
                for it in fresh:
                    if it["fingerprint"] == t["fingerprint"]:
                        return it
                idx = int(t.get("index", -1))
                if 0 <= idx < len(fresh) and fresh[idx]["fingerprint"] == t["fingerprint"]:
                    return fresh[idx]
                return None

            while processed < cap:
                if handle:
                    handle.check_stop()
                if list_page and not list_page.is_closed():
                    ctx.web._page = list_page
                    try:
                        list_page.bring_to_front()
                    except Exception:
                        pass

                # Park virtual pointer at neutral (2, 2) so CSS :hover popups don't block cards
                ctx.web.park_mouse_neutral()
                items = ctx.web.query_list_items(selector)
                # Smart initial readiness wait: in nested loops (e.g. outer loop just searched a new keyword),
                # wait patiently for cards to finish rendering instead of exiting with 0 items!
                if not items and processed == 0 and initial_wait_sec > 0:
                    wait_deadline = time.time() + initial_wait_sec
                    while not items and time.time() < wait_deadline:
                        if handle:
                            handle.check_stop()
                        ctx.sleep(0.35)
                        items = ctx.web.query_list_items(selector)
                    if not items:
                        log_fn(f"等待 {initial_wait_sec:.1f}s 后仍未检测到网页卡片 ({selector})，本轮子循环结束", "warn", step.id, step.name)
                target: Optional[dict[str, Any]] = None
                passed_items, rejected_items = split_items(items, filter_spec)
                for it in rejected_items:
                    fk = it["fingerprint"]
                    if fk not in filtered_keys:
                        filtered_keys.add(fk)
                        filtered_out += 1
                if dedupe:
                    for it in passed_items:
                        fp = it["fingerprint"]
                        if fp in seen_fps:
                            if fp not in dup_counted:
                                dup_counted.add(fp)
                                skipped_dupes += 1
                            continue
                        target = it
                        break
                else:
                    # No-dedupe: every visible item once per screen; after a scroll a new epoch starts.
                    for it in passed_items:
                        key = f"{epoch}:{it['index']}:{it['fingerprint']}"
                        if key in nodupe_keys:
                            continue
                        nodupe_keys.add(key)
                        target = it
                        break

                if target is None:
                    if auto_scroll and empty_scrolls < 2:
                        empty_scrolls += 1
                        epoch += 1
                        log_fn(f"当前屏卡片已全部处理，对齐滚动加载更多（第 {empty_scrolls}/2 次）...", "info", step.id, step.name)
                        moved = ctx.web.scroll_list_aligned(selector=selector, delta_y=scroll_delta_y)
                        ctx.sleep(scroll_wait_ms / 1000.0)
                        if not moved and empty_scrolls >= 2:
                            break
                        continue
                    break

                empty_scrolls = 0
                seen_fps.add(target["fingerprint"])
                card_label = target["text"][:32] or f"#{target['index'] + 1}"

                # Resolve the live element right before acting (guards against DOM re-render drift).
                live = _resolve_web_target(target)
                if live is None:
                    log_fn(f"⚠ 卡片已从列表中消失或内容已变化，自动跳过：{card_label}", "warn", step.id, step.name)
                    continue

                ctx.vars["loop_index"] = processed
                ctx.vars["card_index"] = processed + 1
                ctx.vars[item_var] = live["text"]
                ctx.vars["item_index"] = processed + 1
                ctx.vars["item_href"] = live.get("href", "")
                ctx.vars["item_id"] = live.get("did", "")
                ctx.vars["item_attrs"] = live.get("attrs", {})
                log_fn(f"▶ 开始处理第 {processed + 1} 张网页卡片：{card_label}", "info", step.id, step.name)

                card_rect = {
                    "left": int(live.get("left", 0) or 0),
                    "top": int(live.get("top", 0) or 0),
                    "width": int(live.get("width", 0) or 0),
                    "height": int(live.get("height", 0) or 0),
                }
                _push_card_ctx(
                    {
                        "x": card_rect["left"] + card_rect["width"] // 2,
                        "y": card_rect["top"] + card_rect["height"] // 2,
                        "region": card_rect if card_rect["width"] > 0 else None,
                        "selector": selector,
                        "index": live["index"],
                        "uid": live.get("uid", ""),
                        "text": live["text"],
                        "href": live.get("href", ""),
                        "id": live.get("did", ""),
                        "attrs": live.get("attrs", {}),
                    }
                )
                break_requested = False
                try:
                    if click_before:
                        ctx.web.click_nth(selector, live.get("dom_index", live["index"]), uid=live.get("uid", ""), inner=click_inner)
                        if after_click_wait_ms > 0:
                            ctx.sleep(after_click_wait_ms / 1000.0)
                    else:
                        # In-card mode: center card cleanly in viewport without opening detail page!
                        fresh_r = ctx.web.center_nth(selector, live.get("dom_index", live["index"]), uid=live.get("uid", ""))
                        if fresh_r and fresh_r.get("width", 0) > 0:
                            ctx.vars["card_x"] = fresh_r["left"] + fresh_r["width"] // 2
                            ctx.vars["card_y"] = fresh_r["top"] + fresh_r["height"] // 2
                            if hasattr(ctx, "_card_stack") and ctx._card_stack:
                                ctx._card_stack[-1]["x"] = ctx.vars["card_x"]
                                ctx._card_stack[-1]["y"] = ctx.vars["card_y"]
                                ctx._card_stack[-1]["region"] = fresh_r
                    _sync_loop_frame(ctx)
                    _pre_page = getattr(ctx.web, "_page", None)
                    _pre_win = getattr(ctx, "_last_window_title", "")
                    if step.children:
                        with ctx.pool.iteration():
                            self._run_steps_list(step.children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
                    _restore_loop_scope_after_children(ctx, _pre_page, _pre_win)
                    if return_mode in ("close_new_tab", "browser_back"):
                        ctx.web.return_to_list_page(list_page, return_mode=return_mode)
                        ctx.sleep(0.35)
                    processed += 1
                except _LoopContinueSignal:
                    processed += 1
                    if return_mode in ("close_new_tab", "browser_back"):
                        ctx.web.return_to_list_page(list_page, return_mode=return_mode)
                        ctx.sleep(0.35)
                except _LoopBreakSignal:
                    processed += 1
                    break_requested = True
                    if return_mode in ("close_new_tab", "browser_back"):
                        ctx.web.return_to_list_page(list_page, return_mode=return_mode)
                        ctx.sleep(0.35)
                except (StopRequestedError, SkipRemainingError, TakeoverRecordError, ValueError):
                    raise
                except Exception as item_err:
                    if on_item_error == "continue_item":
                        failed_items += 1
                        log_fn(f"⚠ 第 {processed + 1} 张卡片处理异常，已自动跳过继续下一张：{item_err}", "warn", step.id, step.name)
                        eff_ret = "close_new_tab" if (ctx.web._page and list_page and ctx.web._page != list_page) else return_mode
                        if eff_ret in ("close_new_tab", "browser_back"):
                            ctx.web.return_to_list_page(list_page, return_mode=eff_ret)
                            ctx.sleep(0.35)
                    else:
                        raise
                finally:
                    _pop_card_ctx()
                if break_requested:
                    break

            _restore_outer_indices()
            log_fn(
                f"✓ 网页卡片循环完成：共处理 {processed} 张" + _summary_tail(),
                "success",
                step.id,
                step.name,
            )
            return {
                "processed": processed,
                "filtered_out": filtered_out,
                "skipped_duplicates": skipped_dupes,
                "failed_items": failed_items,
                "source_mode": source_mode,
            }

        # ---- Mode 1.5: Native Windows UIA Desktop List/Card Items (`uia_items`) ----
        if source_mode == "uia_items":
            uia_ctrl_type = str(p.get("uia_control_type") or "ListItemControl,DataItemControl,TreeItemControl").strip()
            uia_ctrl_name = str(p.get("uia_control_name") or "").strip()
            uia_class_name = str(p.get("uia_class_name") or "").strip()
            uia_automation_id = str(p.get("uia_automation_id") or "").strip()
            uia_container = p.get("uia_container") if isinstance(p.get("uia_container"), dict) else None
            uia_size = p.get("uia_size") if isinstance(p.get("uia_size"), dict) else None
            ox = int(p.get("offset_x", 0) or 0)
            oy = int(p.get("offset_y", 0) or 0)
            last_hit_xy: Optional[tuple[int, int]] = None
            page_cursor = 0

            def _scan_uia() -> list[dict[str, Any]]:
                return ctx.uia.find_list_items(
                    window_title=effective_window_title,
                    control_type=uia_ctrl_type,
                    control_name=uia_ctrl_name,
                    region=region,
                    class_name=uia_class_name,
                    automation_id=uia_automation_id,
                    container=uia_container,
                    size=uia_size,
                )

            while processed < cap:
                if handle:
                    handle.check_stop()
                if effective_window_title or raw_window_hwnd:
                    _ensure_target_window(quiet=True)
                _park_mouse_safe(settle_sec=0.1)

                uia_hits = _scan_uia()
                if not uia_hits and processed == 0 and initial_wait_sec > 0:
                    wait_deadline = time.time() + initial_wait_sec
                    while not uia_hits and time.time() < wait_deadline:
                        if handle:
                            handle.check_stop()
                        ctx.sleep(0.35)
                        uia_hits = _scan_uia()
                    if not uia_hits:
                        log_fn(f"等待 {initial_wait_sec:.1f}s 后未在窗口「{effective_window_title or '当前桌面'}」发现 UIA 列表项，结束本轮遍历", "warn", step.id, step.name)

                picked_uia: Optional[dict[str, Any]] = None
                clipped_remaining = False
                passed_hits, rejected_hits = split_items(uia_hits, filter_spec)
                for h in rejected_hits:
                    fk = h["fingerprint"]
                    if fk not in filtered_keys:
                        filtered_keys.add(fk)
                        filtered_out += 1
                if dedupe:
                    for h in passed_hits:
                        if not _is_in_safe_viewport(int(h["cx"]), int(h["cy"])):
                            clipped_remaining = True
                            continue
                        fp = h["fingerprint"]
                        if _VE.is_fingerprint_seen(fp, seen_fps):
                            if fp not in dup_counted:
                                dup_counted.add(fp)
                                skipped_dupes += 1
                            continue
                        picked_uia = h
                        break
                else:
                    safe_hits = [h for h in passed_hits if _is_in_safe_viewport(int(h["cx"]), int(h["cy"]))]
                    if page_cursor < len(safe_hits):
                        picked_uia = safe_hits[page_cursor]
                        page_cursor += 1
                    elif len(safe_hits) < len(uia_hits):
                        clipped_remaining = True

                if picked_uia is None:
                    if auto_scroll and empty_scrolls < 2 and (processed > 0 or uia_hits):
                        empty_scrolls += 1
                        page_cursor = 0
                        hint = "底部有半截控件项，微调滚屏对齐..." if clipped_remaining else f"当前屏桌面列表项已处理完，对齐滚屏加载更多（第 {empty_scrolls}/2 次）..."
                        log_fn(hint, "info", step.id, step.name)
                        moved = _smart_scroll_and_align(last_hit_xy)
                        if not moved:
                            log_fn("已检测到窗口列表触底（画面无位移），自动结束循环", "info", step.id, step.name)
                            break
                        continue
                    break

                empty_scrolls = 0
                seen_fps.add(picked_uia["fingerprint"])
                last_hit_xy = (int(picked_uia["cx"]), int(picked_uia["cy"]))
                ctx.vars["loop_index"] = processed
                ctx.vars["card_index"] = processed + 1
                ctx.vars[item_var] = picked_uia.get("text") or picked_uia.get("name") or ""
                ctx.vars["item_index"] = processed + 1
                ctx.vars["item_name"] = picked_uia.get("name") or ""
                ctx.vars["item_automation_id"] = picked_uia.get("automation_id") or ""
                ctx.vars["item_control_type"] = picked_uia.get("control_type") or ""
                ctx.vars["item_class_name"] = picked_uia.get("class_name") or ""
                log_fn(
                    f"▶ 开始处理第 {processed + 1} 项桌面列表控件：{str(ctx.vars[item_var])[:32]}",
                    "info",
                    step.id,
                    step.name,
                )
                _push_card_ctx(
                    {
                        "x": int(picked_uia["cx"]),
                        "y": int(picked_uia["cy"]),
                        "region": picked_uia["rect"],
                        "text": str(ctx.vars[item_var]),
                        "name": picked_uia.get("name") or "",
                        "automation_id": picked_uia.get("automation_id") or "",
                        "control_type": picked_uia.get("control_type") or "",
                        "class_name": picked_uia.get("class_name") or "",
                    }
                )
                break_requested = False
                try:
                    if click_before:
                        ctx._input_engine.click(int(picked_uia["cx"]) + ox, int(picked_uia["cy"]) + oy)
                        if after_click_wait_ms > 0:
                            ctx.sleep(after_click_wait_ms / 1000.0)
                    _sync_loop_frame(ctx)
                    _pre_page = getattr(ctx.web, "_page", None)
                    _pre_win = getattr(ctx, "_last_window_title", "")
                    if step.children:
                        with ctx.pool.iteration():
                            self._run_steps_list(step.children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
                    _restore_loop_scope_after_children(ctx, _pre_page, _pre_win)
                    processed += 1
                except _LoopContinueSignal:
                    processed += 1
                except _LoopBreakSignal:
                    processed += 1
                    break_requested = True
                except (StopRequestedError, SkipRemainingError, TakeoverRecordError, ValueError):
                    raise
                except Exception as item_err:
                    if on_item_error == "continue_item":
                        failed_items += 1
                        log_fn(f"⚠ 第 {processed + 1} 项桌面控件执行失败，已跳过继续下一项：{item_err}", "warn", step.id, step.name)
                    else:
                        raise
                finally:
                    _pop_card_ctx()
                if break_requested:
                    break

            _restore_outer_indices()
            log_fn(
                f"✓ 桌面控件列表循环完成：共处理 {processed} 项" + _summary_tail(),
                "success",
                step.id,
                step.name,
            )
            return {
                "processed": processed,
                "filtered_out": filtered_out,
                "skipped_duplicates": skipped_dupes,
                "failed_items": failed_items,
                "source_mode": source_mode,
            }

        # ---- Mode 2 & 3: Zero-CDP Screen Multi-Target OCR / OpenCV Image List ----
        if source_mode in ("ocr_items", "image_items"):
            query = str(p.get("query") or "").strip()
            template = str(p.get("template") or "").strip()
            if source_mode == "ocr_items" and not query:
                raise ValueError("请填写每张卡片入口按钮上的文字（如「立即沟通」）")
            if source_mode == "image_items" and not template:
                raise ValueError("请框选每张卡片上的特征图标/按钮模板")
            confidence = float(p.get("confidence", 0.82) or 0.82)
            exact = bool(p.get("exact", False))
            ox = int(p.get("offset_x", 0) or 0)
            oy = int(p.get("offset_y", 0) or 0)
            last_hit_xy: Optional[tuple[int, int]] = None
            page_cursor = 0

            def _scan_visual_hits() -> list[dict[str, Any]]:
                if source_mode == "ocr_items":
                    return ctx.vision.find_all_texts(query=query, region=region, window_title=effective_window_title, exact=exact)
                return ctx.vision.find_image(template=template, confidence=confidence, region=region, window_title=effective_window_title, find_all=True) or []

            while processed < cap:
                if handle:
                    handle.check_stop()
                if effective_window_title or raw_window_hwnd:
                    _ensure_target_window(quiet=True)

                # Park cursor cleanly out of hover range before scanning the list!
                _park_mouse_safe(settle_sec=0.12)

                hits = _scan_visual_hits()
                # Smart initial list readiness polling: wait cleanly if outer loop just navigated/searched!
                if not hits and processed == 0 and initial_wait_sec > 0:
                    wait_deadline = time.time() + initial_wait_sec
                    while not hits and time.time() < wait_deadline:
                        if handle:
                            handle.check_stop()
                        ctx.sleep(0.35)
                        hits = _scan_visual_hits()
                    if not hits:
                        log_fn(
                            f"等待 {initial_wait_sec:.1f}s 后仍未扫描到匹配项（{query or template}），本轮子循环结束",
                            "warn",
                            step.id,
                            step.name,
                        )

                picked: Optional[tuple[dict[str, Any], str, str]] = None
                clipped_remaining = False
                eligible: list[tuple[dict[str, Any], str, str]] = []
                for i_h, h in enumerate(hits):
                    if not _is_in_safe_viewport(int(h["cx"]), int(h["cy"])):
                        clipped_remaining = True
                        continue
                    need_fp = dedupe or filter_needs_card_text
                    if need_fp:
                        summary, fp = ctx.vision.card_fingerprint(h["cx"], h["cy"], region=region)
                    else:
                        summary, fp = str(h.get("text") or ""), f"nodup_{h['cx']}_{h['cy']}"
                    ok, _why = eval_filter(
                        filter_spec,
                        {"index": i_h, "text": str(h.get("text") or ""), "card_text": summary},
                        fallback_index=i_h,
                    )
                    if not ok:
                        if fp not in filtered_keys:
                            filtered_keys.add(fp)
                            filtered_out += 1
                        continue
                    if dedupe:
                        if _VE.is_fingerprint_seen(fp, seen_fps):
                            if fp not in dup_counted:
                                dup_counted.add(fp)
                                skipped_dupes += 1
                            continue
                        picked = (h, summary, fp)
                        break
                    eligible.append((h, summary, fp))

                if not dedupe and picked is None:
                    if page_cursor < len(eligible):
                        picked = eligible[page_cursor]
                        page_cursor += 1
                    elif len(eligible) < len(hits):
                        clipped_remaining = True

                if picked is None:
                    if auto_scroll and empty_scrolls < 2:
                        empty_scrolls += 1
                        page_cursor = 0
                        hint = "底部有半截卡片，微调滚屏对齐..." if clipped_remaining else f"当前屏列表已处理完，对齐滚屏加载更多（第 {empty_scrolls}/2 次）..."
                        log_fn(hint, "info", step.id, step.name)
                        moved = _smart_scroll_and_align(last_hit_xy)
                        if not moved:
                            log_fn("已检测到滚动条触底（画面无位移），自动结束循环", "info", step.id, step.name)
                            break
                        continue
                    break

                hit, summary, fp = picked
                empty_scrolls = 0
                seen_fps.add(fp)
                last_hit_xy = (int(hit["cx"]), int(hit["cy"]))
                ctx.vars["loop_index"] = processed
                ctx.vars["card_index"] = processed + 1
                ctx.vars[item_var] = summary or str(hit.get("text") or "")
                ctx.vars["item_index"] = processed + 1
                ctx.vars["item_text"] = str(hit.get("text") or "")
                log_fn(f"▶ 开始处理第 {processed + 1} 张屏幕卡片 ({hit['cx']},{hit['cy']}) {summary[:28]}", "info", step.id, step.name)

                card_reg = _make_card_region(int(hit["cx"]), int(hit["cy"]))
                _push_card_ctx({"x": int(hit["cx"]), "y": int(hit["cy"]), "region": card_reg, "text": summary})
                break_requested = False
                try:
                    if click_before:
                        ctx._input_engine.click(int(hit["cx"]) + ox, int(hit["cy"]) + oy)
                        if after_click_wait_ms > 0:
                            ctx.sleep(after_click_wait_ms / 1000.0)
                    _sync_loop_frame(ctx)
                    _pre_page = getattr(ctx.web, "_page", None)
                    _pre_win = getattr(ctx, "_last_window_title", "")
                    if step.children:
                        with ctx.pool.iteration():
                            self._run_steps_list(step.children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
                    _restore_loop_scope_after_children(ctx, _pre_page, _pre_win)
                    processed += 1
                except _LoopContinueSignal:
                    processed += 1
                except _LoopBreakSignal:
                    processed += 1
                    break_requested = True
                except (StopRequestedError, SkipRemainingError, TakeoverRecordError, ValueError):
                    raise
                except Exception as item_err:
                    if on_item_error == "continue_item":
                        failed_items += 1
                        log_fn(f"⚠ 第 {processed + 1} 张卡片执行失败，已跳过继续下一张：{item_err}", "warn", step.id, step.name)
                    else:
                        raise
                finally:
                    _pop_card_ctx()
                if break_requested:
                    break

            _restore_outer_indices()
            log_fn(
                f"✓ 屏幕列表循环完成：共处理 {processed} 张" + _summary_tail(),
                "success",
                step.id,
                step.name,
            )
            return {
                "processed": processed,
                "filtered_out": filtered_out,
                "skipped_duplicates": skipped_dupes,
                "failed_items": failed_items,
                "source_mode": source_mode,
            }

        # ---- Mode 4: Adaptive Irregular-Card / Two-Point Step List (`grid_step`) ----
        start_x = int(p.get("start_x", 0) or 0)
        start_y = int(p.get("start_y", 0) or 0)
        step_x = int(p.get("step_x", 0) or 0)
        step_y = int(p.get("step_y", 90) or 0)
        per_page = max(1, int(p.get("count", 6) or 6))
        is_vertical_list = abs(step_x) <= 20 and abs(step_y) >= 24
        page_no = 0
        last_xy: tuple[int, int] = (start_x, start_y)

        while processed < cap:
            if handle:
                handle.check_stop()
            if effective_window_title or raw_window_hwnd:
                _ensure_target_window(quiet=True)

            # Park mouse safely before scanning so hover tooltips/menus never interfere!
            _park_mouse_safe(settle_sec=0.12)

            # For vertical lists, auto-cluster real irregular card blocks so uneven card heights NEVER drift!
            candidate_slots: list[dict[str, Any]] = []
            if is_vertical_list:
                try:
                    detected = ctx.vision.detect_irregular_card_slots(
                        start_x=start_x,
                        start_y=start_y,
                        approx_step_y=abs(step_y),
                        region=region,
                        window_title=effective_window_title,
                    )
                    if len(detected) >= 2:
                        candidate_slots = detected
                except Exception:
                    candidate_slots = []

            if not candidate_slots:
                # Fallback to regular grid slots (for purely graphical / horizontal grids)
                for slot_i in range(per_page):
                    tx = start_x + step_x * slot_i
                    ty = start_y + step_y * slot_i
                    if region and region.get("width", 0) > 0 and region.get("height", 0) > 0:
                        if not (
                            region["left"] <= tx <= region["left"] + region["width"]
                            and region["top"] <= ty <= region["top"] + region["height"]
                        ):
                            break
                    candidate_slots.append({"cx": tx, "cy": ty, "text": ""})

            picked_slot: Optional[tuple[int, int, str, str, Optional[int], Optional[int]]] = None
            for i_s, sl in enumerate(candidate_slots):
                tx, ty = int(sl["cx"]), int(sl["cy"])
                if not _is_in_safe_viewport(tx, ty):
                    continue
                if dedupe:
                    summary, fp = ctx.vision.card_fingerprint(tx, ty, region=region)
                    if not summary and sl.get("text"):
                        summary = str(sl["text"])[:120]
                        fp = summary[:90].lower()
                else:
                    summary = str(sl.get("text") or "")
                    fp = f"grid_{page_no}_{tx}_{ty}"
                ok, _why = eval_filter(
                    filter_spec,
                    {"index": i_s, "text": str(sl.get("text") or ""), "card_text": summary},
                    fallback_index=i_s,
                )
                if not ok:
                    if fp not in filtered_keys:
                        filtered_keys.add(fp)
                        filtered_out += 1
                    continue
                if dedupe:
                    if _VE.is_fingerprint_seen(fp, seen_fps):
                        if fp not in dup_counted:
                            dup_counted.add(fp)
                            skipped_dupes += 1
                        continue
                picked_slot = (tx, ty, summary, fp, sl.get("top"), sl.get("bottom"))
                break

            if picked_slot is None:
                page_no += 1
                if not auto_scroll or processed >= cap:
                    break
                empty_scrolls += 1
                if empty_scrolls > 2:
                    break
                log_fn(f"当前屏卡片已处理完，对齐滚屏加载后续卡片（第 {empty_scrolls}/2 次）...", "info", step.id, step.name)
                moved = _smart_scroll_and_align(last_xy)
                if not moved:
                    log_fn("已检测到滚动条触底（画面无位移），自动结束循环", "info", step.id, step.name)
                    break
                continue

            tx, ty, summary, fp, sl_top, sl_bot = picked_slot
            empty_scrolls = 0
            seen_fps.add(fp)
            last_xy = (tx, ty)
            ctx.vars["loop_index"] = processed
            ctx.vars["card_index"] = processed + 1
            ctx.vars[item_var] = summary
            ctx.vars["item_index"] = processed + 1
            log_fn(f"▶ 智能定位处理第 {processed + 1} 张卡片 ({tx},{ty}) {summary[:26]}", "info", step.id, step.name)
            card_reg = _make_card_region(tx, ty, slot_top=sl_top, slot_bot=sl_bot)
            _push_card_ctx({"x": tx, "y": ty, "region": card_reg, "text": summary})
            break_requested = False
            try:
                if click_before:
                    ctx._input_engine.click(tx, ty)
                    if after_click_wait_ms > 0:
                        ctx.sleep(after_click_wait_ms / 1000.0)
                _sync_loop_frame(ctx)
                _pre_page = getattr(ctx.web, "_page", None)
                _pre_win = getattr(ctx, "_last_window_title", "")
                if step.children:
                    with ctx.pool.iteration():
                        self._run_steps_list(step.children, ctx, settings, handle, log_fn, depth + 1, workflow_id=workflow_id)
                _restore_loop_scope_after_children(ctx, _pre_page, _pre_win)
                processed += 1
            except _LoopContinueSignal:
                processed += 1
            except _LoopBreakSignal:
                processed += 1
                break_requested = True
            except (StopRequestedError, SkipRemainingError, TakeoverRecordError, ValueError):
                raise
            except Exception as item_err:
                if on_item_error == "continue_item":
                    failed_items += 1
                    log_fn(f"⚠ 第 {processed + 1} 张卡片异常已跳过：{item_err}", "warn", step.id, step.name)
                else:
                    raise
            finally:
                _pop_card_ctx()
            if break_requested:
                break

        _restore_outer_indices()
        log_fn(
            f"✓ 自适应卡片循环完成：共处理 {processed} 张" + _summary_tail(),
            "success",
            step.id,
            step.name,
        )
        return {
            "processed": processed,
            "filtered_out": filtered_out,
            "skipped_duplicates": skipped_dupes,
            "failed_items": failed_items,
            "source_mode": source_mode,
        }

    def _wait_click_target_ready(
        self,
        patch_path: str,
        tx: int,
        ty: int,
        ctx: ExecutionContext,
        log_fn: Callable[..., None],
        step: WorkflowStep,
    ) -> None:
        """
        Zero-overhead pre-click readiness check (<8ms when already loaded):
        - If the recorded visual anchor at (tx, ty) is already visible (max_val >= 0.78), returns IMMEDIATELY.
        - If NOT visible yet (e.g. Remote Desktop / slow web page still rendering), patiently waits
          up to 7.5s on Remote Desktop (or 2.8s on local apps) until either the visual target appears
          OR the screen settles cleanly after loading!
        """
        try:
            import cv2
            import mss
            import numpy as np_arr

            tpl = cv2.imread(patch_path, cv2.IMREAD_COLOR)
            if tpl is None or tpl.size == 0:
                return
            th, tw = tpl.shape[:2]
            roi = {
                "left": int(tx) - max(96, tw),
                "top": int(ty) - max(72, th),
                "width": max(192, tw * 2),
                "height": max(144, th * 2),
            }
            with mss.mss() as sct:
                shot = sct.grab(roi)
                bgr = np_arr.frombuffer(shot.bgra, dtype=np_arr.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
                if bgr.shape[0] < th or bgr.shape[1] < tw:
                    return
                res = cv2.matchTemplate(bgr, tpl, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(res)
                if max_val >= 0.78:
                    return  # Already visible -> 0ms overhead!

                remote_fg = is_remote_desktop_foreground()
                max_wait_s = 7.5 if remote_fg else 2.8
                t0 = time.perf_counter()
                deadline = t0 + max_wait_s
                log_fn(
                    f"⏳ 检测到目标区域尚未渲染就绪（匹配度 {max_val:.2f}{' · 远程桌面加载中' if remote_fg else ''}），自动等待画面呈现...",
                    "info",
                    step.id,
                    step.name,
                )
                prev_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                stable_hits = 0
                while time.perf_counter() < deadline:
                    ctx.sleep(0.16)
                    shot = sct.grab(roi)
                    bgr = np_arr.frombuffer(shot.bgra, dtype=np_arr.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
                    res = cv2.matchTemplate(bgr, tpl, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, _ = cv2.minMaxLoc(res)
                    if max_val >= 0.78:
                        ms = int((time.perf_counter() - t0) * 1000)
                        log_fn(f"✓ 目标控件已加载就绪 ({ms}ms，匹配度 {max_val:.2f})", "success", step.id, step.name)
                        return
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    # Check both mean diff and blank/solid loading state
                    diff = float(np_arr.mean(cv2.absdiff(gray, prev_gray)))
                    is_blank = float(np_arr.std(gray)) < 8.0
                    prev_gray = gray
                    if diff < 1.0 and not is_blank:
                        stable_hits += 1
                    else:
                        stable_hits = 0
                    # On local non-RD dynamic UIs, don't stall past 1.6s if screen isn't blank/changing
                    if not remote_fg and stable_hits >= 6 and (time.perf_counter() - t0) >= 1.4:
                        return
        except Exception:
            return

    @staticmethod
    def _tile_max_diff(prev_small: Any, cur_small: Any) -> tuple[float, float, float]:
        """Compute (global_mean_diff, max_tile_diff, frame_std) over an 8x6 grid so small spinners ARE detected!"""
        import cv2
        import numpy as np_arr

        absd = cv2.absdiff(cur_small, prev_small)
        mean_d = float(np_arr.mean(absd))
        h, w = absd.shape[:2]
        gh, gw = max(1, h // 6), max(1, w // 8)
        cropped = absd[: gh * 6, : gw * 8].reshape(6, gh, 8, gw)
        tile_means = cropped.mean(axis=(1, 3))
        max_tile = float(tile_means.max())
        std_val = float(np_arr.std(cur_small))
        return mean_d, max_tile, std_val

    def _execute_smart_wait(
        self,
        p: dict[str, Any],
        raw_ms: int,
        next_step: Optional[WorkflowStep],
        ctx: ExecutionContext,
        log_fn: Callable[..., None],
        step: WorkflowStep,
    ) -> dict[str, Any]:
        """
        Remote-Desktop-Aware Adaptive Smart Wait:
        - Eliminates redundant daydreaming when the next UI target is ALREADY ready.
        - Patiently waits through Remote Desktop (向日葵/ToDesk/RDP) loading screens, black frames,
          progressive redraws, and localized loading spinners (via 8x6 tile max-diff + visual anchor matching)!
        """
        t0 = time.perf_counter()
        remote_fg = is_remote_desktop_foreground()
        next_proc = str((next_step.params or {}).get("process_pattern") or "").lower() if next_step else ""
        is_remote = remote_fg or any(rp in next_proc for rp in REMOTE_DESKTOP_PROCESSES)

        floor_ms = max(220 if is_remote else 140, int(p.get("min_ms") or (360 if is_remote else 240)))
        idle_cap_ms = max(floor_ms, int(p.get("idle_cap_ms") or (3200 if is_remote else 1600)))
        max_wait_ms = max(int(raw_ms * (1.6 if is_remote else 1.2)), int(p.get("max_wait_ms") or (14000 if is_remote else 10000)))

        ctx.sleep(floor_ms / 1000.0)

        reason = "settled"
        # 1. Lookahead Strategy A: Next step activates/waits for a window -> fire once window appears (and settles on RD)!
        if next_step and next_step.type in ("window_activate", "window_wait"):
            np = next_step.params or {}
            tp = str(np.get("title_pattern") or "")
            pp = str(np.get("process_pattern") or "")
            if tp or pp:
                deadline = t0 + max_wait_ms / 1000.0
                while time.perf_counter() < deadline:
                    if find_window(title_pattern=tp, process_pattern=pp, allow_studio_host=bool(np.get("allow_studio_host", False))):
                        ctx.sleep(0.45 if is_remote else 0.22)
                        reason = "window_ready"
                        break
                    ctx.sleep(0.14)
                elapsed = int((time.perf_counter() - t0) * 1000)
                saved = max(0, raw_ms - elapsed)
                if saved > 300:
                    log_fn(f"⚡ 智能等待：目标窗口已就绪 ({elapsed}ms，原录 {raw_ms}ms，省时 {saved/1000:.1f}s)", "success", step.id, step.name)
                return {"slept_ms": elapsed, "smart": True, "reason": reason, "saved_ms": saved}

        # 2. Lookahead Strategy B: Next click step has a visual ready_patch -> match local ROI + respect Remote Desktop loading!
        if next_step and next_step.type == "mouse_click":
            np = next_step.params or {}
            patch_file = np.get("ready_patch")
            tx = np.get("x")
            ty = np.get("y")
            if patch_file and tx is not None and ty is not None and (THUMBNAILS_DIR / str(patch_file)).is_file():
                try:
                    import cv2
                    import mss
                    import numpy as np_arr

                    tpl = cv2.imread(str(THUMBNAILS_DIR / str(patch_file)), cv2.IMREAD_COLOR)
                    if tpl is not None and tpl.size > 0:
                        th, tw = tpl.shape[:2]
                        roi = {
                            "left": int(tx) - max(96, tw),
                            "top": int(ty) - max(72, th),
                            "width": max(192, tw * 2),
                            "height": max(144, th * 2),
                        }
                        deadline = t0 + max_wait_ms / 1000.0
                        # For Remote Desktop, NEVER give up before recorded raw_ms if the target anchor hasn't rendered yet!
                        fallback_min_ms = max(idle_cap_ms, min(raw_ms, 8000)) if is_remote else idle_cap_ms
                        prev_gray = None
                        stable_hits = 0
                        with mss.mss() as sct:
                            while time.perf_counter() < deadline:
                                shot = sct.grab(roi)
                                bgr = np_arr.frombuffer(shot.bgra, dtype=np_arr.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
                                res = cv2.matchTemplate(bgr, tpl, cv2.TM_CCOEFF_NORMED)
                                _, max_val, _, _ = cv2.minMaxLoc(res)
                                if max_val >= 0.80:
                                    reason = f"visual_anchor_ready({max_val:.2f})"
                                    break
                                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                                is_blank = float(np_arr.std(gray)) < 8.5
                                if prev_gray is not None:
                                    mad = float(np_arr.mean(cv2.absdiff(gray, prev_gray)))
                                    if mad < 1.0 and not is_blank:
                                        stable_hits += 1
                                    else:
                                        stable_hits = 0
                                prev_gray = gray
                                elapsed_now = (time.perf_counter() - t0) * 1000
                                if stable_hits >= (6 if is_remote else 4) and elapsed_now >= fallback_min_ms:
                                    reason = "roi_stable_cap"
                                    break
                                ctx.sleep(0.16)
                        elapsed = int((time.perf_counter() - t0) * 1000)
                        saved = max(0, raw_ms - elapsed)
                        if saved > 300:
                            log_fn(f"⚡ 智能等待：目标控件已就绪 ({elapsed}ms，原录 {raw_ms}ms，省时 {saved/1000:.1f}s)", "success", step.id, step.name)
                        return {"slept_ms": elapsed, "smart": True, "reason": reason, "saved_ms": saved}
                except Exception:
                    pass

        # 3. General Strategy C: Tile-level (8x6) frame stability + blank-screen guard (catches RD loading & spinners!)
        try:
            import cv2
            import mss
            import numpy as np_arr

            deadline = t0 + max_wait_ms / 1000.0
            # On Remote Desktop without visual anchor, honor at least min(raw_ms, 2400ms) so static loading splash doesn't fool us
            rd_min_ms = min(raw_ms, 2400) if is_remote else floor_ms
            prev_small = None
            stable_frames = 0
            needed_stable = 4 if is_remote else 3
            with mss.mss() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                while time.perf_counter() < deadline:
                    shot = sct.grab(mon)
                    arr = np_arr.frombuffer(shot.bgra, dtype=np_arr.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
                    small = cv2.resize(cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY), (240, 144))
                    if prev_small is not None:
                        mean_d, max_tile, std_val = self._tile_max_diff(prev_small, small)
                        is_loading_blank = std_val < 9.0
                        # Both whole-screen mean AND every 8x6 tile must be calm (catches small loading spinners!)
                        if mean_d <= 1.2 and max_tile <= 4.0 and not is_loading_blank:
                            stable_frames += 1
                            if stable_frames >= needed_stable and (time.perf_counter() - t0) * 1000 >= rd_min_ms:
                                reason = "screen_tiles_stable"
                                break
                        else:
                            stable_frames = 0
                    prev_small = small
                    ctx.sleep(0.20)
        except Exception:
            rem = max(0, min(raw_ms, idle_cap_ms) - int((time.perf_counter() - t0) * 1000))
            if rem > 0:
                ctx.sleep(rem / 1000.0)
            reason = "idle_cap_fallback"

        elapsed = int((time.perf_counter() - t0) * 1000)
        saved = max(0, raw_ms - elapsed)
        if saved > 300:
            log_fn(f"⚡ 智能等待：画面已稳定就绪 ({elapsed}ms，原录 {raw_ms}ms，省时 {saved/1000:.1f}s)", "success", step.id, step.name)
        return {"slept_ms": elapsed, "smart": True, "reason": reason, "saved_ms": saved}


runner = WorkflowRunner()
