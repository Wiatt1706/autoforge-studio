from __future__ import annotations
import itertools
import os
import random
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Callable, Optional
import httpx

from app.config import BROWSER_PROFILE_DIR, DATA_DIR
from app.core.input_engine import set_clipboard_text, get_clipboard_text
from app.core.web_lists import LIST_HIGHLIGHT_JS, LIST_PICKER_JS, _LIST_SCAN_JS
from app.core.web_pickers import PICKER_JS, SIMILAR_PICKER_JS
from app.core.stealth import (
    STEALTH_INIT_JS,
    VERIFY_SELECTOR_JS,
    apply_stealth,
    detection_report,
    human_click,
    normalize_human_level,
    normalize_stealth_level,
    point_in_box,
    probe_element,
    profile_for,
    stealth_launch_args,
)

# 每次列表扫描的唯一前缀序号：嵌套循环在同一毫秒内连续扫描时，避免 uid 撞号导致点错元素
_UID_SEQ = itertools.count()

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser_exe(channel: str = "chrome") -> Optional[str]:
    candidates = EDGE_CANDIDATES if channel == "msedge" else CHROME_CANDIDATES
    for p in candidates:
        if Path(p).is_file():
            return p
    return None


def resolve_available_browser(preferred: str = "chrome") -> tuple[str, Optional[str]]:
    """Returns (channel, exe_path), automatically falling back to Windows built-in Edge if Chrome is absent."""
    pref = "msedge" if preferred == "msedge" else "chrome"
    exe = find_browser_exe(pref)
    if exe:
        return pref, exe
    fallback = "chrome" if pref == "msedge" else "msedge"
    exe_fb = find_browser_exe(fallback)
    if exe_fb:
        return fallback, exe_fb
    return pref, None


def check_cdp_status(cdp_url: str = "http://127.0.0.1:9222") -> dict[str, Any]:
    url = cdp_url.rstrip("/")
    try:
        with httpx.Client(timeout=2.0, trust_env=False) as client:
            ver = client.get(f"{url}/json/version").json()
            pages = client.get(f"{url}/json/list").json()
            tab_list = [
                {"id": p.get("id", ""), "title": p.get("title", ""), "url": p.get("url", ""), "type": p.get("type", "")}
                for p in pages
                if p.get("type") == "page"
            ]
            return {
                "connected": True,
                "cdp_url": url,
                "browser": ver.get("Browser", ""),
                "tabs": tab_list,
            }
    except Exception as e:
        return {"connected": False, "cdp_url": url, "error": str(e), "tabs": []}


def launch_browser_with_cdp(
    channel: str = "chrome",
    port: int = 9222,
    use_dedicated_profile: bool = True,
    start_url: str = "https://cn.bing.com",
    fullscreen: bool = False,
) -> dict[str, Any]:
    resolved_channel, exe = resolve_available_browser(channel)
    if not exe:
        raise RuntimeError("未在本机找到 Chrome 或 Microsoft Edge 浏览器，请先安装其中任意一款浏览器。")
    args = [exe, f"--remote-debugging-port={port}", "--no-first-run", "--no-default-browser-check"]
    if fullscreen:
        args.append("--start-fullscreen")
    if use_dedicated_profile:
        prof = DATA_DIR / f"cdp_profile_{resolved_channel}_{port}"
        prof.mkdir(parents=True, exist_ok=True)
        args.append(f"--user-data-dir={prof}")
    if start_url:
        args.append(start_url)
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Poll briefly until CDP port responds
    cdp_url = f"http://127.0.0.1:{port}"
    for _ in range(25):
        st = check_cdp_status(cdp_url)
        if st["connected"]:
            return st
        time.sleep(0.25)
    return check_cdp_status(cdp_url)


class WebAccessRestricted(RuntimeError):
    """An explicit refusal must not be retried by a step or an enclosing loop."""

    def __init__(self, status: int | str) -> None:
        if isinstance(status, int):
            detail = "请求过于频繁" if status == 429 else "访问被拒绝"
            status = f"HTTP {status} {detail}"
        super().__init__(f"{status}，已停止本次运行。请人工检查访问权限和平台限额。")


