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
from app.core.stealth import (
    STEALTH_INIT_JS,
    VERIFY_SELECTOR_JS,
    apply_stealth,
    detection_report,
    human_click,
    human_move_to,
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
  badge.textContent = 'Runfold 网页拾取模式：点击选择元素，按 Esc 取消';
  badge.style.left = '12px';
  badge.style.top = '12px';
  document.documentElement.appendChild(badge);

  function isStableId(id) {
    if (!id || /^\d/.test(id)) return false;
    if (id.length > 80) return false;
    if (/[0-9]{4,}/.test(id)) return false;                                  // 自增 / 随机数字串
    if (/^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(id)) return false;                  // UUID
    if (/^:r[0-9a-z]+:$/i.test(id)) return false;                             // React useId
    if (/[0-9a-f]{12,}/i.test(id)) return false;                              // hash 片段
    if (/^(el-id|rc|mui|ember|ng|react|vue|uid|uuid|guid|auto|gen|ext|dojo|dijit)[-_]?\d/i.test(id)) return false;
    return true;
  }

  function quoteAttr(v) { return String(v).replace(/\\/g, '\\\\').replace(/"/g, '\\"'); }

  function parentOf(el) {
    if (!el) return null;
    if (el.parentElement) return el.parentElement;
    const root = el.getRootNode ? el.getRootNode() : null;
    return root && root.host ? root.host : null;      // 跨 open shadow root，Playwright CSS 可穿透
  }

  function lightCount(sel) {
    try { return document.querySelectorAll(sel).length; } catch (e) { return -1; }
  }

  function buildCandidates(el) {
    const out = [];
    if (!el || el.nodeType !== 1) return out;
    const tag = el.tagName.toLowerCase();
    if (el.id && isStableId(el.id)) out.push('#' + CSS.escape(el.id));
    const attrs = ['data-testid', 'data-test', 'data-qa', 'name', 'aria-label', 'placeholder', 'title', 'alt'];
    for (let i = 0; i < attrs.length; i++) {
      const v = el.getAttribute(attrs[i]);
      if (!v || v.length > 80) continue;
      out.push(tag + '[' + attrs[i] + '="' + quoteAttr(v) + '"]');
    }
    const parts = [];
    let cur = el;
    let guard = 0;
    while (cur && cur.nodeType === 1 && guard < 12) {
      guard += 1;
      if (cur.id && isStableId(cur.id)) {
        parts.unshift('#' + CSS.escape(cur.id));
        out.push(parts.join(' > '));
        break;
      }
      let part = cur.tagName.toLowerCase();
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(cur) + 1) + ')';
      }
      parts.unshift(part);
      out.push(parts.join(' > '));
      cur = parentOf(cur);
    }
    return out.filter((s, i) => !!s && out.indexOf(s) === i);
  }

  function targetOf(e) {
    if (e && typeof e.composedPath === 'function') {
      const path = e.composedPath();
      for (let i = 0; i < path.length; i++) {
        const n = path[i];
        if (n && n.nodeType === 1 && n !== overlay && n !== badge) return n;
      }
    }
    const el = document.elementFromPoint(e.clientX, e.clientY);
    return (el && el !== overlay && el !== badge) ? el : null;
  }

  function cleanup() {
    window.removeEventListener('mousemove', onMove, true);
    window.removeEventListener('mousedown', onDown, true);
    window.removeEventListener('mouseup', onDown, true);
    window.removeEventListener('pointerdown', onDown, true);
    window.removeEventListener('pointerup', onDown, true);
    window.removeEventListener('click', onClick, true);
    window.removeEventListener('keydown', onKey, true);
    overlay.remove();
    badge.remove();
  }

  let lastEl = null;
  function onMove(e) {
    const el = targetOf(e);
    if (!el) return;
    const r = el.getBoundingClientRect();
    overlay.style.left = r.left + 'px';
    overlay.style.top = r.top + 'px';
    overlay.style.width = r.width + 'px';
    overlay.style.height = r.height + 'px';
    if (el === lastEl) return;
    lastEl = el;
    const cands = buildCandidates(el);
    let preview = '';
    for (let i = 0; i < cands.length; i++) {
      if (lightCount(cands[i]) === 1) { preview = cands[i]; break; }
    }
    badge.textContent = el.tagName.toLowerCase() + '  |  ' + (preview || cands[cands.length - 1] || '');
  }

  // 拦截按下/抬起，避免页面自身在拾取点击前重渲染、关闭弹层导致选到失效节点
  function onDown(e) {
    e.preventDefault();
    e.stopPropagation();
  }

  function onClick(e) {
    e.preventDefault();
    e.stopPropagation();
    const el = targetOf(e) || lastEl || e.target;
    if (!el || el.nodeType !== 1) {
      cleanup();
      resolve({ cancelled: true });
      return;
    }
    const cands = buildCandidates(el);
    const token = 'af' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    try { el.setAttribute('data-af-pick', token); } catch (err) {}
    const r = el.getBoundingClientRect();
    const info = {
      cancelled: false,
      selector: cands[0] || '',
      candidates: cands,
      token: token,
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

  window.addEventListener('mousemove', onMove, true);
  window.addEventListener('mousedown', onDown, true);
  window.addEventListener('mouseup', onDown, true);
  window.addEventListener('pointerdown', onDown, true);
  window.addEventListener('pointerup', onDown, true);
  window.addEventListener('click', onClick, true);
  window.addEventListener('keydown', onKey, true);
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


# 列表拾取 / 列表扫描共用的页面内工具函数（文本提取 + 遮挡去重）。
# 「高亮看到的集合 == 循环集合 == 点击集合」必须由同一套逻辑保证，
# 否则就会出现「明明高亮里有内容，结果却是空的」这种不一致。
_LIST_COMMON_JS = r"""
  function norm(s) { return String(s == null ? '' : s).replace(/\s+/g, ' ').trim(); }
  const TEXT_ATTRS = ['title', 'aria-label', 'alt', 'placeholder', 'data-title', 'data-text', 'data-label', 'data-name', 'data-tooltip'];
  function attrText(n) {
    if (!n || n.nodeType !== 1) return '';
    const tag = n.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
      const v = norm(n.value);
      if (v) return v;
    }
    for (let i = 0; i < TEXT_ATTRS.length; i++) {
      const v = norm(n.getAttribute(TEXT_ATTRS[i]));
      if (v) return v;
    }
    return '';
  }
  /** 文本提取：innerText → textContent → 自身 title/alt/aria-label/value → 后代属性文本；任何一层有内容都不允许返回空 */
  function textOf(n) {
    if (!n || n.nodeType !== 1) return '';
    let t = norm(n.innerText);
    if (t) return t;
    t = norm(n.textContent);
    if (t) return t;
    t = attrText(n);
    if (t) return t;
    let acc = '';
    try {
      const subs = n.querySelectorAll('[title],[alt],[aria-label],[placeholder],input,textarea,select,img');
      for (let i = 0; i < subs.length && i < 40; i++) {
        const s = attrText(subs[i]);
        if (s && acc.indexOf(s) < 0) acc += (acc ? ' ' : '') + s;
      }
    } catch (e) {}
    return acc;
  }
  function overlapRatio(a, b) {
    const x = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
    const y = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    const inter = x * y;
    const minArea = Math.max(1, Math.min(a.width * a.height, b.width * b.height));
    return inter / minArea;
  }
  /** 元素中心点是否真的能点到；null = 元素在视口外，无法判定 */
  function hitSelf(n) {
    const r = n.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx > window.innerWidth || cy > window.innerHeight) return null;
    let top = null;
    try { top = document.elementFromPoint(cx, cy); } catch (e) { top = null; }
    if (!top) return null;
    return top === n || n.contains(top);
  }
  /**
   * 去掉「固定列 / 浮层」造成的重复项：位置与文本都重合、且其中一个被另一个盖住时，只保留能点到的那一个。
   * 这样 10 行数据不会因为 el-table 的 fixed 固定列被识别成 20 项。
   */
  function pruneCoveredDuplicates(nodes) {
    if (!nodes || nodes.length < 2) return nodes || [];
    const kept = [];
    const info = new Map();
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      const r = n.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      const t = textOf(n).slice(0, 60);
      let dup = -1;
      for (let j = 0; j < kept.length; j++) {
        const ki = info.get(kept[j]);
        if (ki.t !== t) continue;
        if (overlapRatio(r, ki.r) < 0.6) continue;
        dup = j;
        break;
      }
      const h = hitSelf(n);
      if (dup < 0) { kept.push(n); info.set(n, { r: r, t: t, h: h }); continue; }
      const prev = kept[dup];
      const hPrev = info.get(prev).h;
      if ((h === true && hPrev !== true) || (h === null && hPrev === null)) {
        info.delete(prev);
        kept[dup] = n;
        info.set(n, { r: r, t: t, h: h });
      }
    }
    if (kept.length === nodes.length) return nodes;
    return nodes.filter(n => kept.indexOf(n) >= 0);
  }
  function resolveNodes(sel) {
    if (!sel) return [];
    try {
      if (sel.startsWith('//') || sel.startsWith('(//')) {
        const snap = document.evaluate(sel, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
        const out = [];
        for (let i = 0; i < snap.snapshotLength; i++) {
          const n = snap.snapshotItem(i);
          if (n && n.nodeType === 1) out.push(n);
        }
        return out;
      }
      return Array.from(document.querySelectorAll(sel));
    } catch (e) { return []; }
  }
"""

# 运行时列表扫描：与拾取器共用同一套文本提取与遮挡去重，保证「高亮看到的 == 循环到的 == 点击到的」
_LIST_SCAN_JS = r"""([sel, uidPrefix]) => {
""" + _LIST_COMMON_JS + r"""
  // 清掉上一次扫描残留的 uid，避免不同循环步骤/不同选择器在同一 DOM 上「共用」同一批锚点
  document.querySelectorAll('[data-af-uid]').forEach(n => { try { n.removeAttribute('data-af-uid'); } catch (e) {} });
  const all = resolveNodes(sel);
  const kept = pruneCoveredDuplicates(all);
  const occ = new Map();
  const items = [];
  let idx = 0;
  for (let i = 0; i < all.length; i++) {
    const node = all[i];
    if (!node || node.nodeType !== 1) continue;
    if (kept.indexOf(node) < 0) continue;
    const uid = uidPrefix + '_' + idx;
    try { node.setAttribute('data-af-uid', uid); } catch (e) {}
    const r = node.getBoundingClientRect();
    const txt = textOf(node);
    const a = node.tagName === 'A' ? node : node.querySelector('a[href]');
    const href = a ? (a.getAttribute('href') || '') : '';
    const did = node.getAttribute('data-id') || node.getAttribute('data-key') || node.id || '';
    const attrs = {};
    if (node.attributes) {
      for (const at of Array.from(node.attributes)) {
        const nm = at.name;
        if (nm === 'data-af-uid' || nm === 'class' || nm === 'style') continue;
        if (nm.startsWith('data-') || ['id','title','role','aria-label','href','name','type','value'].indexOf(nm) >= 0) {
          attrs[nm] = (at.value || '').slice(0, 120);
        }
      }
    }
    const base = [did, href, txt.slice(0, 90)].filter(Boolean).join('|');
    let fp;
    if (!base) {
      fp = 'uid:' + uid;
    } else {
      const c = (occ.get(base) || 0) + 1;
      occ.set(base, c);
      fp = base + '#' + c;
    }
    items.push({
      index: idx,
      dom_index: i,
      uid: uid,
      text: txt.slice(0, 180),
      href: href.slice(0, 180),
      did: did.slice(0, 80),
      attrs: attrs,
      tag: node.tagName.toLowerCase(),
      visible: r.width > 1 && r.height > 1,
      top: Math.round(r.top),
      left: Math.round(r.left),
      width: Math.round(r.width),
      height: Math.round(r.height),
      fingerprint: fp,
    });
    idx += 1;
  }
  return { items: items };
}"""

# Single-click list picker: hovering ANY element live-highlights ALL items that the derived selector
# matches (i.e. exactly what the loop will iterate), ↑/↓ (or W/S) adjusts the item level, click confirms.
# payload = { mode: 'items' | 'inner', selector: '<已保存的循环项选择器，inner 模式用>' }
LIST_PICKER_JS = r"""
(payload) => new Promise((resolve) => {
""" + _LIST_COMMON_JS + r"""
  const opt = payload || {};
  const mode = opt.mode === 'inner' ? 'inner' : 'items';
  const baseSelector = String(opt.selector || '').trim();
  const old = document.getElementById('__af_list_pick__');
  if (old) old.remove();

  const root = document.createElement('div');
  root.id = '__af_list_pick__';
  root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
  document.documentElement.appendChild(root);

  const layer = document.createElement('div');
  root.appendChild(layer);

  const hoverBox = document.createElement('div');
  hoverBox.style.cssText = 'position:fixed;pointer-events:none;border:2px solid #2563eb;background:rgba(37,99,235,0.10);border-radius:6px;';
  root.appendChild(hoverBox);

  const badge = document.createElement('div');
  badge.style.cssText = 'position:fixed;left:50%;top:12px;transform:translateX(-50%);pointer-events:none;background:#0f172a;color:#ffffff;font:13px/1.5 system-ui,sans-serif;padding:8px 18px;border-radius:999px;border:1px solid #3b82f6;box-shadow:0 8px 24px rgba(15,23,42,0.35);white-space:nowrap;';
  root.appendChild(badge);

  const BAD_CLS = /(active|selected|hover|focus|open|checked|current|disabled|is-|has-|ng-|jsx-|css-[a-z0-9]{5,}|sc-[a-zA-Z0-9]{5,}|svelte-[a-z0-9]+|emotion-)/i;

  function cleanClasses(el) {
    if (!el || !el.classList) return [];
    return Array.from(el.classList).filter(c => c && c.length <= 40 && !/^\d/.test(c) && !BAD_CLS.test(c) && !/[:\[\]\/]/.test(c));
  }
  function clsSig(el) { return cleanClasses(el).slice(0, 3).sort().join('.'); }
  function itemSel(el) {
    const cls = cleanClasses(el).slice(0, 2);
    return el.tagName.toLowerCase() + (cls.length ? '.' + cls.map(c => CSS.escape(c)).join('.') : '');
  }
  function stableSel(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id && !/^\d/.test(el.id)) return '#' + CSS.escape(el.id);
    const cls = cleanClasses(el).slice(0, 2);
    if (cls.length) return el.tagName.toLowerCase() + '.' + cls.map(c => CSS.escape(c)).join('.');
    return el.tagName.toLowerCase();
  }
  /** 从 base 到 el 的最短相对选择器（用于「循环项内再点某个子元素」，如表格行里的按钮） */
  function relSel(el, base) {
    let cur = el;
    const parts = [];
    let guard = 0;
    while (cur && cur !== base && cur.nodeType === 1 && guard < 12) {
      const cls = cleanClasses(cur).slice(0, 2);
      parts.unshift(cur.tagName.toLowerCase() + (cls.length ? '.' + cls.map(c => CSS.escape(c)).join('.') : ''));
      cur = cur.parentElement;
      guard += 1;
    }
    return cur === base ? parts.join(' > ') : '';
  }
  function similarSiblings(el) {
    const p = el.parentElement;
    if (!p) return [];
    const sig = clsSig(el);
    return Array.from(p.children).filter(c => c.tagName === el.tagName && (sig === '' || clsSig(c) === sig));
  }
  function sigOf(el) { return el.tagName + '|' + clsSig(el); }
  function anchorsOf(el) {
    const out = [];
    let cur = el.parentElement;
    let guard = 0;
    while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement && guard < 3) {
      out.push(cur);
      cur = cur.parentElement;
      guard += 1;
    }
    return out;
  }
  /**
   * 所见即所得：鼠标停在按钮文字上时，真正要循环/点击的是按钮本身，而不是里面那个 <span>。
   * 只有当可交互祖先的面积不比悬停元素大太多（≤8 倍）时才上提，避免「卡片整块链接」把范围放大。
   */
  function effectiveHover(el) {
    const SEL = 'button,a[href],[role=button],[role=link],[role=menuitem],[role=tab],summary,label,input,select,textarea';
    const r0 = el.getBoundingClientRect();
    const a0 = Math.max(1, r0.width * r0.height);
    let cur = el.parentElement;
    let guard = 0;
    while (cur && cur.nodeType === 1 && guard < 3) {
      let m = false;
      try { m = cur.matches(SEL); } catch (e) { m = false; }
      if (m) {
        const r = cur.getBoundingClientRect();
        const a = Math.max(1, r.width * r.height);
        if (a <= a0 * 8) return cur;
      }
      cur = cur.parentElement;
      guard += 1;
    }
    return el;
  }
  function deriveCandidates(hovered) {
    const chain = [];
    let cur = hovered;
    let guard = 0;
    while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement && guard < 10) {
      chain.push(cur);
      cur = cur.parentElement;
      guard += 1;
    }
    const out = [];
    chain.forEach((el, level) => {
      const sibs = similarSiblings(el);
      const mySig = sigOf(el);
      const anchors = anchorsOf(el);
      const cands = [];
      for (let d = 0; d < anchors.length; d++) {
        const path = relSel(el, anchors[d]);
        if (!path) continue;
        cands.push({ selector: stableSel(anchors[d]) + ' > ' + path, depth: d + 1 });
      }
      cands.push({ selector: itemSel(el), depth: 0 });
      const evaluated = [];
      for (const c of cands) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(c.selector)); } catch (e) { continue; }
        if (nodes.indexOf(el) < 0) continue;
        let foreign = 0;
        for (const n of nodes) { if (sigOf(n) !== mySig) foreign += 1; }
        evaluated.push({
          selector: c.selector,
          nodes: nodes,
          depth: c.depth,
          foreign: foreign,
          exact: nodes.length === sibs.length && sibs.length >= 2,
        });
      }
      if (!evaluated.length) return;
      const clean = evaluated.filter(c => c.foreign === 0 && c.nodes.length >= 2);
      const pool = clean.length ? clean : evaluated;
      let maxN = 0;
      pool.forEach(c => { if (c.nodes.length > maxN) maxN = c.nodes.length; });
      const band = pool.filter(c => c.nodes.length >= Math.max(2, Math.ceil(maxN * 0.6)));
      const use = band.length ? band : pool;
      // 命中数越少越精确（不会把别的列/别的表里的同类按钮一起捞进来），同样多时取更具体（路径更长）的那条
      use.forEach(c => { c.score = (c.exact ? 0 : 100) + c.nodes.length + c.foreign * 5 - c.depth * 0.5; });
      use.sort((a, b) => a.score - b.score);
      const best = use[0];
      let nodes = pruneCoveredDuplicates(best.nodes);
      if (nodes.indexOf(el) < 0) nodes = best.nodes;
      const r = el.getBoundingClientRect();
      out.push({ level: level, el: el, selector: best.selector, nodes: nodes, siblingCount: sibs.length, area: r.width * r.height });
    });
    return out;
  }
  function fieldsOf(n, idx) {
    const a = n.tagName === 'A' ? n : n.querySelector('a[href]');
    const attrs = {};
    if (n.attributes) {
      for (const at of Array.from(n.attributes)) {
        const nm = at.name;
        if (nm === 'data-af-uid' || nm === 'class' || nm === 'style') continue;
        if (nm.startsWith('data-') || ['id','title','role','aria-label','href','name','type','value'].indexOf(nm) >= 0) {
          attrs[nm] = (at.value || '').slice(0, 120);
        }
      }
    }
    return {
      index: idx,
      text: textOf(n).slice(0, 180),
      href: a ? (a.getAttribute('href') || '').slice(0, 180) : '',
      did: (n.getAttribute('data-id') || n.getAttribute('data-key') || n.id || '').slice(0, 80),
      attrs: attrs,
    };
  }

  let candidates = [];
  let levelIdx = 0;
  let lastHover = null;
  let hoveredEl = null;
  let finishing = false;
  let rafPending = false;
  // inner 模式：已保存的循环项 + 项内点击目标
  let itemNodes = [];
  let innerChain = [];
  let innerIdx = 0;
  let innerItem = null;

  function textStats(nodes) {
    let txt = 0;
    let areaSum = 0;
    nodes.forEach(n => {
      if (textOf(n)) txt += 1;
      const r = n.getBoundingClientRect();
      areaSum += Math.max(0, r.width) * Math.max(0, r.height);
    });
    return { texty: txt, ratio: nodes.length ? txt / nodes.length : 0, avgArea: nodes.length ? areaSum / nodes.length : 0 };
  }

  /**
   * 所见即所得：默认就循环「鼠标悬停的那个元素」这一层（高亮什么就循环什么、就点什么）；
   * 只有当这一层不足 2 项时，才往上找第一个能构成列表的层级。↑/↓ 仍可手动换层。
   */
  function pickDefaultLevel(cands) {
    for (let i = 0; i < cands.length; i++) {
      if (cands[i].nodes.length >= 2) return i;
    }
    return 0;
  }

  function setHoverBox(r) {
    hoverBox.style.left = r.left + 'px';
    hoverBox.style.top = r.top + 'px';
    hoverBox.style.width = r.width + 'px';
    hoverBox.style.height = r.height + 'px';
  }

  function nearestItem(el) {
    let cur = el;
    let guard = 0;
    while (cur && cur.nodeType === 1 && guard < 30) {
      if (itemNodes.indexOf(cur) >= 0) return cur;
      cur = cur.parentElement;
      guard += 1;
    }
    return null;
  }

  function buildInnerChain(el, item) {
    const chain = [];
    let cur = el;
    let guard = 0;
    while (cur && cur.nodeType === 1 && guard < 12) {
      chain.push(cur);
      if (cur === item) break;
      cur = cur.parentElement;
      guard += 1;
    }
    return chain;
  }

  function innerTargets(sel) {
    const out = [];
    itemNodes.forEach(n => {
      let t = null;
      if (!sel) t = n;
      else { try { t = n.querySelector(sel); } catch (e) { t = null; } }
      if (t) out.push(t);
    });
    return out;
  }

  function paintInner() {
    layer.innerHTML = '';
    itemNodes.forEach((n, idx) => {
      const r = n.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      const b = document.createElement('div');
      b.style.cssText = 'position:fixed;pointer-events:none;border:1px dashed #94a3b8;background:rgba(148,163,184,0.05);border-radius:6px;';
      b.style.left = r.left + 'px';
      b.style.top = r.top + 'px';
      b.style.width = r.width + 'px';
      b.style.height = r.height + 'px';
      const tag = document.createElement('span');
      tag.style.cssText = 'position:absolute;top:-1px;left:-1px;background:#64748b;color:#fff;font:bold 10px monospace;padding:1px 5px;border-radius:4px 0 4px 0;';
      tag.textContent = '项#' + (idx + 1);
      b.appendChild(tag);
      layer.appendChild(b);
    });
    const c = innerChain[innerIdx];
    if (!c || !innerItem) {
      badge.textContent = '选择点击目标：把鼠标移到任意一个循环项内部要点击的元素上（绿色 = 每一项里将被点击的元素 · Esc 取消）';
      return;
    }
    const sel = relSel(c, innerItem);
    const targets = innerTargets(sel);
    targets.forEach(t => {
      const r = t.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      const b = document.createElement('div');
      b.style.cssText = 'position:fixed;pointer-events:none;border:2px solid #16a34a;background:rgba(22,163,74,0.20);border-radius:6px;';
      b.style.left = r.left + 'px';
      b.style.top = r.top + 'px';
      b.style.width = r.width + 'px';
      b.style.height = r.height + 'px';
      layer.appendChild(b);
    });
    const missing = itemNodes.length - targets.length;
    const label = textOf(c).slice(0, 16) || c.tagName.toLowerCase();
    badge.textContent = '点击目标「' + label + '」· ' + targets.length + '/' + itemNodes.length + ' 项命中'
      + (missing > 0 ? ' · ⚠ 有 ' + missing + ' 项里没有这个元素' : '')
      + ' · ↑/↓ 换层级 · 左键确认 · Esc 取消';
  }

  function paint() {
    layer.innerHTML = '';
    if (mode === 'inner') { paintInner(); return; }
    const c = candidates[levelIdx];
    if (!c) {
      badge.textContent = '循环列表拾取：把鼠标移到任意一张卡片上，绿色高亮 = 将被循环的全部元素（Esc 取消）';
      return;
    }
    let drawn = 0;
    c.nodes.forEach((n, idx) => {
      const r = n.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      drawn += 1;
      const b = document.createElement('div');
      b.style.cssText = 'position:fixed;pointer-events:none;border:2px solid #16a34a;background:rgba(22,163,74,0.14);border-radius:6px;';
      b.style.left = r.left + 'px';
      b.style.top = r.top + 'px';
      b.style.width = r.width + 'px';
      b.style.height = r.height + 'px';
      const tag = document.createElement('span');
      tag.style.cssText = 'position:absolute;top:-1px;left:-1px;background:#16a34a;color:#fff;font:bold 10px monospace;padding:1px 5px;border-radius:4px 0 4px 0;';
      tag.textContent = '#' + (idx + 1);
      b.appendChild(tag);
      layer.appendChild(b);
    });
    const sample = textOf(c.el).slice(0, 26);
    const st = textStats(c.nodes);
    const emptyHint = st.texty < drawn ? ' · ⚠ 其中 ' + (drawn - st.texty) + ' 项无文本' : '';
    const clickHint = (hoveredEl && hoveredEl !== c.el) ? ' · 点击目标「' + (textOf(hoveredEl).slice(0, 12) || hoveredEl.tagName.toLowerCase()) + '」' : '';
    badge.textContent = '将循环 ' + drawn + ' 项 · 层级 ' + (levelIdx + 1) + '/' + candidates.length
      + '（↑/↓ 调整 · 绿色 = 命中）' + (sample ? ' · 「' + sample + '」' : '') + clickHint + emptyHint + ' · 左键确认 · Esc 取消';
  }

  function onMove(e) {
    if (finishing || rafPending) return;
    const el = document.elementFromPoint(e.clientX, e.clientY);
    if (!el || root.contains(el)) return;
    if (el === lastHover) return;
    lastHover = el;
    rafPending = true;
    requestAnimationFrame(() => {
      rafPending = false;
      if (finishing) return;
      const target = effectiveHover(el);
      if (mode === 'inner') {
        const item = nearestItem(target);
        if (!item) { innerChain = []; innerItem = null; paint(); return; }
        innerItem = item;
        innerChain = buildInnerChain(target, item);
        innerIdx = 0;
        setHoverBox(target.getBoundingClientRect());
        paint();
        return;
      }
      hoveredEl = target;
      candidates = deriveCandidates(target);
      levelIdx = pickDefaultLevel(candidates);
      setHoverBox(target.getBoundingClientRect());
      paint();
    });
  }

  function onClick(e) {
    if (finishing) return;
    e.preventDefault();
    e.stopPropagation();
    if (mode === 'inner') {
      const c = innerChain[innerIdx];
      if (!c || !innerItem) return;
      finishing = true;
      const sel = relSel(c, innerItem);
      const targets = innerTargets(sel);
      const samples = targets.slice(0, 6).map(t => textOf(t).slice(0, 48));
      badge.style.background = '#15803d';
      badge.style.borderColor = '#86efac';
      badge.textContent = '✓ 已确认点击目标（' + targets.length + '/' + itemNodes.length + ' 项命中），正在返回设置...';
      setTimeout(() => {
        cleanup();
        resolve({
          cancelled: false,
          mode: 'inner',
          selector: baseSelector,
          count: itemNodes.length,
          inner_selector: sel,
          inner_count: targets.length,
          missing_count: itemNodes.length - targets.length,
          sample_texts: samples,
          items: [],
          url: location.href,
          title: document.title,
        });
      }, 500);
      return;
    }
    const c = candidates[levelIdx];
    if (!c) return;
    finishing = true;
    const nodes = c.nodes;
    const items = nodes.slice(0, 12).map((n, i) => fieldsOf(n, i));
    const samples = items.slice(0, 6).map(it => it.text.slice(0, 48));
    const emptyCount = nodes.filter(n => !textOf(n)).length;
    // 点击目标 = 鼠标悬停的那个元素（自动获取，不需要用户手写选择器）
    const innerSel = hoveredEl ? relSel(hoveredEl, c.el) : '';
    let innerCount = nodes.length;
    if (innerSel) {
      innerCount = 0;
      nodes.forEach(n => { try { if (n.querySelector(innerSel)) innerCount += 1; } catch (e) {} });
    }
    const r = c.el.getBoundingClientRect();
    badge.style.background = '#15803d';
    badge.style.borderColor = '#86efac';
    badge.textContent = '✓ 已确认循环 ' + nodes.length + ' 项，正在返回设置...';
    setTimeout(() => {
      cleanup();
      resolve({
        cancelled: false,
        mode: 'items',
        selector: c.selector,
        count: nodes.length,
        empty_count: emptyCount,
        inner_selector: innerSel,
        inner_count: innerCount,
        sample_texts: samples,
        items: items,
        url: location.href,
        title: document.title,
        item_rect: { left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) },
      });
    }, 600);
  }

  function onKey(e) {
    if (finishing) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      cleanup();
      resolve({ cancelled: true });
      return;
    }
    const up = e.key === 'ArrowUp' || e.key === 'w' || e.key === 'W';
    const down = e.key === 'ArrowDown' || e.key === 's' || e.key === 'S';
    if (!up && !down) return;
    e.preventDefault();
    if (mode === 'inner') {
      if (up && innerIdx < innerChain.length - 1) { innerIdx += 1; paint(); }
      if (down && innerIdx > 0) { innerIdx -= 1; paint(); }
      return;
    }
    if (up && levelIdx < candidates.length - 1) { levelIdx += 1; paint(); }
    if (down && levelIdx > 0) { levelIdx -= 1; paint(); }
  }

  function cleanup() {
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    root.remove();
  }

  if (mode === 'inner') {
    itemNodes = pruneCoveredDuplicates(resolveNodes(baseSelector));
    if (!itemNodes.length) {
      badge.style.borderColor = '#ef4444';
      badge.textContent = '⚠ 当前列表项选择器没有匹配到任何元素，请先完成「选择元素」（Esc 取消）';
    }
    paint();
  } else {
    badge.textContent = '循环列表拾取：把鼠标移到任意一张卡片上，绿色高亮 = 将被循环的全部元素（Esc 取消）';
  }
  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('keydown', onKey, true);
})
"""


# Draws pass / filtered-out marks over live list items (used by the config-time preview).
LIST_HIGHLIGHT_JS = r"""
(payload) => {
  const old = document.getElementById('__af_list_hl__');
  if (old) old.remove();
  if (!payload || !payload.marks || !payload.marks.length) return { drawn: 0, pass: 0, fail: 0 };

  const root = document.createElement('div');
  root.id = '__af_list_hl__';
  root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
  document.documentElement.appendChild(root);

  let pass = 0;
  let fail = 0;
  let drawn = 0;
  payload.marks.forEach((m, i) => {
    let el = null;
    if (m.uid) { try { el = document.querySelector('[data-af-uid="' + m.uid + '"]'); } catch (e) { el = null; } }
    if (!el && m.selector) {
      try { el = document.querySelectorAll(m.selector)[m.index || 0]; } catch (e) { el = null; }
    }
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    const ok = !!m.pass;
    if (ok) pass += 1; else fail += 1;
    drawn += 1;
    const b = document.createElement('div');
    b.style.cssText = 'position:fixed;pointer-events:none;border:2px solid ' + (ok ? '#16a34a' : '#94a3b8')
      + ';background:' + (ok ? 'rgba(22,163,74,0.14)' : 'rgba(148,163,184,0.18)') + ';border-radius:6px;';
    b.style.left = r.left + 'px';
    b.style.top = r.top + 'px';
    b.style.width = r.width + 'px';
    b.style.height = r.height + 'px';
    const tag = document.createElement('span');
    tag.style.cssText = 'position:absolute;top:-1px;left:-1px;background:' + (ok ? '#16a34a' : '#64748b')
      + ';color:#fff;font:bold 10px monospace;padding:1px 5px;border-radius:4px 0 4px 0;';
    tag.textContent = (ok ? '✓ #' : '✕ #') + (i + 1);
    b.appendChild(tag);
    root.appendChild(b);
  });

  const badge = document.createElement('div');
  badge.style.cssText = 'position:fixed;left:50%;top:12px;transform:translateX(-50%);pointer-events:none;background:#0f172a;color:#fff;font:13px/1.5 system-ui,sans-serif;padding:8px 18px;border-radius:999px;border:1px solid #3b82f6;box-shadow:0 8px 24px rgba(15,23,42,0.35);white-space:nowrap;';
  badge.textContent = '循环预览：命中 ' + pass + ' 项' + (fail ? ' · 过滤掉 ' + fail + ' 项' : '') + '（绿色 = 进入循环）';
  root.appendChild(badge);

  const ttl = Math.max(1500, Number(payload.duration_ms || 6000));
  setTimeout(() => { try { root.remove(); } catch (e) {} }, ttl);
  return { drawn: drawn, pass: pass, fail: fail };
}
"""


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
