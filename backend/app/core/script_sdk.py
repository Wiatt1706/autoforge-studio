from __future__ import annotations
import json
import os
import subprocess
import time
from typing import Any, Callable, Optional
import httpx

from app.core.ai_bridge import AIBridge
from app.core.approval_engine import approval_manager
from app.core.input_engine import InputEngine, get_clipboard_text, set_clipboard_text, get_cursor_pos
from app.core.vision_engine import VisionEngine, capture_to_file
from app.core.web_engine import WebSession
from app.core.window_engine import (
    UIAEngine,
    activate_window,
    find_window,
    list_windows,
    resolve_coords,
    wait_window,
)
from app.database import db
from app.models import WorkflowStep


class _MouseFacade:
    def __init__(self, inp: InputEngine) -> None:
        self._inp = inp

    def pos(self) -> tuple[int, int]:
        return get_cursor_pos()

    def move(self, x: int, y: int, human_like: Optional[bool] = None, speed: Optional[float] = None) -> tuple[int, int]:
        return self._inp.move_to(x, y, human_like=human_like, speed=speed)

    def click(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        button: str = "left",
        clicks: int = 1,
        window_title: str = "",
        relative: bool = False,
        jitter_px: int = 0,
    ) -> tuple[int, int]:
        if x is not None and y is not None and relative and window_title:
            x, y = resolve_coords(x, y, window_title=window_title, relative_to_window=True)
        return self._inp.click(x, y, button=button, clicks=clicks, jitter_px=jitter_px)

    def double_click(self, x: Optional[int] = None, y: Optional[int] = None) -> tuple[int, int]:
        return self._inp.click(x, y, button="left", clicks=2)

    def right_click(self, x: Optional[int] = None, y: Optional[int] = None) -> tuple[int, int]:
        return self._inp.click(x, y, button="right", clicks=1)

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left", duration: float = 0.45) -> None:
        self._inp.drag(x1, y1, x2, y2, button=button, duration_sec=duration)

    def scroll(self, clicks: int = -3, x: Optional[int] = None, y: Optional[int] = None, horizontal: bool = False) -> None:
        self._inp.scroll(clicks=clicks, x=x, y=y, horizontal=horizontal)


class _KeyboardFacade:
    def __init__(self, inp: InputEngine) -> None:
        self._inp = inp

    def press(self, key: str, count: int = 1, hold_ms: int = 0) -> None:
        self._inp.key_press(key, count=count, hold_ms=hold_ms)

    def hotkey(self, keys: str | list[str]) -> None:
        self._inp.hotkey(keys)

    def down(self, key: str) -> None:
        self._inp.key_down(key)

    def up(self, key: str) -> None:
        self._inp.key_up(key)


class _InputFacade:
    def __init__(self, inp: InputEngine) -> None:
        self._inp = inp

    def type(
        self,
        text: str,
        mode: str = "unicode",
        x: Optional[int] = None,
        y: Optional[int] = None,
        clear_before: bool = False,
        press_enter: bool = False,
        char_delay_ms: int = 20,
    ) -> None:
        self._inp.smart_input(
            text=str(text),
            mode=mode,
            click_x=x,
            click_y=y,
            clear_before=clear_before,
            press_enter=press_enter,
            char_delay_ms=char_delay_ms,
        )

    def paste(self, text: str, restore_clipboard: bool = True) -> None:
        self._inp.paste_text(str(text), restore_clipboard=restore_clipboard)

    def get_clipboard(self) -> str:
        return get_clipboard_text()

    def set_clipboard(self, text: str) -> bool:
        return set_clipboard_text(str(text))


