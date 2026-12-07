from __future__ import annotations
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional
import httpx

from app.config import BROWSER_PROFILE_DIR, DATA_DIR
from app.core.input_engine import set_clipboard_text, get_clipboard_text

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
) -> dict[str, Any]:
    resolved_channel, exe = resolve_available_browser(channel)
    if not exe:
        raise RuntimeError("未在本机找到 Chrome 或 Microsoft Edge 浏览器，请先安装其中任意一款浏览器。")
    args = [exe, f"--remote-debugging-port={port}", "--no-first-run", "--no-default-browser-check"]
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


# Injected JS for interactive real-webpage element picker!
PICKER_JS = r"""
() => new Promise((resolve) => {
  const existing = document.getElementById('__autoforge_picker_overlay__');
  if (existing) existing.remove();

  const overlay = document.createElement('div');
  overlay.id = '__autoforge_picker_overlay__';
  overlay.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #06b6d4;background:rgba(6,182,212,0.16);border-radius:4px;transition:all 60ms ease;box-shadow:0 0 0 1px rgba(0,0,0,0.5);';
  document.documentElement.appendChild(overlay);

  const badge = document.createElement('div');
  badge.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;background:#0f172a;color:#67e8f9;font:12px/1.4 monospace;padding:4px 8px;border-radius:4px;border:1px solid #06b6d4;box-shadow:0 4px 12px rgba(0,0,0,0.4);max-width:460px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
  badge.textContent = 'AutoForge 网页拾取模式：点击选择元素，按 Esc 取消';
  badge.style.left = '12px';
  badge.style.top = '12px';
  document.documentElement.appendChild(badge);

  function buildSelector(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id && !/^\d/.test(el.id)) return '#' + CSS.escape(el.id);
    const nameAttr = el.getAttribute('name');
    if (nameAttr) {
      const sel = el.tagName.toLowerCase() + '[name="' + nameAttr.replace(/"/g, '\\"') + '"]';
      if (document.querySelectorAll(sel).length === 1) return sel;
    }
    const testId = el.getAttribute('data-testid') || el.getAttribute('aria-label') || el.getAttribute('placeholder');
    if (testId) {
      const attr = el.hasAttribute('data-testid') ? 'data-testid' : (el.hasAttribute('aria-label') ? 'aria-label' : 'placeholder');
      const sel = el.tagName.toLowerCase() + '[' + attr + '="' + testId.replace(/"/g, '\\"') + '"]';
      if (document.querySelectorAll(sel).length === 1) return sel;
    }
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 5) {
      let part = cur.tagName.toLowerCase();
      if (cur.id && !/^\d/.test(cur.id)) {
        parts.unshift('#' + CSS.escape(cur.id));
        break;
      }
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
        if (siblings.length > 1) {
          part += ':nth-of-type(' + (siblings.indexOf(cur) + 1) + ')';
        }
      }
      parts.unshift(part);
      const joined = parts.join(' > ');
      if (document.querySelectorAll(joined).length === 1) return joined;
      cur = parent;
    }
    return parts.join(' > ');
  }

  function cleanup() {
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    overlay.remove();
    badge.remove();
  }

  let lastEl = null;
  function onMove(e) {
    const el = document.elementFromPoint(e.clientX, e.clientY);
    if (!el || el === overlay || el === badge) return;
    lastEl = el;
    const r = el.getBoundingClientRect();
    overlay.style.left = r.left + 'px';
    overlay.style.top = r.top + 'px';
    overlay.style.width = r.width + 'px';
    overlay.style.height = r.height + 'px';
    const sel = buildSelector(el);
    badge.textContent = el.tagName.toLowerCase() + '  |  ' + sel;
  }

  function onClick(e) {
    e.preventDefault();
    e.stopPropagation();
    const el = lastEl || e.target;
    const sel = buildSelector(el);
    const r = el.getBoundingClientRect();
    const info = {
      cancelled: false,
      selector: sel,
      tag: el.tagName.toLowerCase(),
      text: (el.innerText || el.value || el.getAttribute('placeholder') || '').trim().slice(0, 120),
      url: location.href,
      title: document.title,
      rect: { left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) }
    };
    cleanup();
    resolve(info);
  }

  function onKey(e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      cleanup();
      resolve({ cancelled: true });
    }
  }

  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('keydown', onKey, true);
})
"""

