from __future__ import annotations
import itertools
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional
import httpx

from app.config import BROWSER_PROFILE_DIR, DATA_DIR
from app.core.input_engine import set_clipboard_text, get_clipboard_text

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
        try:
            click_method = self._click_locator(loc, timeout_ms)
        except Exception:
            if not inner_used:
                raise
            # 项内目标被固定列/浮层遮挡时回退成点击整项，保证循环不中断
            click_method = self._click_locator(item_loc, timeout_ms)
            inner_used = False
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
        return {
            "index": index,
            "method": method,
            "inner": inner_used,
            "click_method": click_method,
            "opened_new_tab": opened_new_tab,
            "url": self._page.url if self._page else "",
        }

    @staticmethod
    def _click_locator(loc: Any, timeout_ms: int) -> str:
        """
        点击一个定位器，并在被固定列 / 浮层遮挡时逐级降级，保证「高亮命中的元素一定点得到」：
        真实点击 → 强制坐标点击 → DOM 事件派发。
        """
        try:
            # Instant center-align avoids partial clipping behind sticky headers/footers on irregular cards
            loc.evaluate("(el) => el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })")
            time.sleep(0.12)
        except Exception:
            try:
                loc.scroll_into_view_if_needed(timeout=timeout_ms)
            except Exception:
                pass
        try:
            loc.click(timeout=timeout_ms)
            return "click"
        except Exception:
            pass
        try:
            loc.click(timeout=timeout_ms, force=True)
            return "force"
        except Exception:
            pass
        loc.dispatch_event("click")
        return "dispatch"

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