class _WindowFacade:
    def list_windows(self) -> list[dict[str, Any]]:
        return list_windows()

    def find(self, title: str = "", process: str = "") -> Optional[dict[str, Any]]:
        return find_window(title_pattern=title, process_pattern=process)

    def activate(self, title: str = "", process: str = "", timeout: float = 5.0, maximize: bool = False) -> dict[str, Any]:
        return activate_window(title_pattern=title, process_pattern=process, timeout_sec=timeout, maximize=maximize)

    def wait(self, title: str = "", process: str = "", state: str = "appear", timeout: float = 15.0) -> Optional[dict[str, Any]]:
        return wait_window(title_pattern=title, process_pattern=process, state=state, timeout_sec=timeout)

    def launch(self, target: str, args: str = "") -> int:
        cmd = f'"{target}" {args}'.strip() if " " in target and not target.startswith('"') else f"{target} {args}".strip()
        proc = subprocess.Popen(cmd, shell=True)
        return proc.pid


class _OCRFacade:
    def __init__(self, vision: VisionEngine) -> None:
        self._v = vision

    def scan_screen(self, region: Optional[dict[str, int]] = None, window_title: str = "", min_conf: float = 0.45) -> list[dict[str, Any]]:
        return self._v.scan_ocr(region=region, window_title=window_title, min_confidence=min_conf)

    def read(self, region: Optional[dict[str, int]] = None, window_title: str = "") -> str:
        return self._v.read_text(region=region, window_title=window_title)

    def find(self, text: str, timeout: float = 6.0, region: Optional[dict[str, int]] = None, window_title: str = "", exact: bool = False, regex: bool = False) -> Optional[dict[str, Any]]:
        return self._v.find_text(query=text, timeout_sec=timeout, region=region, window_title=window_title, exact=exact, use_regex=regex)

    def click_text(self, text: str, timeout: float = 8.0, region: Optional[dict[str, int]] = None, window_title: str = "", exact: bool = False, offset_x: int = 0, offset_y: int = 0) -> dict[str, Any]:
        return self._v.click_text(query=text, timeout_sec=timeout, region=region, window_title=window_title, exact=exact, offset_x=offset_x, offset_y=offset_y)


class _HTTPFacade:
    def request(
        self,
        method: str,
        url: str,
        headers: Optional[dict[str, str]] = None,
        params: Optional[dict[str, Any]] = None,
        json_body: Any = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method.upper(), url, headers=headers, params=params, json=json_body)
            try:
                body: Any = resp.json()
            except Exception:
                body = resp.text
            return {"status": resp.status_code, "ok": resp.is_success, "data": body, "headers": dict(resp.headers)}

    def get(self, url: str, **kwargs: Any) -> dict[str, Any]:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, json_body: Any = None, **kwargs: Any) -> dict[str, Any]:
        return self.request("POST", url, json_body=json_body, **kwargs)


class _PoolFacade:
    """Consumable / Cycle Data Pool API for scripts (`ctx.pool.pop('accounts')`)."""

    def __init__(self, run_id: str) -> None:
        self._run_id = run_id

    def pop(self, pool_name: str, default: Any = None) -> Any:
        res = db.pop_pool_item(pool_name, run_id=self._run_id)
        return res["value"] if res else default

    def push(self, pool_name: str, item: Any) -> dict[str, Any]:
        items = item if isinstance(item, list) else [item]
        return db.push_pool_items(pool_name, items)

    def remaining(self, pool_name: str) -> int:
        p = db.get_pool(pool_name, include_items=False)
        return int(p["available_count"]) if p else 0