class WebSession:
    """Dual-mode Playwright browser controller: CDP real-browser hijack + persistent isolated browser."""

    def __init__(
        self,
        default_mode: str = "cdp",
        default_cdp_url: str = "http://127.0.0.1:9222",
        default_channel: str = "chrome",
        default_headless: bool = False,
        stop_checker: Optional[Callable[[], None]] = None,
        human_level: Optional[str] = None,
        stealth_level: Optional[str] = None,
        human_like: bool = True,
        mouse_speed: float = 1.0,
    ) -> None:
        self.default_mode = default_mode
        self.default_cdp_url = default_cdp_url
        self.default_channel = default_channel
        self.default_headless = default_headless
        self.stop_checker = stop_checker
        self.human_level = normalize_human_level(human_level, human_like, mouse_speed)
        self.stealth_level = normalize_stealth_level(stealth_level)
        self._cursor: Optional[tuple[float, float]] = None
        self._stealth_bound = False
        self._headless_active = bool(default_headless)
        # 新标签页事件监听：避免每次点击后固定 sleep 250ms 猜有没有弹新页
        self._page_events: list[Any] = []
        self._followed_events = 0

        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._active_mode: Optional[str] = None
        self._connection = {}
        self._connection_key = None
        self._restricted_status: Optional[int] = None
        self._last_action_at: Optional[float] = None
        self._action_count = 0
        self._stop_text = ""

    def wait_for_action_slot(self, interval_ms: int, sleep: Callable[[float], None], *,
                             limit: int = 0, stop_text: str = "") -> None:
        """Count attempts across loops, retries and subflows sharing this session."""
        self._check_stop()
        if limit and self._action_count >= limit:
            raise WebAccessRestricted(f"本次运行已达到网页动作上限（{limit} 次）")
        if interval_ms > 0 and self._last_action_at is not None:
            remaining = self._last_action_at + interval_ms / 1000 - time.monotonic()
            if remaining > 0:
                sleep(remaining)
        self.check_access(flush=True, stop_text=stop_text)
        self._action_count += 1
        self._last_action_at = time.monotonic()

    @property
    def human_profile(self) -> dict[str, Any]:
        profile = dict(profile_for(self.human_level))
        # 无头环境下渲染与输入确认会被浏览器节流，单次 mouse.move 可能上百毫秒；
        # 这里限制轨迹点数，避免每一步点击都被轨迹拖慢（无头本身可被识别，连接时已告警）
        if self._headless_active:
            profile["max_steps"] = min(int(profile.get("max_steps") or 1), 4)
        return profile

    def _check_stop(self) -> None:
        if self.stop_checker:
            self.stop_checker()
        self.check_access()

    def _observe_response(self, response: Any) -> None:
        # Event handlers only latch the refusal. Raise on the workflow thread at
        # the next action boundary. Ignore assets, embeds and unrelated CDP tabs.
        if response.status not in (403, 429) or self._restricted_status:
            return
        try:
            frame = response.request.frame
            if self._page is None or frame != self._page.main_frame:
                return
            kind = response.request.resource_type
            if kind == "document" or (
                kind in ("xhr", "fetch") and urlsplit(response.url)[:2] == urlsplit(self._page.url)[:2]
            ):
                self._restricted_status = response.status
        except Exception:
            # A detached frame or service-worker request has no usable page identity.
            return

    def check_access(self, *, flush: bool = False, stop_text: Optional[str] = None) -> None:
        # Remember the current workflow's phrases for implicit connections and late tabs.
        # Internal stop polls without stop_text only check the latched network response.
        if stop_text is not None:
            self._stop_text = stop_text
        if flush and not self._restricted_status and self._page and not self._page.is_closed():
            # Sync Playwright delivers pending responses on the next protocol call.
            try:
                self._page.wait_for_timeout(0)
            except Exception:
                if not self._page.is_closed() and not self._restricted_status:
                    raise
        if self._restricted_status:
            raise WebAccessRestricted(self._restricted_status)
        if not stop_text or not self._page or self._page.is_closed():
            return
        phrases = [line.strip() for line in stop_text.splitlines()]
        if not any(phrases):
            return
        # Keep page content in the browser. Only a match index crosses the boundary.
        try:
            hit = self._page.evaluate(r"""phrases => {
                const normalize = s => s.replace(/\s+/g, '').toLowerCase()
                const text = normalize(document.body?.innerText || '')
                return phrases.findIndex(p => normalize(p) && text.includes(normalize(p)))
            }""", phrases)
        except Exception as exc:
            raise WebAccessRestricted("无法检查当前页面的停止提示词") from exc
        if self._restricted_status:
            raise WebAccessRestricted(self._restricted_status)
        if hit >= 0:
            raise WebAccessRestricted(f"当前页面命中第 {hit + 1} 条停止提示词")

    def connect(
        self,
        mode: Optional[str] = None,
        cdp_url: Optional[str] = None,
        channel: Optional[str] = None,
        headless: Optional[bool] = None,
        profile_name: str = "default",
        human_level: Optional[str] = None,
        stealth_level: Optional[str] = None,
        window_state: str = "keep",
    ) -> dict[str, Any]:
        self._check_stop()
        if human_level:
            self.human_level = normalize_human_level(human_level)
        if stealth_level:
            self.stealth_level = normalize_stealth_level(stealth_level)
        use_mode = mode or self.default_mode
        use_cdp = cdp_url or self.default_cdp_url
        use_channel = channel or self.default_channel
        use_headless = self.default_headless if headless is None else headless
        self._headless_active = bool(use_headless)

        key = (use_mode, use_cdp) if use_mode == "cdp" else (use_mode, use_channel, profile_name, use_headless)
        if self._page and self._connection_key == key and not self._page.is_closed():
            try:
                title = self._page.title()
            except Exception:
                pass
            else:
                self._set_window_state(window_state)
                if window_state != "keep":
                    self._connection["window_state"] = window_state
                if self.stealth_level != "off":
                    if not self._stealth_bound:
                        self._context.add_init_script(STEALTH_INIT_JS)
                        self._stealth_bound = True
                    apply_stealth(self._page)
                return {
                    "mode": self._active_mode,
                    "url": self._page.url,
                    "title": title,
                    "human_level": self.human_level,
                    "stealth_level": self.stealth_level,
                }

        self.close()
        self._connection = dict(mode=use_mode, cdp_url=use_cdp, channel=use_channel,
                                headless=use_headless, profile_name=profile_name, window_state=window_state)
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        if use_mode == "cdp":
            st = check_cdp_status(use_cdp)
            if not st["connected"]:
                # Smart Auto-CDP: automatically launch Chrome/Edge with CDP debugging port instead of failing!
                try:
                    import urllib.parse
                    parsed = urllib.parse.urlparse(use_cdp)
                    if parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
                        raise ValueError("非本机连接")
                    cdp_port = int(parsed.port or 9222)
                    st = launch_browser_with_cdp(
                        channel=use_channel,
                        port=cdp_port,
                        use_dedicated_profile=True,
                        start_url="about:blank",
                        fullscreen=window_state == "fullscreen",
                    )
                except Exception:
                    st = {"connected": False}
            if st.get("connected"):
                self._browser = self._pw.chromium.connect_over_cdp(use_cdp)
                contexts = self._browser.contexts
                self._context = contexts[0] if contexts else self._browser.new_context()
                pages = self._context.pages
                self._page = pages[-1] if pages else self._context.new_page()
                self._active_mode = "cdp"
                self._headless_active = False
            else:
                # Graceful fallback to persistent Playwright Chrome so workflows NEVER crash on missing CDP!
                use_mode = "persistent"
        if use_mode != "cdp":
            prof_dir = BROWSER_PROFILE_DIR / profile_name
            prof_dir.mkdir(parents=True, exist_ok=True)
            hardening = stealth_launch_args() if self.stealth_level != "off" else {}
            launch_kwargs: dict[str, Any] = {
                "user_data_dir": str(prof_dir),
                "headless": use_headless,
                "no_viewport": not use_headless,
                "args": hardening.get("args") or [
                    "--disable-blink-features=AutomationControlled",
                    "--start-maximized",
                    "--no-first-run",
                ],
                "ignore_default_args": hardening.get("ignore_default_args") or ["--enable-automation"],
            }
            if not use_headless and window_state in ("fullscreen", "normal"):
                args = [arg for arg in launch_kwargs["args"] if arg != "--start-maximized"]
                if window_state == "fullscreen":
                    args.append("--start-fullscreen")
                launch_kwargs["args"] = args
            resolved_channel, resolved_exe = resolve_available_browser(use_channel)
            if resolved_exe:
                launch_kwargs["channel"] = resolved_channel
            self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
            self._active_mode = "persistent"

        # 监听新标签页事件：点击后只在很短的宽限期内等待，不再固定 sleep
        self._connection_key = key
        self._page_events = []
        self._followed_events = 0
        self._context.on("response", self._observe_response)
        try:
            self._context.on("page", lambda pg: self._page_events.append(pg))
        except Exception:
            pass

        # 指纹加固：新文档走 init script（含子框架），当前已打开的文档单独补一次
        # 只注册一次，避免多次 web_connect 反复叠加同一个 init script
        if self.stealth_level != "off":
            if not self._stealth_bound:
                try:
                    self._context.add_init_script(STEALTH_INIT_JS)
                    self._stealth_bound = True
                except Exception:
                    pass
            apply_stealth(self._page)

        try:
            self._page.bring_to_front()
        except Exception:
            pass
        self._set_window_state(window_state)
        warnings: list[str] = []
        if use_headless and self.stealth_level != "off":
            warnings.append("无头模式会被多数风控站点识别（UA/渲染特征），建议改为有头或 CDP 模式")
        if self._active_mode == "persistent" and self.stealth_level == "strict":
            warnings.append("严格档最推荐搭配 CDP 模式（直接驱动本机真实 Chrome）")
        return {
            "mode": self._active_mode,
            "url": self._page.url,
            "title": self._page.title(),
            "human_level": self.human_level,
            "stealth_level": self.stealth_level,
            "warnings": warnings,
        }

    def _set_window_state(self, state: str) -> None:
        if self._headless_active or state == "keep":
            return
        if state not in ("fullscreen", "maximized", "normal"):
            raise ValueError("不支持的浏览器窗口模式")
        session = self._context.new_cdp_session(self._page)
        try:
            current = session.send("Browser.getWindowForTarget")
            old = current["bounds"]["windowState"]
            if old == state:
                return
            def change(value):
                session.send("Browser.setWindowBounds", {
                    "windowId": current["windowId"], "bounds": {"windowState": value},
                })
            if old != "normal" and state != "normal":
                change("normal")
            change(state)
        finally:
            session.detach()

    def _ensure_page(self) -> Any:
        self._check_stop()
        previous = self._page
        if self._page is None:
            self.connect(**self._connection)
        elif self._page.is_closed():
            try:
                pages = [pg for pg in self._context.pages if not pg.is_closed()]
                self._page = pages[-1] if pages else self._context.new_page()
            except Exception:
                self.connect(**self._connection)
        # 迟到的弹窗（点击后浏览器稍晚才创建标签页）：下一次操作时补跟一次
        if len(self._page_events) > self._followed_events:
            latest = self._page_events[-1]
            self._followed_events = len(self._page_events)
            try:
                if latest is not self._page and not latest.is_closed():
                    self._page = latest
                    self._page.bring_to_front()
            except Exception:
                pass
        if self._page is not previous:
            self.check_access(stop_text=self._stop_text)
        return self._page

    @staticmethod
    def _selector_query(sel: str) -> str:
        """XPath 选择器补上引擎前缀，避免被当作 CSS 解析。"""
        return f"xpath={sel}" if sel.startswith(("//", "(//", "/html")) else sel

    def _locator_all(
        self,
        page: Any,
        selector: str,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> Any:
        sel = selector.strip()
        if parent_selector and parent_index is not None:
            psel = parent_selector.strip()
            pbase = page.locator(self._selector_query(psel))
            proot = pbase.nth(int(parent_index))
            return proot.locator(self._selector_query(sel))
        return page.locator(self._selector_query(sel))

    def _locator(
        self,
        page: Any,
        selector: str,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> Any:
        return self._locator_all(
            page, selector, parent_selector=parent_selector, parent_index=parent_index
        ).first

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout_ms: int = 30000,
             window_state: str = "keep") -> dict[str, Any]:
        url = url.strip()
        if not url or url in ("http://", "https://"):
            raise ValueError("请填写目标网址")
        # Playwright dispatches external window-close events on the next protocol call.
        # Drain those events before choosing a tab. Never replay a navigation on timeout.
        if self._page is not None and not self._page.is_closed():
            try:
                self._page.wait_for_timeout(0)
            except Exception:
                if not self._page.is_closed():
                    raise
        if self._page is None and window_state != "keep":
            self.connect(**{**self._connection, "window_state": window_state})
        page = self._ensure_page()
        self._set_window_state(window_state)
        if not url.startswith(("http://", "https://", "file://", "about:", "data:", "chrome://", "edge://")):
            url = "https://" + url
        response = page.goto(url, wait_until=wait_until, timeout=timeout_ms)
        if response and response.status in (403, 429):
            self._restricted_status = response.status
        self.check_access()
        return {"url": page.url, "title": page.title()}

    # 内嵌框架扫描上限：广告/统计类 iframe 经常几十个，全扫一遍纯属浪费协议往返
    MAX_FRAME_SCAN = 10

    def _scopes_for(
        self,
        page: Any,
        selector: str,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> tuple[tuple[Any, str, str], list[tuple[Any, str, str]]]:
        """返回 (主页面作用域, [内嵌框架作用域])；限定卡片时不跨框架。"""
        main = (
            self._locator_all(page, selector, parent_selector=parent_selector, parent_index=parent_index),
            "主页面",
            selector,
        )
        frames: list[tuple[Any, str, str]] = []
        if parent_selector and parent_index is not None:
            return main, frames
        sel = selector.strip()
        try:
            candidates = [f for f in page.frames if f is not page.main_frame and f.parent_frame is not None]
        except Exception:
            return main, frames
        for fr in candidates[: self.MAX_FRAME_SCAN]:
            try:
                frames.append((fr.locator(self._selector_query(sel)), f"框架 {fr.url[:60] or fr.name or '?'}", selector))
            except Exception:
                continue
        return main, frames

    @staticmethod
    def _first_visible(loc: Any) -> Any:
        """一次往返找出第一个「可见且可用」的匹配，避免 .first 命中隐藏副本导致超时。"""
        try:
            idx = loc.evaluate_all(
                """els => els.findIndex(e => {
                    const r = e.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return false;
                    const s = getComputedStyle(e);
                    if (s.visibility === 'hidden' || s.display === 'none' || s.opacity === '0') return false;
                    return e.disabled !== true;
                })"""
            )
        except Exception:
            return None
        try:
            i = int(idx)
        except (TypeError, ValueError):
            return None
        return loc.nth(i) if i >= 0 else None

    def _resolve_target(
        self,
        page: Any,
        selectors: list[str],
        parent_selector: str = "",
        parent_index: Optional[int] = None,
        deadline: float = 0.0,
        last_err_holder: Optional[list[str]] = None,
    ) -> tuple[Any, str, int, str]:
        """按「主选择器 → 候选选择器」+「主页面 → 内嵌框架」顺序解析，主页面命中就不会碰框架。"""
        main_scopes: list[tuple[Any, str, str]] = []
        frame_scopes: list[tuple[Any, str, str]] = []
        for sel in selectors:
            main, frames = self._scopes_for(page, sel, parent_selector, parent_index)
            main_scopes.append(main)
            frame_scopes.extend(frames)
        scopes = main_scopes + frame_scopes

        while True:
            self._check_stop()
            for base, label, sel in scopes:
                try:
                    cnt = base.count()
                except Exception as e:
                    if last_err_holder is not None:
                        last_err_holder.append(f"{label}：{str(e).splitlines()[0][:120]}")
                    continue
                if cnt <= 0:
                    continue
                # 唯一命中时无需再扫一遍可见性（probe 会校验），省一次往返
                if cnt == 1:
                    return base.first, label, cnt, sel
                vis = self._first_visible(base)
                return (vis if vis is not None else base.first), label, cnt, sel
            if time.monotonic() >= deadline:
                return None, "", 0, ""
            time.sleep(0.15)

    def _verify_hit(self, loc: Any, profile: dict[str, Any]) -> dict[str, Any]:
        """点击前的所见即所得校验：可见 + 落点最上层就是它（或它的子元素）。单次往返完成。"""
        m = float(profile.get("margin") or 0.2)
        fx, fy = random.uniform(m, 1 - m), random.uniform(m, 1 - m)
        res = probe_element(loc, fx, fy)
        res["fx"], res["fy"] = fx, fy
        rect = res.get("rect") or {}
        if res.get("ok") or res.get("reason") not in ("not_visible",):
            if res.get("topLevel", True) and rect:
                # 主框架内 getBoundingClientRect 与页面坐标一致，省掉 bounding_box 往返
                res["box"] = {
                    "x": rect.get("x", 0),
                    "y": rect.get("y", 0),
                    "width": rect.get("width", 0),
                    "height": rect.get("height", 0),
                }
            else:
                try:
                    res["box"] = loc.bounding_box(timeout=1500)
                except Exception:
                    res["box"] = None
        return res

    def _hoverthen_recheck(self, loc: Any, profile: dict[str, Any], hit: dict[str, Any]) -> dict[str, Any]:
        """滚动居中 + 悬停后再校验：浮层/吸顶栏/加载遮罩常在这之后消失（含淡出过渡）。"""
        try:
            loc.evaluate(
                "(el) => el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })"
            )
            time.sleep(0.12)
        except Exception:
            pass

        end = time.monotonic() + 0.7
        last = self._verify_hit(loc, profile)
        # 尺寸为 0 的隐藏节点不会因为滚动/悬停变可见，等满 0.7s 只是浪费
        if last.get("reason") == "not_visible":
            time.sleep(0.15)
            return self._verify_hit(loc, profile)
        moved = False
        while not last.get("ok") and time.monotonic() < end:
            box = last.get("box") or hit.get("box")
            if not moved and box:
                try:
                    x, y = point_in_box(box, float(profile.get("margin") or 0.2))
                    self._page.mouse.move(x, y)
                    self._cursor = (x, y)
                    moved = True
                except Exception:
                    pass
            time.sleep(0.2)
            last = self._verify_hit(loc, profile)
        return last

    def click(
        self,
        selector: str,
        button: str = "left",
        clicks: int = 1,
        force: bool = False,
        timeout_ms: int = 10000,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
        selector_candidates: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        sel = str(selector or "").strip()
        if not sel:
            raise RuntimeError("点击网页元素：选择器为空，请先拾取或填写元素选择器")

        candidates: list[str] = []
        for c in selector_candidates or []:
            c = str(c or "").strip()
            if c and c != sel and c not in candidates:
                candidates.append(c)

        page = self._ensure_page()
        try:
            page.bring_to_front()
        except Exception:
            pass

        budget_ms = max(1000, int(timeout_ms))
        deadline = time.monotonic() + budget_ms / 1000.0
        profile = self.human_profile
        errors: list[str] = []

        target, scope_label, matched, used_sel = self._resolve_target(
            page,
            [sel] + candidates,
            parent_selector=parent_selector,
            parent_index=parent_index,
            deadline=deadline,
            last_err_holder=errors,
        )
        if target is None:
            detail = f"；选择器解析错误：{errors[-1]}" if errors else ""
            searched = "主页面与内嵌框架" if not parent_selector else "当前卡片"
            raise RuntimeError(
                f"点击网页元素超时：{budget_ms}ms 内在{searched}未找到匹配元素"
                f"（选择器：{sel}；已尝试 {1 + len(candidates)} 个候选{detail}）"
            )

        # 1) 可见 + 命中校验（所见即所得）
        hit: dict[str, Any] = {"ok": True, "reason": "forced"} if force else self._verify_hit(target, profile)
        healed = False
        if not force and not hit.get("ok"):
            hit = self._hoverthen_recheck(target, profile, hit)
            healed = bool(hit.get("ok"))

        # 不可见（display:none / 尺寸为 0）：任何降级都点不到，直接给出明确错误
        if not force and hit.get("reason") == "not_visible":
            raise RuntimeError(
                f"点击目标不可见：{sel}（元素尺寸为 0 或 display:none）。"
                f"请先触发它的展开/渲染条件，或改用可见的父元素/按钮"
            )

        # 仍被遮挡：严格模式不做「看起来成功、实际没点到」的强制点击，直接给出可操作的错误
        if not force and not hit.get("ok") and self.stealth_level == "strict":
            occluder = hit.get("occluder") or hit.get("reason") or "未知浮层"
            raise RuntimeError(
                f"点击被阻断：目标元素「{sel}」被「{occluder}」遮挡，且严格反检测模式已禁用 DOM 事件兜底。"
                f"请改用更精确的选择器（如目标按钮本身），或在流程设置里把反检测强度调为「均衡」"
            )

        pages_before = len(self._context.pages) if self._context else 0
        events_before = len(self._page_events)
        remaining_ms = max(1500, int((deadline - time.monotonic()) * 1000))
        self.check_access()

        # 2) 优先拟人点击（真实 CDP 输入事件，isTrusted=true）
        method = "click"
        pointer: dict[str, Any] = {}
        if force:
            method = self._click_locator(target, remaining_ms, button=button, clicks=clicks, force=True)
        elif profile.get("enabled") and hit.get("ok") and hit.get("box"):
            try:
                box = hit.get("box") or {}
                point = None
                if box:
                    # 用校验时那个落点去点，保证「校验的点 == 点击的点」
                    point = (
                        float(box.get("x", 0)) + float(box.get("width", 0)) * float(hit.get("fx", 0.5)),
                        float(box.get("y", 0)) + float(box.get("height", 0)) * float(hit.get("fy", 0.5)),
                    )
                pointer = human_click(
                    page, box, profile, button=button, clicks=clicks, start=self._cursor, point=point
                )
                self._cursor = (pointer.get("x"), pointer.get("y"))
                method = "human"
            except Exception as e:
                errors.append(f"拟人点击失败：{str(e)[:120]}")
        if method == "click":
            # 3) 降级链：真实点击 → 强制点击 → DOM 派发（严格反检测下禁用未受信事件）
            # 命中校验失败（元素被浮层盖住）时不做拟人坐标点击，否则会点到上面的浮层
            method = self._click_locator(
                target,
                remaining_ms,
                button=button,
                clicks=clicks,
                force=False,
                allow_dispatch=self.stealth_level != "strict",
                use_human=bool(hit.get("ok") and not pointer),
                pre_scrolled=bool(hit.get("ok")),
            )

        opened_new_tab = False
        new_page = None
        if self._context is not None:
            # 弹窗在 window.open 后几乎立即创建，给 120ms 宽限足够；
            # 之前固定 sleep 250ms 会让每个点击都白等，长循环里非常明显
            end = time.monotonic() + 0.12
            while time.monotonic() < end:
                if len(self._page_events) > events_before:
                    new_page = self._page_events[-1]
                    break
                try:
                    pages = self._context.pages
                    if len(pages) > pages_before:
                        new_page = pages[-1]
                        break
                except Exception:
                    break
                time.sleep(0.03)
        if new_page is not None:
            try:
                self._page = new_page
                opened_new_tab = True
                self._page.wait_for_load_state("domcontentloaded", timeout=remaining_ms)
            except Exception:
                pass
            try:
                self._page.bring_to_front()
            except Exception:
                pass
            self._followed_events = len(self._page_events)

        return {
            "selector": selector,
            "selector_used": used_sel,
            "url": self._page.url if self._page else page.url,
            "click_method": method,
            "matched": matched,
            "scope": scope_label,
            "opened_new_tab": opened_new_tab,
            "hit_test": hit,
            "healed": healed,
            "pointer": pointer,
            "human_level": self.human_level,
            "stealth_level": self.stealth_level,
        }

    def input_text(
        self,
        selector: str,
        text: str,
        input_mode: str = "fill",  # fill | type | paste
        clear_before: bool = True,
        press_enter: bool = False,
        delay_ms: int = 35,
        timeout_ms: int = 10000,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
        selector_candidates: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        page = self._ensure_page()
        sel = str(selector or "").strip()
        if not sel:
            raise RuntimeError("输入文本：选择器为空，请先拾取或填写元素选择器")
        candidates: list[str] = []
        for c in selector_candidates or []:
            c = str(c or "").strip()
            if c and c != sel and c not in candidates:
                candidates.append(c)
        loc, _, _, used_sel = self._resolve_target(
            page,
            [sel] + candidates,
            parent_selector=parent_selector,
            parent_index=parent_index,
            deadline=time.monotonic() + max(1000, int(timeout_ms)) / 1000.0,
        )
        if loc is None:
            raise RuntimeError(f"输入文本：{timeout_ms}ms 内未找到输入框（选择器：{sel}）")
        self.check_access()

        # 聚焦：真实鼠标点击（isTrusted），但跳过落点微调与悬停停顿 ——
        # 输入框的可信度由后续键入节奏提供，这里多等只是拖慢速度
        profile = self.human_profile
        clicked = False
        if profile.get("enabled"):
            try:
                hit = self._verify_hit(loc, profile)
                box = hit.get("box") or {}
                point = None
                if box:
                    point = (
                        float(box.get("x", 0)) + float(box.get("width", 0)) * float(hit.get("fx", 0.5)),
                        float(box.get("y", 0)) + float(box.get("height", 0)) * float(hit.get("fy", 0.5)),
                    )
                if hit.get("ok") and box:
                    pos = human_click(page, box, profile, start=self._cursor, light=True, point=point)
                    self._cursor = (pos.get("x"), pos.get("y"))
                    clicked = True
            except Exception:
                clicked = False
        if not clicked:
            self.check_access()
            loc.click(timeout=timeout_ms)
        self.check_access()

        # fill() 只产生一次 input 事件、没有 keydown 序列，风控站点能直接看出来；
        # 严格档统一改走真实键入（短文本；长文本仍走 fill 以免拖垮流程）
        effective_mode = input_mode
        if input_mode == "fill" and self.stealth_level == "strict" and 0 < len(text) <= 200:
            effective_mode = "type"
        if input_mode == "paste" and self.stealth_level == "strict":
            # 粘贴的 inputType=insertFromPaste 且无按键序列，同样是好判据
            effective_mode = "type"

        if effective_mode == "fill":
            if clear_before:
                loc.fill(text, timeout=timeout_ms)
            else:
                existing = ""
                try:
                    existing = loc.input_value(timeout=2000)
                except Exception:
                    pass
                loc.fill(existing + text, timeout=timeout_ms)
        elif effective_mode == "paste":
            if clear_before:
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
            prev = get_clipboard_text()
            set_clipboard_text(text)
            time.sleep(0.03)
            page.keyboard.press("Control+V")
            time.sleep(0.06)
            set_clipboard_text(prev)
        else:
            # "type": authentic human-like keystrokes, triggers every JS input/keydown event
            if clear_before:
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
            self._human_type(loc, text, max(5, int(delay_ms)), timeout_ms)

        if press_enter:
            time.sleep(random.uniform(0.05, 0.14))
            self.check_access(flush=True)
            page.keyboard.press("Enter")
        return {
            "selector": selector,
            "selector_used": used_sel,
            "length": len(text),
            "input_mode": effective_mode,
            "human_level": self.human_level,
            "stealth_level": self.stealth_level,
        }

    def _human_type(self, loc: Any, text: str, delay_ms: int, timeout_ms: int) -> None:
        """分块逐字输入：块间隔带抖动，偶尔插入一次思考停顿，避免固定节奏被判定。"""
        profile = self.human_profile
        chunk = int(profile.get("type_chunk") or 0)
        if not profile.get("enabled") or chunk <= 0 or len(text) <= 1:
            loc.press_sequentially(text, delay=delay_ms, timeout=max(timeout_ms, len(text) * max(10, delay_ms) + 5000))
            return

        jitter = float(profile.get("type_jitter") or 0.0)
        budget = max(timeout_ms, len(text) * max(10, delay_ms) * 2 + 5000)
        i = 0
        while i < len(text):
            size = random.randint(1, max(1, chunk))
            piece = text[i:i + size]
            loc.press_sequentially(
                piece,
                delay=max(5, int(delay_ms * random.uniform(1 - jitter, 1 + jitter))),
                timeout=budget,
            )
            i += size
            if profile.get("settle_pause") and random.random() < 0.12:
                time.sleep(random.uniform(0.12, 0.34))
            else:
                time.sleep(random.uniform(0.008, 0.03))

    def wait_for(self, selector: str = "", state: str = "visible", timeout_ms: int = 15000) -> dict[str, Any]:
        page = self._ensure_page()
        if selector:
            self._locator(page, selector).wait_for(state=state, timeout=timeout_ms)
        else:
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        return {"selector": selector, "state": state}

    def extract(self, selector: str, extract_type: str = "inner_text", attr_name: str = "", timeout_ms: int = 10000) -> Any:
        page = self._ensure_page()
        loc = self._locator(page, selector)
        loc.wait_for(state="attached", timeout=timeout_ms)
        if extract_type == "value":
            return loc.input_value(timeout=timeout_ms)
        if extract_type == "html":
            return loc.inner_html(timeout=timeout_ms)
        if extract_type == "attr":
            return loc.get_attribute(attr_name, timeout=timeout_ms)
        if extract_type == "all_texts":
            sel = selector.strip()
            all_loc = page.locator(f"xpath={sel}") if sel.startswith(("//", "(//")) else page.locator(sel)
            return all_loc.all_inner_texts()
        return loc.inner_text(timeout=timeout_ms)

    def select_option(self, selector: str, value: str = "", label: str = "", timeout_ms: int = 10000) -> list[str]:
        page = self._ensure_page()
        loc = self._locator(page, selector)
        loc.wait_for(state="visible", timeout=timeout_ms)
        self.check_access()
        if label:
            return loc.select_option(label=label, timeout=timeout_ms)
        return loc.select_option(value=value, timeout=timeout_ms)

    def eval_js(self, script: str) -> Any:
        page = self._ensure_page()
        code = script.strip()
        if code.startswith(("(", "function", "async ")):
            return page.evaluate(code)
        # Allow multi-line script with return, or direct JS expression
        if "return " in code and "\n" in code:
            return page.evaluate(f"() => {{\n{code}\n}}")
        return page.evaluate(f"() => ({code})")

    def verify_selector(
        self,
        selector: str,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> dict[str, Any]:
        """配置期「所见即所得」校验：命中数 / 可见性 / 是否被遮挡 / 能否点到，并在页面上绿色高亮。"""
        sel = str(selector or "").strip()
        if not sel:
            return {"ok": False, "reason": "empty_selector", "matched": 0}
        page = self._ensure_page()
        try:
            page.bring_to_front()
        except Exception:
            pass

        pidx = None if parent_index is None else int(parent_index)
        for fr in [page.main_frame] + [f for f in page.frames if f is not page.main_frame]:
            try:
                res = fr.evaluate(VERIFY_SELECTOR_JS, [sel, parent_selector or "", pidx])
            except Exception:
                continue
            if not res:
                continue
            if res.get("matched"):
                res["scope"] = "主页面" if fr is page.main_frame else f"框架 {fr.url[:50]}"
                res["selector"] = sel
                if res.get("ok") and self.stealth_level != "off":
                    res["stealth_level"] = self.stealth_level
                return res
        return {"ok": False, "reason": "not_found", "matched": 0, "selector": sel}

    def scroll(self, delta_y: int = 500, selector: str = "") -> None:
        page = self._ensure_page()
        if selector:
            self._locator(page, selector).scroll_into_view_if_needed()
            return
        total = int(delta_y)
        profile = self.human_profile
        if not profile.get("enabled") or abs(total) < 60:
            page.mouse.wheel(0, total)
            return
        # 渐进滚动：真人不会一次滚到底，分段 + 随机间隔，最后一小段回弹更自然
        left = total
        while abs(left) > 0:
            self._check_stop()
            step = int(min(abs(left), random.randint(90, 220)) * (1 if left > 0 else -1))
            page.mouse.wheel(0, step)
            left -= step
            time.sleep(random.uniform(0.03, 0.09))

    def press_key(self, key: str) -> None:
        page = self._ensure_page()
        page.keyboard.press(key)

    def detection_report(self) -> dict[str, Any]:
        """环境体检：把风控实际能采集到的信号与风险项列出来（配置期自检用）。"""
        page = self._ensure_page()
        report = detection_report(page)
        report["mode"] = self._active_mode
        report["human_level"] = self.human_level
        report["stealth_level"] = self.stealth_level
        return report

    def list_tabs(self) -> list[dict[str, Any]]:
        self._ensure_page()
        pages = self._context.pages if self._context else []
        return [
            {"index": i, "title": p.title(), "url": p.url, "active": p == self._page}
            for i, p in enumerate(pages)
        ]

    def resolve_target_page(self, tab_index: Optional[int] = None, tab_match: str = "") -> dict[str, Any]:
        """Pin this session to the user-selected browser tab (index or title/url substring) and bring it to front."""
        self._ensure_page()
        pages = list(self._context.pages) if self._context else []
        if not pages:
            raise RuntimeError("浏览器中没有任何可用的标签页")

        target = None
        if tab_index is not None and str(tab_index) != "":
            try:
                idx = int(tab_index)
            except Exception:
                idx = -1
            if 0 <= idx < len(pages):
                target = pages[idx]
        if target is None and (tab_match or "").strip():
            needle = tab_match.strip().lower()
            for p in pages:
                try:
                    if needle in (p.title() or "").lower() or needle in (p.url or "").lower():
                        target = p
                        break
                except Exception:
                    continue
        if target is None:
            target = self._page or pages[-1]

        self._page = target
        self._followed_events = len(self._page_events)
        try:
            target.bring_to_front()
        except Exception:
            pass
        return {
            "index": pages.index(target) if target in pages else 0,
            "url": target.url,
            "title": target.title(),
        }

    def _all_locator(self, page: Any, selector: str) -> Any:
        sel = (selector or "").strip()
        return page.locator(f"xpath={sel}") if sel.startswith(("//", "(//")) else page.locator(sel)

    def _uid_locator(self, page: Any, uid: str) -> Any:
        loc = page.locator(f'[data-af-uid="{uid}"]')
        return loc.first if loc.count() > 0 else None

    def query_list_items(self, selector: str) -> list[dict[str, Any]]:
        """
        Atomically snapshot ALL rendered items matching `selector` in ONE round-trip.

        Every matched node gets a unique `data-af-uid` token so later clicks resolve the *same* element
        even when the list re-renders / re-orders between scan and click (index alone is NOT safe).
        """
        page = self._ensure_page()
        sel = (selector or "").strip()
        if not sel:
            return []
        uid_prefix = f"af{int(time.time() * 1000) % 100000000}_{next(_UID_SEQ)}"
        try:
            result = page.evaluate(_LIST_SCAN_JS, [sel, uid_prefix])
        except Exception as e:
            raise RuntimeError(f"列表选择器无法解析：{sel}（{e}）")

        raw_items = (result or {}).get("items") or []
        return [it for it in raw_items if it.get("visible")]

    def center_nth(self, selector: str, index: int, uid: str = "") -> dict[str, int]:
        """Scroll a card to viewport center WITHOUT clicking it (for in-card multi-field fill!)."""
        page = self._ensure_page()
        loc = self._uid_locator(page, uid) if uid else None
        if loc is None:
            loc = self._all_locator(page, selector).nth(int(index))
        try:
            rect = loc.evaluate(
                """(el) => {
                  el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
                  const r = el.getBoundingClientRect();
                  return { left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) };
                }"""
            )
            time.sleep(0.10)
            return rect or {"left": 0, "top": 0, "width": 0, "height": 0}
        except Exception:
            return {"left": 0, "top": 0, "width": 0, "height": 0}

    def click_nth(self, selector: str, index: int, timeout_ms: int = 10000, uid: str = "", inner: str = "") -> dict[str, Any]:
        """
        Click one list item, preferring its `data-af-uid` token over its positional index so a
        re-render / lazy-load between scan and click can never make us click the WRONG card.

        `inner`：可选，在该项内部再定位子元素并点击（表格行 → 行内「修改」按钮）。
        这样循环的「项」可以是整行（文本有意义、可过滤），点击落到真正的操作按钮上。
        """
        page = self._ensure_page()
        prev_pages = list(self._context.pages) if self._context else [page]
        loc = self._uid_locator(page, uid) if uid else None
        method = "uid"
        if loc is None:
            method = "index"
            loc = self._all_locator(page, selector).nth(int(index))
        inner_used = False
        item_loc = loc
        if inner:
            try:
                sub = item_loc.locator(inner).first
                if sub.count() > 0:
                    loc = sub
                    inner_used = True
            except Exception:
                pass
        allow_dispatch = self.stealth_level != "strict"
        events_before = len(self._page_events)
        try:
            click_method = self._click_locator(loc, timeout_ms, allow_dispatch=allow_dispatch)
        except WebAccessRestricted:
            raise
        except Exception:
            self.check_access()
            if not inner_used:
                raise
            # 项内目标被固定列/浮层遮挡时回退成点击整项，保证循环不中断
            click_method = self._click_locator(item_loc, timeout_ms, allow_dispatch=allow_dispatch)
            inner_used = False
        opened_new_tab = False
        new_page = None
        if self._context:
            end = time.monotonic() + 0.12
            while time.monotonic() < end:
                if len(self._page_events) > events_before:
                    new_page = self._page_events[-1]
                    break
                try:
                    pages = self._context.pages
                    if len(pages) > len(prev_pages):
                        new_page = pages[-1]
                        break
                except Exception:
                    break
                time.sleep(0.03)
        if new_page is not None:
            self._page = new_page
            try:
                new_page.bring_to_front()
            except Exception:
                pass
            opened_new_tab = True
        return {
            "index": index,
            "method": method,
            "inner": inner_used,
            "click_method": click_method,
            "opened_new_tab": opened_new_tab,
            "url": self._page.url if self._page else "",
        }

    def _click_locator(
        self,
        loc: Any,
        timeout_ms: int,
        button: str = "left",
        clicks: int = 1,
        force: bool = False,
        allow_dispatch: bool = True,
        use_human: bool = True,
        pre_scrolled: bool = False,
    ) -> str:
        """
        点击一个定位器，并在被固定列 / 浮层遮挡时逐级降级：
        拟人真实点击（可选）→ Playwright 真实点击 → 强制坐标点击 → DOM 事件派发。
        `allow_dispatch=False` 时禁用未受信事件（isTrusted=false 是常见自动化判定点）。
        `pre_scrolled=True` 表示调用方已确认元素可见可点，跳过居中滚动与等待，省两次往返。
        """
        if not pre_scrolled:
            try:
                # Instant center-align avoids partial clipping behind sticky headers/footers on irregular cards
                loc.evaluate("(el) => el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })")
                time.sleep(0.08)
            except Exception:
                try:
                    loc.scroll_into_view_if_needed(timeout=timeout_ms)
                except Exception:
                    pass

        self.check_access()
        n = max(1, int(clicks or 1))
        profile = self.human_profile

        def _act(frc: bool, budget: int) -> None:
            self.check_access()
            if n == 2:
                loc.dblclick(button=button, force=frc, timeout=budget)
            else:
                loc.click(button=button, click_count=n, force=frc, timeout=budget)

        if force:
            try:
                _act(True, timeout_ms)
                return "force"
            except Exception:
                if not allow_dispatch:
                    raise
            self.check_access()
            loc.dispatch_event("click")
            return "dispatch"

        # 拟人路径：真实坐标 + 贝塞尔轨迹，事件全部 isTrusted=true
        if use_human and profile.get("enabled"):
            try:
                box = loc.bounding_box(timeout=min(timeout_ms, 3000))
                if box and float(box.get("width") or 0) > 0 and float(box.get("height") or 0) > 0:
                    pos = human_click(
                        self._page, box, profile, button=button, clicks=n, start=self._cursor
                    )
                    self._cursor = (pos.get("x"), pos.get("y"))
                    return "human"
            except Exception:
                pass

        try:
            _act(False, timeout_ms)
            return "click"
        except Exception as err:
            occluded = any(k in str(err).lower() for k in ("intercept", "obscured", "pointer events"))

        # 遮挡时拟人坐标点击会点到盖在上面的浮层，因此先派发再强制；严格反检测下禁用派发
        ways = ("force", "dispatch") if (not occluded or not allow_dispatch) else ("dispatch", "force")
        last_err = ""
        for way in ways:
            self.check_access()
            if way == "dispatch" and not allow_dispatch:
                continue
            try:
                if way == "force":
                    _act(True, min(timeout_ms, 2000))
                else:
                    loc.dispatch_event("click")
                return way
            except Exception as e:
                last_err = str(e)
        raise RuntimeError(f"元素存在但无法点击（可能被遮挡或不可用）：{last_err}")

    def highlight_list_items(self, marks: list[dict[str, Any]], duration_ms: int = 6000) -> dict[str, Any]:
        """Draw pass / filtered-out marks over live list items inside the page (config-time preview)."""
        page = self._ensure_page()
        try:
            res = page.evaluate(LIST_HIGHLIGHT_JS, {"marks": marks, "duration_ms": int(duration_ms)})
            return res or {"drawn": 0, "pass": 0, "fail": 0}
        except Exception as e:
            raise RuntimeError(f"页面内高亮失败：{e}")

    def clear_list_highlight(self) -> None:
        try:
            self._ensure_page().evaluate("() => { const el = document.getElementById('__af_list_hl__'); if (el) el.remove(); }")
        except Exception:
            pass

    def park_mouse_neutral(self) -> None:
        """Move Playwright pointer to neutral (2, 2) so CSS :hover menus/tooltips dismiss cleanly before scanning."""
        try:
            page = self._ensure_page()
            page.mouse.move(2, 2)
        except Exception:
            pass

    def scroll_list_aligned(self, selector: str = "", delta_y: int = 0) -> bool:
        """
        Overlap-safe scroll (~65% viewport height) on either the list's scrollable ancestor container
        or window, returning True iff scroll offset actually moved (accurate end-of-list detection!).
        """
        page = self._ensure_page()
        try:
            moved = page.evaluate(
                """([sel, dy]) => {
                  let scroller = null;
                  if (sel) {
                    let el = null;
                    if (sel.startsWith('//') || sel.startsWith('(//')) {
                      try {
                        const snap = document.evaluate(sel, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
                        if (snap.snapshotLength > 0) el = snap.snapshotItem(0);
                      } catch (e) { el = null; }
                    } else {
                      try { el = document.querySelector(sel); } catch (e) { el = null; }
                    }
                    let cur = el ? el.parentElement : null;
                    while (cur && cur !== document.body && cur !== document.documentElement) {
                      const st = getComputedStyle(cur);
                      if ((st.overflowY === 'auto' || st.overflowY === 'scroll') && cur.scrollHeight > cur.clientHeight + 8) {
                        scroller = cur;
                        break;
                      }
                      cur = cur.parentElement;
                    }
                  }
                  if (scroller) {
                    const step = dy > 0 ? Math.min(dy, Math.round(scroller.clientHeight * 0.72)) : Math.round(scroller.clientHeight * 0.65);
                    const before = scroller.scrollTop;
                    scroller.scrollBy({ top: Math.max(120, step), behavior: 'instant' });
                    return Math.abs(scroller.scrollTop - before) > 2;
                  }
                  const step = dy > 0 ? Math.min(dy, Math.round(window.innerHeight * 0.72)) : Math.round(window.innerHeight * 0.65);
                  const before = window.scrollY;
                  window.scrollBy({ top: Math.max(120, step), behavior: 'instant' });
                  return Math.abs(window.scrollY - before) > 2;
                }""",
                [selector.strip(), int(delta_y)],
            )
            return bool(moved)
        except Exception:
            self.scroll(delta_y=delta_y or 480)
            return True

    def return_to_list_page(self, list_page: Any, return_mode: str = "none") -> None:
        """Cleanly return to the list page after finishing one card (close new tab OR browser back)."""
        if return_mode == "close_new_tab":
            if self._page and list_page and self._page != list_page:
                try:
                    self._page.close()
                except Exception:
                    pass
                self._page = list_page
                try:
                    list_page.bring_to_front()
                except Exception:
                    pass
        elif return_mode == "browser_back":
            page = self._ensure_page()
            try:
                page.go_back(wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass
            if list_page and not list_page.is_closed():
                self._page = list_page
                try:
                    list_page.bring_to_front()
                except Exception:
                    pass

    def switch_tab(self, match: str = "", index: Optional[int] = None, new_url: str = "") -> dict[str, Any]:
        self._ensure_page()
        # 手动指定标签页后，同步「已跟随」标记，避免自动跟随又把页面抢回去
        self._followed_events = len(self._page_events)
        if new_url:
            self._page = self._context.new_page()
            self._followed_events = len(self._page_events)
            return self.goto(new_url)
        pages = self._context.pages
        if index is not None and 0 <= index < len(pages):
            self._page = pages[index]
            self._page.bring_to_front()
            return {"url": self._page.url, "title": self._page.title()}
        if match:
            m_low = match.lower()
            for p in pages:
                if m_low in p.title().lower() or m_low in p.url.lower():
                    self._page = p
                    self._page.bring_to_front()
                    return {"url": self._page.url, "title": self._page.title()}
        raise RuntimeError(f"未找到匹配的浏览器标签页: match='{match}', index={index}")

    def screenshot(self, path: str, full_page: bool = False) -> str:
        page = self._ensure_page()
        page.screenshot(path=path, full_page=full_page)
        return path

    def close(self) -> None:
        try:
            if self._active_mode == "persistent" and self._context:
                self._context.close()
            elif self._active_mode == "cdp" and self._browser:
                self._browser.close()  # Detaches CDP without killing user's Chrome!
        except Exception:
            pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._active_mode = None
        self._connection_key = None
        self._stealth_bound = False


def _verify_picked_selector(page: Any, selector: str, token: str) -> Optional[tuple[int, int]]:
    """用 Playwright 校验候选选择器：返回 (匹配数, 命中被拾取元素的下标)，无法解析/未命中返回 None。"""
    sel = (selector or "").strip()
    if not sel:
        return None
    try:
        loc = page.locator(WebSession._selector_query(sel))
        cnt = loc.count()
        if cnt <= 0:
            return None
        idx = loc.evaluate_all(
            "(els, t) => els.findIndex(e => e.getAttribute('data-af-pick') === t)", token
        )
        return int(cnt), int(idx)
    except Exception:
        return None


def pick_web_element_over_cdp(cdp_url: str = "http://127.0.0.1:9222", tab_index: Optional[int] = None) -> dict[str, Any]:
    """Attach temporarily to user's CDP Chrome/Edge and let them click any DOM element visually."""
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url)
    page = None
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url)
        if tab_index is not None:
            sess.switch_tab(index=tab_index)
        page = sess._ensure_page()
        page.bring_to_front()
        result = page.evaluate(PICKER_JS) or {"cancelled": True}
        if result.get("cancelled"):
            return result

        # 候选选择器逐个用 Playwright 校验（可穿透 open shadow root），优先取唯一命中的那个
        token = str(result.get("token") or "")
        candidates = [str(c).strip() for c in (result.get("candidates") or []) if str(c).strip()]
        chosen, chosen_count, verified, unique = "", 0, False, False
        for cand in candidates:
            info = _verify_picked_selector(page, cand, token)
            if not info or info[1] < 0:
                continue
            cnt, idx = info
            if cnt == 1:
                chosen, chosen_count, verified, unique = cand, cnt, True, True
                break
            if not chosen:
                nth = f"{cand} >> nth={idx}"
                chk = _verify_picked_selector(page, nth, token)
                if chk and chk[1] == 0:
                    chosen, verified = nth, True
                else:
                    chosen = cand
                chosen_count = cnt
        if not chosen and candidates:
            chosen, chosen_count = candidates[0], -1

        result["selector"] = chosen
        result["verified"] = verified
        result["unique"] = unique
        result["match_count"] = chosen_count
        return result
    finally:
        try:
            if page is not None and not page.is_closed():
                page.locator("[data-af-pick]").evaluate_all(
                    "(els) => els.forEach(e => e.removeAttribute('data-af-pick'))"
                )
        except Exception:
            pass
        sess.close()


def verify_web_selector_over_cdp(
    cdp_url: str = "http://127.0.0.1:9222",
    tab_index: Optional[int] = None,
    selector: str = "",
    parent_selector: str = "",
    parent_index: Optional[int] = None,
) -> dict[str, Any]:
    """配置期校验选择器：能否命中、是否可见、是否被遮挡，并在页面上绿色高亮 2.6 秒。"""
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url, stealth_level="off")
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url, stealth_level="off")
        if tab_index is not None:
            sess.switch_tab(index=tab_index)
        return sess.verify_selector(
            selector=selector, parent_selector=parent_selector, parent_index=parent_index
        )
    finally:
        sess.close()


def inspect_web_detection_over_cdp(
    cdp_url: str = "http://127.0.0.1:9222",
    tab_index: Optional[int] = None,
) -> dict[str, Any]:
    """配置期环境体检：按「站点实际能采集到的信号」给出风险项，不加任何伪装。"""
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url, stealth_level="off")
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url, stealth_level="off")
        if tab_index is not None:
            sess.switch_tab(index=tab_index)
        return sess.detection_report()
    finally:
        sess.close()