# 2-Click Interactive Similar-Card / List Element Capturer (UiPath / YingDao style!)
SIMILAR_PICKER_JS = r"""
() => new Promise((resolve) => {
  const old = document.getElementById('__autoforge_sim_root__');
  if (old) old.remove();

  const root = document.createElement('div');
  root.id = '__autoforge_sim_root__';
  root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
  document.documentElement.appendChild(root);

  const hoverBox = document.createElement('div');
  hoverBox.style.cssText = 'position:fixed;pointer-events:none;border:2px solid #2563eb;background:rgba(37,99,235,0.14);border-radius:6px;transition:all 50ms ease;';
  root.appendChild(hoverBox);

  const firstBox = document.createElement('div');
  firstBox.style.cssText = 'position:fixed;pointer-events:none;display:none;border:2px solid #16a34a;background:rgba(22,163,74,0.14);border-radius:6px;';
  root.appendChild(firstBox);

  const badge = document.createElement('div');
  badge.style.cssText = 'position:fixed;left:50%;top:14px;transform:translateX(-50%);pointer-events:none;background:#0f172a;color:#ffffff;font:13px/1.45 system-ui,sans-serif;padding:8px 16px;border-radius:999px;border:1px solid #3b82f6;box-shadow:0 8px 24px rgba(15,23,42,0.35);white-space:nowrap;';
  badge.textContent = '循环列表拾取 (1/2)：请点击【第 1 张卡片】或卡片上的入口按钮（Esc 取消）';
  root.appendChild(badge);

  function cleanClasses(el) {
    if (!el || !el.classList) return [];
    const bad = /(active|selected|hover|focus|open|checked|current|disabled|ng-|jsx-|css-[a-z0-9]{5,}|sc-[a-zA-Z0-9]{5,})/i;
    return Array.from(el.classList).filter(c => c && c.length <= 40 && !/^\d/.test(c) && !bad.test(c) && !/[:\[\]\/]/.test(c));
  }

  function pathFromAncestor(ancestor, el) {
    const arr = [];
    let cur = el;
    while (cur && cur !== ancestor && cur.nodeType === 1) {
      arr.unshift(cur);
      cur = cur.parentElement;
    }
    return arr;
  }

  function findLCA(a, b) {
    const setA = new Set();
    let cur = a;
    while (cur && cur.nodeType === 1) { setA.add(cur); cur = cur.parentElement; }
    cur = b;
    while (cur && cur.nodeType === 1) {
      if (setA.has(cur)) return cur;
      cur = cur.parentElement;
    }
    return document.body;
  }

  function deriveSimilarSelector(el1, el2) {
    if (el1 === el2) {
      const cls = cleanClasses(el1);
      if (cls.length) {
        const s = el1.tagName.toLowerCase() + '.' + cls.slice(0, 2).map(c => CSS.escape(c)).join('.');
        const list = Array.from(document.querySelectorAll(s));
        if (list.length >= 2) return { selector: s, count: list.length, nodes: list };
      }
      const list = Array.from(document.querySelectorAll(el1.tagName.toLowerCase()));
      return { selector: el1.tagName.toLowerCase(), count: list.length, nodes: list };
    }
    const lca = findLCA(el1, el2);
    const p1 = pathFromAncestor(lca, el1);
    const p2 = pathFromAncestor(lca, el2);

    let prefix = '';
    if (lca && lca !== document.body && lca !== document.documentElement) {
      if (lca.id && !/^\d/.test(lca.id)) {
        prefix = '#' + CSS.escape(lca.id) + ' ';
      } else {
        const lcls = cleanClasses(lca).slice(0, 2);
        if (lcls.length) prefix = lca.tagName.toLowerCase() + '.' + lcls.map(c => CSS.escape(c)).join('.') + ' ';
      }
    }

    const candidates = [];
    if (p1.length === p2.length && p1.length > 0) {
      const segsStrict = [];
      const segsLoose = [];
      for (let i = 0; i < p1.length; i++) {
        const a = p1[i], b = p2[i];
        const tag = a.tagName === b.tagName ? a.tagName.toLowerCase() : '*';
        const c1 = new Set(cleanClasses(a));
        const shared = cleanClasses(b).filter(c => c1.has(c)).slice(0, 2);
        segsStrict.push(shared.length ? tag + '.' + shared.map(c => CSS.escape(c)).join('.') : tag);
        segsLoose.push(tag);
      }
      candidates.push(prefix + segsStrict.join(' > '));
      candidates.push(segsStrict.join(' > '));
      candidates.push(prefix + segsLoose.join(' > '));
    }

    const c1 = new Set(cleanClasses(el1));
    const sharedLeaf = cleanClasses(el2).filter(c => c1.has(c));
    if (sharedLeaf.length) {
      const leaf = el1.tagName.toLowerCase() + '.' + sharedLeaf.slice(0, 2).map(c => CSS.escape(c)).join('.');
      candidates.push(prefix + leaf);
      candidates.push(leaf);
    }

    for (const attr of ['data-testid', 'role', 'data-type', 'data-card']) {
      const v1 = el1.getAttribute(attr);
      if (v1 && v1 === el2.getAttribute(attr)) {
        candidates.push(prefix + el1.tagName.toLowerCase() + '[' + attr + '="' + v1.replace(/"/g, '\\"') + '"]');
      }
    }

    let best = null;
    for (const sel of candidates) {
      try {
        const list = Array.from(document.querySelectorAll(sel));
        if (list.length >= 2 && list.includes(el1) && list.includes(el2)) {
          if (!best || list.length < best.count) {
            best = { selector: sel.trim(), count: list.length, nodes: list };
          }
        }
      } catch (e) {}
    }
    if (best) return best;

    const fallback = (prefix + el1.tagName.toLowerCase()).trim();
    const list = Array.from(document.querySelectorAll(fallback));
    return { selector: fallback, count: list.length, nodes: list };
  }

  let firstEl = null;
  let lastEl = null;
  let finishing = false;

  function cleanup() {
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    root.remove();
  }

  function onMove(e) {
    if (finishing) return;
    const el = document.elementFromPoint(e.clientX, e.clientY);
    if (!el || root.contains(el)) return;
    lastEl = el;
    const r = el.getBoundingClientRect();
    hoverBox.style.left = r.left + 'px';
    hoverBox.style.top = r.top + 'px';
    hoverBox.style.width = r.width + 'px';
    hoverBox.style.height = r.height + 'px';
  }

  function onClick(e) {
    if (finishing) return;
    e.preventDefault();
    e.stopPropagation();
    const el = lastEl || e.target;
    if (!firstEl) {
      firstEl = el;
      const r = el.getBoundingClientRect();
      firstBox.style.display = 'block';
      firstBox.style.left = r.left + 'px';
      firstBox.style.top = r.top + 'px';
      firstBox.style.width = r.width + 'px';
      firstBox.style.height = r.height + 'px';
      badge.style.borderColor = '#16a34a';
      badge.textContent = '循环列表拾取 (2/2)：已选中第 1 张，请点击【第 2 张同类卡片】完成识别';
      return;
    }

    finishing = true;
    const derived = deriveSimilarSelector(firstEl, el);
    const nodes = derived.nodes || [];
    const samples = nodes.slice(0, 6).map(n => (n.innerText || n.value || n.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 48));
    const r1 = firstEl.getBoundingClientRect();
    const r2 = el.getBoundingClientRect();

    hoverBox.style.display = 'none';
    firstBox.style.display = 'none';
    nodes.slice(0, 40).forEach((n, idx) => {
      const nr = n.getBoundingClientRect();
      if (nr.width < 2 || nr.height < 2) return;
      const b = document.createElement('div');
      b.style.cssText = 'position:fixed;pointer-events:none;border:2px solid #16a34a;background:rgba(22,163,74,0.12);border-radius:6px;';
      b.style.left = nr.left + 'px';
      b.style.top = nr.top + 'px';
      b.style.width = nr.width + 'px';
      b.style.height = nr.height + 'px';
      const tag = document.createElement('span');
      tag.style.cssText = 'position:absolute;top:-1px;left:-1px;background:#16a34a;color:#fff;font:bold 10px monospace;padding:1px 5px;border-radius:4px 0 4px 0;';
      tag.textContent = '#' + (idx + 1);
      b.appendChild(tag);
      root.appendChild(b);
    });
    badge.style.background = '#15803d';
    badge.style.borderColor = '#86efac';
    badge.textContent = '✓ 已识别 ' + derived.count + ' 张同类卡片！即将返回设置...';

    setTimeout(() => {
      cleanup();
      resolve({
        cancelled: false,
        selector: derived.selector,
        count: derived.count,
        sample_texts: samples,
        url: location.href,
        title: document.title,
        first_rect: { left: Math.round(r1.left), top: Math.round(r1.top), width: Math.round(r1.width), height: Math.round(r1.height) },
        second_rect: { left: Math.round(r2.left), top: Math.round(r2.top), width: Math.round(r2.width), height: Math.round(r2.height) },
      });
    }, 650);
  }

  function onKey(e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      cleanup();
      resolve({ cancelled: true });
    }
  }

  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('keydown', onKey, true);
})
"""