class _ApprovalFacade:
    """Human-in-the-loop Mobile/Desktop approval & captcha helper (`ctx.approval.request(...)`)."""

    def __init__(self, run_id: str, workflow_id: str, workflow_name: str, web_session: WebSession, stop_checker: Callable[[], None]) -> None:
        self._run_id = run_id
        self._workflow_id = workflow_id
        self._workflow_name = workflow_name
        self._web = web_session
        self._stop_checker = stop_checker

    def request(
        self,
        title: str,
        prompt: str = "",
        approval_type: str = "text_input",
        capture_mode: str = "full_screen",
        window_title: str = "",
        web_selector: str = "",
        region: Optional[dict[str, int]] = None,
        options: Optional[list[str]] = None,
        timeout_sec: int = 300,
    ) -> dict[str, Any]:
        return approval_manager.request_approval(
            run_id=self._run_id,
            workflow_id=self._workflow_id,
            workflow_name=self._workflow_name,
            title=title,
            prompt=prompt,
            approval_type=approval_type,
            options=options,
            capture_mode=capture_mode,
            window_title=window_title,
            region=region,
            web_selector=web_selector,
            web_session=self._web,
            timeout_sec=timeout_sec,
            stop_checker=self._stop_checker,
        )


class ExecutionContext:
    """The unified `ctx` SDK injected into all Python dynamic scripts and embedded code steps."""

    def __init__(
        self,
        run_id: str,
        variables: dict[str, Any],
        secrets_map: dict[str, str],
        input_engine: InputEngine,
        vision_engine: VisionEngine,
        uia_engine: UIAEngine,
        web_session: WebSession,
        ai_bridge: AIBridge,
        log_fn: Callable[[str, str], None],
        stop_checker: Callable[[], None],
        call_workflow_fn: Optional[Callable[[str, dict[str, Any]], dict[str, Any]]] = None,
        workflow_id: str = "",
        workflow_name: str = "",
    ) -> None:
        self.run_id = run_id
        self.vars = variables
        self.secrets = secrets_map
        self.env = dict(os.environ)

        self._input_engine = input_engine
        self.mouse = _MouseFacade(input_engine)
        self.keyboard = _KeyboardFacade(input_engine)
        self.input = _InputFacade(input_engine)
        self.window = _WindowFacade()
        self.uia = uia_engine
        self.vision = vision_engine
        self.ocr = _OCRFacade(vision_engine)
        self.web = web_session
        self.ai = ai_bridge
        self.http = _HTTPFacade()
        self.pool = _PoolFacade(run_id)
        self.approval = _ApprovalFacade(run_id, workflow_id, workflow_name, web_session, stop_checker)

        self._log_fn = log_fn
        self._stop_checker = stop_checker
        self._call_workflow_fn = call_workflow_fn

    def log(self, message: Any, level: str = "info") -> None:
        self._log_fn(str(message), level)

    def check_stop(self) -> None:
        self._stop_checker()

    def sleep(self, seconds: float) -> None:
        end = time.perf_counter() + max(0.0, float(seconds))
        while True:
            self._stop_checker()
            rem = end - time.perf_counter()
            if rem <= 0:
                break
            time.sleep(min(0.05, rem))

    def screenshot(self, filename: Optional[str] = None, region: Optional[dict[str, int]] = None, window_title: str = "") -> dict[str, Any]:
        return capture_to_file(filename=filename, region=region, window_title=window_title)

    def call_workflow(self, workflow_id: str, variables: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        if not self._call_workflow_fn:
            raise RuntimeError("当前上下文不支持调用子流程")
        return self._call_workflow_fn(workflow_id, variables or {})


def steps_to_python(steps: list[WorkflowStep], indent: int = 0) -> str:
    """Convert visual preset steps into clean, editable AutoForge Python dynamic script code!"""
    pad = " " * indent
    lines: list[str] = []
    if indent == 0:
        lines.append("# 由 AutoForge Studio 预设步骤自动生成的动态 Python 脚本")
        lines.append("# 可自由添加循环、条件、消费数据池与手机审批逻辑\n")

    for s in steps:
        if not s.enabled:
            lines.append(f"{pad}# [已禁用] {s.name}")
            continue
        p = s.params
        t = s.type
        if s.delay_before_ms > 0:
            lines.append(f"{pad}ctx.sleep({s.delay_before_ms / 1000.0})")
        lines.append(f"{pad}# --- {s.name} ({t}) ---")

        if t == "mouse_click":
            if p.get("relative_to_window") and p.get("window_title"):
                lines.append(
                    f"{pad}ctx.mouse.click({p.get('rel_x', 0)}, {p.get('rel_y', 0)}, button={p.get('button', 'left')!r}, clicks={p.get('clicks', 1)}, window_title={p.get('window_title', '')!r}, relative=True)"
                )
            else:
                lines.append(
                    f"{pad}ctx.mouse.click({p.get('x', 0)}, {p.get('y', 0)}, button={p.get('button', 'left')!r}, clicks={p.get('clicks', 1)})"
                )
        elif t == "mouse_move":
            lines.append(f"{pad}ctx.mouse.move({p.get('x', 0)}, {p.get('y', 0)})")
        elif t == "mouse_drag":
            lines.append(
                f"{pad}ctx.mouse.drag({p.get('x1', 0)}, {p.get('y1', 0)}, {p.get('x2', 0)}, {p.get('y2', 0)}, button={p.get('button', 'left')!r}, duration={p.get('duration_sec', 0.45)})"
            )
        elif t == "mouse_scroll":
            lines.append(f"{pad}ctx.mouse.scroll({p.get('clicks', -3)}, x={p.get('x')!r}, y={p.get('y')!r})")
        elif t == "key_press":
            lines.append(f"{pad}ctx.keyboard.press({p.get('key', 'enter')!r}, count={p.get('count', 1)})")
        elif t == "hotkey":
            lines.append(f"{pad}ctx.keyboard.hotkey({p.get('keys', 'ctrl+c')!r})")
        elif t == "text_input":
            lines.append(
                f"{pad}ctx.input.type({p.get('text', '')!r}, mode={p.get('mode', 'unicode')!r}, clear_before={bool(p.get('clear_before', False))}, press_enter={bool(p.get('press_enter', False))}, char_delay_ms={int(p.get('char_delay_ms', 20))})"
            )
        elif t == "window_activate":
            lines.append(
                f"{pad}ctx.window.activate(title={p.get('title_pattern', '')!r}, process={p.get('process_pattern', '')!r}, timeout={p.get('timeout_sec', 5)}, maximize={bool(p.get('maximize', False))})"
            )
        elif t == "app_launch":
            lines.append(f"{pad}ctx.window.launch({p.get('target', '')!r}, {p.get('args', '')!r})")
        elif t == "uia_click":
            lines.append(
                f"{pad}ctx.uia.click_control(window_title={p.get('window_title', '')!r}, control_name={p.get('control_name', '')!r}, automation_id={p.get('automation_id', '')!r}, control_type={p.get('control_type', '')!r})"
            )
        elif t == "uia_set_text":
            lines.append(
                f"{pad}ctx.uia.set_text({p.get('text', '')!r}, window_title={p.get('window_title', '')!r}, control_name={p.get('control_name', '')!r}, automation_id={p.get('automation_id', '')!r})"
            )
        elif t == "image_click":
            lines.append(
                f"{pad}ctx.vision.click_image({p.get('template', '')!r}, timeout_sec={p.get('timeout_sec', 8)}, confidence={p.get('confidence', 0.82)})"
            )
        elif t == "ocr_click":
            lines.append(
                f"{pad}ctx.ocr.click_text({p.get('query', '')!r}, timeout={p.get('timeout_sec', 8)}, exact={bool(p.get('exact', False))})"
            )
        elif t == "ocr_read":
            var_name = p.get("save_to", "ocr_text")
            lines.append(f"{pad}ctx.vars[{var_name!r}] = ctx.ocr.read(window_title={p.get('window_title', '')!r})")
        elif t == "web_connect":
            lines.append(
                f"{pad}ctx.web.connect(mode={p.get('mode', 'cdp')!r}, cdp_url={p.get('cdp_url', 'http://127.0.0.1:9222')!r}, channel={p.get('channel', 'chrome')!r}, headless={bool(p.get('headless', False))})"
            )
        elif t == "web_goto":
            lines.append(f"{pad}ctx.web.goto({p.get('url', '')!r})")
        elif t == "web_click":
            lines.append(f"{pad}ctx.web.click({p.get('selector', '')!r})")
        elif t == "web_input":
            lines.append(
                f"{pad}ctx.web.input_text({p.get('selector', '')!r}, {p.get('text', '')!r}, input_mode={p.get('input_mode', 'fill')!r}, clear_before={bool(p.get('clear_before', True))}, press_enter={bool(p.get('press_enter', False))})"
            )
        elif t == "web_wait":
            lines.append(f"{pad}ctx.web.wait_for({p.get('selector', '')!r}, state={p.get('state', 'visible')!r}, timeout_ms={int(p.get('timeout_ms', 15000))})")
        elif t == "web_extract":
            var_name = p.get("save_to", "extracted")
            lines.append(f"{pad}ctx.vars[{var_name!r}] = ctx.web.extract({p.get('selector', '')!r}, extract_type={p.get('extract_type', 'inner_text')!r})")
        elif t == "web_eval_js":
            var_name = p.get("save_to", "js_result")
            lines.append(f"{pad}ctx.vars[{var_name!r}] = ctx.web.eval_js({p.get('script', '')!r})")
        elif t == "human_approval":
            var_name = p.get("save_to", "approval_text")
            lines.append(
                f"{pad}_apr = ctx.approval.request(title={p.get('title', '请人工处理')!r}, prompt={p.get('prompt', '')!r}, approval_type={p.get('approval_type', 'text_input')!r}, capture_mode={p.get('capture_mode', 'full_screen')!r}, web_selector={p.get('web_selector', '')!r})\n"
                f"{pad}ctx.vars[{var_name!r}] = _apr.get('text', '')"
            )
        elif t == "pool_pop":
            var_name = p.get("save_to", "pool_item")
            lines.append(f"{pad}ctx.vars[{var_name!r}] = ctx.pool.pop({p.get('pool_name', '')!r})")
        elif t == "pool_push":
            lines.append(f"{pad}ctx.pool.push({p.get('pool_name', '')!r}, {p.get('value', '')!r})")
        elif t == "wait":
            ms = int(p.get("ms", 1000))
            lines.append(f"{pad}ctx.sleep({ms / 1000.0})")
        elif t == "set_var":
            lines.append(f"{pad}ctx.vars[{p.get('key', 'my_var')!r}] = {p.get('value', '')!r}")
        elif t == "log_message":
            lines.append(f"{pad}ctx.log({p.get('message', '')!r})")
        elif t == "python_script":
            for code_ln in str(p.get("code", "")).splitlines():
                lines.append(f"{pad}{code_ln}")
        elif t == "ai_ask":
            var_name = p.get("save_to", "ai_reply")
            lines.append(f"{pad}ctx.vars[{var_name!r}] = ctx.ai.ask({p.get('prompt', '')!r}, expect_json={bool(p.get('expect_json', False))})")
        elif t == "loop":
            times = int(p.get("times", 3))
            lines.append(f"{pad}for _i in range({times}):")
            lines.append(f"{pad}    ctx.vars['loop_index'] = _i")
            if s.children:
                lines.append(steps_to_python(s.children, indent=indent + 4))
            else:
                lines.append(f"{pad}    pass")
        elif t == "condition_if":
            expr = p.get("expression", "True")
            lines.append(f"{pad}if {expr}:")
            lines.append(steps_to_python(s.children, indent=indent + 4) if s.children else f"{pad}    pass")
            if s.else_children:
                lines.append(f"{pad}else:")
                lines.append(steps_to_python(s.else_children, indent=indent + 4))
        else:
            lines.append(f"{pad}ctx.log('执行步骤 {s.name}: ' + {json.dumps(p, ensure_ascii=False)!r})")

    return "\n".join(lines)