def pick_similar_web_elements_over_cdp(
    cdp_url: str = "http://127.0.0.1:9222",
    tab_index: Optional[int] = None,
) -> dict[str, Any]:
    """2-click interactive similar-card selector capturer over CDP (highlights ALL matched cards live!)."""
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url)
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url)
        if tab_index is not None:
            sess.switch_tab(index=tab_index)
        page = sess._ensure_page()
        page.bring_to_front()
        result = page.evaluate(SIMILAR_PICKER_JS)
        return result or {"cancelled": True}
    finally:
        sess.close()


def pick_list_items_over_cdp(
    cdp_url: str = "http://127.0.0.1:9222",
    tab_index: Optional[int] = None,
    tab_match: str = "",
    auto_hide_studio: bool = True,
    mode: str = "items",
    selector: str = "",
) -> dict[str, Any]:
    """
    Single-click list picker over CDP: activates the chosen tab, pops the browser window to the foreground
    (tucking Studio away), then live-highlights EVERY element the derived selector matches — exactly what the
    loop will iterate — before the user confirms.

    mode='inner'：在已保存的循环项内部再选一个「点击目标」（表格行 → 行内按钮），同样所见即所得。
    """
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url)
    minimized_studio: list[int] = []
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url)
        tab = sess.resolve_target_page(tab_index=tab_index, tab_match=tab_match)
        page = sess._ensure_page()

        # Pop the real browser window forward (tab title → browser process fallback) so picking is visible.
        try:
            from app.core.overlay_tools import _prepare_window_for_pick

            minimized_studio, resolved_hwnd, _title = _prepare_window_for_pick(
                window_title=str(tab.get("title") or "").strip(),
                auto_hide_studio=auto_hide_studio,
            )
            if not resolved_hwnd:
                for proc in ("msedge", "chrome"):
                    _m, resolved_hwnd, _t = _prepare_window_for_pick(
                        process_pattern=proc,
                        auto_hide_studio=False,
                    )
                    if resolved_hwnd:
                        break
        except Exception:
            minimized_studio = []

        try:
            page.bring_to_front()
        except Exception:
            pass

        result = page.evaluate(LIST_PICKER_JS, {"mode": mode, "selector": selector})
        out = result or {"cancelled": True}
        if not out.get("cancelled"):
            out["tab"] = tab
        return out
    finally:
        if minimized_studio:
            try:
                from app.core.overlay_tools import _restore_after_pick

                _restore_after_pick(minimized_studio)
            except Exception:
                pass
        sess.close()