class WebSession:
    """Dual-mode Playwright browser controller: CDP real-browser hijack + persistent isolated browser."""

    def __init__(
        self,
        default_mode: str = "cdp",
        default_cdp_url: str = "http://127.0.0.1:9222",
        default_channel: str = "chrome",
        default_headless: bool = False,
        stop_checker: Optional[Callable[[], None]] = None,
    ) -> None:
        self.default_mode = default_mode
        self.default_cdp_url = default_cdp_url
        self.default_channel = default_channel
        self.default_headless = default_headless
        self.stop_checker = stop_checker

        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._active_mode: Optional[str] = None

    def _check_stop(self) -> None:
        if self.stop_checker:
            self.stop_checker()

    def connect(
        self,
        mode: Optional[str] = None,
        cdp_url: Optional[str] = None,
        channel: Optional[str] = None,
        headless: Optional[bool] = None,
        profile_name: str = "default",
    ) -> dict[str, Any]:
        self._check_stop()
        use_mode = mode or self.default_mode
        use_cdp = cdp_url or self.default_cdp_url
        use_channel = channel or self.default_channel
        use_headless = self.default_headless if headless is None else headless

        if self._page and self._active_mode == use_mode:
            try:
                _ = self._page.url
                return {"mode": use_mode, "url": self._page.url, "title": self._page.title()}
            except Exception:
                self.close()

        self.close()
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        if use_mode == "cdp":
            st = check_cdp_status(use_cdp)
            if not st["connected"]:
                # Smart Auto-CDP: automatically launch Chrome/Edge with CDP debugging port instead of failing!
                try:
                    import urllib.parse
                    parsed = urllib.parse.urlparse(use_cdp)
                    cdp_port = int(parsed.port or 9222)
                    st = launch_browser_with_cdp(
                        channel=use_channel,
                        port=cdp_port,
                        use_dedicated_profile=True,
                        start_url="",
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
            else:
                # Graceful fallback to persistent Playwright Chrome so workflows NEVER crash on missing CDP!
                use_mode = "persistent"
        if use_mode != "cdp":
            prof_dir = BROWSER_PROFILE_DIR / profile_name
            prof_dir.mkdir(parents=True, exist_ok=True)
            launch_kwargs: dict[str, Any] = {
                "user_data_dir": str(prof_dir),
                "headless": use_headless,
                "viewport": None,
                "args": [
                    "--disable-blink-features=AutomationControlled",
                    "--start-maximized",
                    "--no-first-run",
                ],
                "ignore_default_args": ["--enable-automation"],
            }
            resolved_channel, resolved_exe = resolve_available_browser(use_channel)
            if resolved_exe:
                launch_kwargs["channel"] = resolved_channel
            self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
            # Light anti-detection script on new documents
            try:
                self._context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
                )
            except Exception:
                pass
            self._active_mode = "persistent"

        try:
            self._page.bring_to_front()
        except Exception:
            pass
        return {"mode": self._active_mode, "url": self._page.url, "title": self._page.title()}

    def _ensure_page(self) -> Any:
        self._check_stop()
        if self._page is None:
            self.connect()
        try:
            if self._page.is_closed():
                pages = self._context.pages if self._context else []
                self._page = pages[-1] if pages else self._context.new_page()
        except Exception:
            self.connect()
        return self._page

    def _locator(
        self,
        page: Any,
        selector: str,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> Any:
        sel = selector.strip()
        if parent_selector and parent_index is not None:
            psel = parent_selector.strip()
            pbase = page.locator(f"xpath={psel}") if psel.startswith(("//", "(//")) else page.locator(psel)
            proot = pbase.nth(int(parent_index))
            if sel.startswith("//") or sel.startswith("(//"):
                return proot.locator(f"xpath={sel}").first
            return proot.locator(sel).first
        if sel.startswith("//") or sel.startswith("(//"):
            return page.locator(f"xpath={sel}").first
        return page.locator(sel).first

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout_ms: int = 30000) -> dict[str, Any]:
        page = self._ensure_page()
        if not url.startswith(("http://", "https://", "file://", "about:", "data:", "chrome://", "edge://")):
            url = "https://" + url
        page.goto(url, wait_until=wait_until, timeout=timeout_ms)
        return {"url": page.url, "title": page.title()}

    def click(
        self,
        selector: str,
        button: str = "left",
        clicks: int = 1,
        force: bool = False,
        timeout_ms: int = 10000,
        parent_selector: str = "",
        parent_index: Optional[int] = None,
    ) -> dict[str, Any]:
        page = self._ensure_page()
        loc = self._locator(page, selector, parent_selector=parent_selector, parent_index=parent_index)
        loc.wait_for(state="visible", timeout=timeout_ms)
        if clicks == 2:
            loc.dblclick(button=button, force=force, timeout=timeout_ms)
        else:
            loc.click(button=button, click_count=clicks, force=force, timeout=timeout_ms)
        return {"selector": selector, "url": page.url}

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
    ) -> dict[str, Any]:
        page = self._ensure_page()
        loc = self._locator(page, selector, parent_selector=parent_selector, parent_index=parent_index)
        loc.wait_for(state="visible", timeout=timeout_ms)
        loc.click(timeout=timeout_ms)

        if input_mode == "fill":
            if clear_before:
                loc.fill(text, timeout=timeout_ms)
            else:
                existing = ""
                try:
                    existing = loc.input_value(timeout=2000)
                except Exception:
                    pass
                loc.fill(existing + text, timeout=timeout_ms)
        elif input_mode == "paste":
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
            loc.press_sequentially(text, delay=max(5, int(delay_ms)), timeout=max(timeout_ms, len(text) * max(10, delay_ms) + 5000))

        if press_enter:
            time.sleep(0.05)
            page.keyboard.press("Enter")
        return {"selector": selector, "length": len(text)}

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

    def scroll(self, delta_y: int = 500, selector: str = "") -> None:
        page = self._ensure_page()
        if selector:
            self._locator(page, selector).scroll_into_view_if_needed()
        else:
            page.mouse.wheel(0, int(delta_y))

    def press_key(self, key: str) -> None:
        page = self._ensure_page()
        page.keyboard.press(key)

    def list_tabs(self) -> list[dict[str, Any]]:
        self._ensure_page()
        pages = self._context.pages if self._context else []
        return [
            {"index": i, "title": p.title(), "url": p.url, "active": p == self._page}
            for i, p in enumerate(pages)
        ]

    def query_list_items(self, selector: str) -> list[dict[str, Any]]:
        """Query ALL currently rendered cards matching `selector` with clean text & dedup fingerprint."""
        page = self._ensure_page()
        sel = selector.strip()
        all_loc = page.locator(f"xpath={sel}") if sel.startswith(("//", "(//")) else page.locator(sel)
        count = all_loc.count()
        items: list[dict[str, Any]] = []
        for idx in range(count):
            el = all_loc.nth(idx)
            try:
                info = el.evaluate(
                    """(node) => {
                      const r = node.getBoundingClientRect();
                      const txt = (node.innerText || node.value || node.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                      const a = node.tagName === 'A' ? node : node.querySelector('a[href]');
                      const href = a ? (a.getAttribute('href') || '') : '';
                      const did = node.getAttribute('data-id') || node.getAttribute('data-key') || node.id || '';
                      return {
                        text: txt.slice(0, 180),
                        href: href.slice(0, 180),
                        did: did.slice(0, 80),
                        visible: r.width > 1 && r.height > 1,
                        top: Math.round(r.top),
                        left: Math.round(r.left),
                        width: Math.round(r.width),
                        height: Math.round(r.height)
                      };
                    }"""
                )
                if not info.get("visible"):
                    continue
                fp_parts = [info.get("did", ""), info.get("href", ""), info.get("text", "")[:90]]
                fp = "|".join(p for p in fp_parts if p).strip() or f"idx_{idx}_{info.get('top', 0)}"
                items.append(
                    {
                        "index": idx,
                        "text": info.get("text", ""),
                        "fingerprint": fp,
                        "top": info.get("top", 0),
                        "left": info.get("left", 0),
                        "width": info.get("width", 0),
                        "height": info.get("height", 0),
                    }
                )
            except Exception:
                continue
        return items

    def center_nth(self, selector: str, index: int) -> dict[str, int]:
        """Scroll the `index`-th matching card to viewport center WITHOUT clicking it (for in-card multi-field fill!)."""
        page = self._ensure_page()
        sel = selector.strip()
        all_loc = page.locator(f"xpath={sel}") if sel.startswith(("//", "(//")) else page.locator(sel)
        loc = all_loc.nth(index)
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

    def click_nth(self, selector: str, index: int, timeout_ms: int = 10000) -> dict[str, Any]:
        """Center the `index`-th matching card in viewport (immune to irregular heights / sticky headers) and click it."""
        page = self._ensure_page()
        prev_pages = list(self._context.pages) if self._context else [page]
        sel = selector.strip()
        all_loc = page.locator(f"xpath={sel}") if sel.startswith(("//", "(//")) else page.locator(sel)
        loc = all_loc.nth(index)
        try:
            # Instant center-align avoids partial clipping behind sticky headers/footers on irregular cards
            loc.evaluate("(el) => el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })")
            time.sleep(0.12)
        except Exception:
            loc.scroll_into_view_if_needed(timeout=timeout_ms)
        loc.click(timeout=timeout_ms)
        time.sleep(0.25)
        opened_new_tab = False
        if self._context and len(self._context.pages) > len(prev_pages):
            new_page = self._context.pages[-1]
            self._page = new_page
            try:
                new_page.bring_to_front()
            except Exception:
                pass
            opened_new_tab = True
        return {"index": index, "opened_new_tab": opened_new_tab, "url": self._page.url if self._page else ""}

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
                    const el = document.querySelector(sel);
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
        if new_url:
            self._page = self._context.new_page()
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


def pick_web_element_over_cdp(cdp_url: str = "http://127.0.0.1:9222", tab_index: Optional[int] = None) -> dict[str, Any]:
    """Attach temporarily to user's CDP Chrome/Edge and let them click any DOM element visually."""
    sess = WebSession(default_mode="cdp", default_cdp_url=cdp_url)
    try:
        sess.connect(mode="cdp", cdp_url=cdp_url)
        if tab_index is not None:
            sess.switch_tab(index=tab_index)
        page = sess._ensure_page()
        page.bring_to_front()
        result = page.evaluate(PICKER_JS)
        return result or {"cancelled": True}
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
