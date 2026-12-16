"""Set-of-Mark (SoM) interactive element extraction and visual overlay for Playwright pages."""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

_EXTRACT_SOM_JS = r"""
([maxCount, annotate]) => {
  const prevOverlay = document.getElementById('__af_som_overlay__');
  if (prevOverlay) prevOverlay.remove();
  document.querySelectorAll('[data-af-som]').forEach((el) => el.removeAttribute('data-af-som'));

  const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
  const vh = window.innerHeight || document.documentElement.clientHeight || 800;

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') <= 0.05) {
      return false;
    }
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) return false;
    if (r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) return false;
    return true;
  };

  const candidates = [];
  const seen = new Set();
  const selector = [
    'a[href]',
    'button',
    'input',
    'textarea',
    'select',
    '[contenteditable="true"]',
    '[contenteditable=""]',
    '[role="button"]',
    '[role="link"]',
    '[role="textbox"]',
    '[role="tab"]',
    '[role="menuitem"]',
    '[role="option"]',
    '[data-e2e]',
  ].join(',');

  for (const el of document.querySelectorAll(selector)) {
    if (seen.has(el)) continue;
    if (!isVisible(el)) continue;
    seen.add(el);
    candidates.push(el);
    if (candidates.length > maxCount) break;
  }

  const overlay = document.createElement('div');
  overlay.id = '__af_som_overlay__';
  overlay.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';

  const items = [];
  candidates.slice(0, maxCount).forEach((el, i) => {
    const id = i + 1;
    el.setAttribute('data-af-som', String(id));
    const r = el.getBoundingClientRect();

    if (annotate) {
      const badge = document.createElement('div');
      badge.textContent = String(id);
      const top = Math.max(0, Math.min(vh - 18, r.top));
      const left = Math.max(0, Math.min(vw - 24, r.left));
      badge.style.cssText = [
        'position:fixed',
        `top:${top}px`,
        `left:${left}px`,
        'background:#dc2626',
        'color:#ffffff',
        'font:bold 11px/14px monospace',
        'padding:1px 4px',
        'border-radius:4px',
        'border:1px solid #ffffff',
        'box-shadow:0 1px 2px rgba(0,0,0,0.45)',
      ].join(';');
      overlay.appendChild(badge);
    }

    const tag = (el.tagName || '').toLowerCase();
    const role = el.getAttribute('role') || '';
    const aria = el.getAttribute('aria-label') || '';
    const placeholder = el.getAttribute('placeholder') || '';
    const editable = tag === 'input' || tag === 'textarea' || el.isContentEditable;
    const txt = editable ? '' : (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const escAttr = (v) => String(v).replace(/\\/g, '\\\\').replace(/"/g, '\\"');
    let selectorHint = '';
    const elId = el.getAttribute('id') || '';
    const dataE2e = el.getAttribute('data-e2e') || '';
    const elName = el.getAttribute('name') || '';
    if (elId && !/^\d+$/.test(elId) && !elId.includes(':')) {
      selectorHint = `#${elId}`;
    } else if (dataE2e) {
      selectorHint = `[data-e2e="${escAttr(dataE2e)}"]`;
    } else if (elName) {
      selectorHint = `${tag}[name="${escAttr(elName)}"]`;
    } else if (aria) {
      selectorHint = `${tag}[aria-label="${escAttr(aria)}"]`;
    } else if (placeholder) {
      selectorHint = `${tag}[placeholder="${escAttr(placeholder)}"]`;
    } else if (txt && txt.length <= 24 && !txt.includes('"') && !txt.includes("'")) {
      selectorHint = `${tag}:has-text("${txt}")`;
    }
    items.push({
      id,
      tag,
      disabled: el.matches(':disabled,[aria-disabled="true"]') || undefined,
      focused: el === document.activeElement || undefined,
      checked: el.getAttribute('aria-checked') ?? (el.checked ? 'true' : undefined),
      selected: el.getAttribute('aria-selected') ?? undefined,
      pressed: el.getAttribute('aria-pressed') ?? undefined,
      expanded: el.getAttribute('aria-expanded') ?? undefined,
      dialog: !!el.closest('dialog,[role="dialog"],[role="alertdialog"]') || undefined,
      role: role || undefined,
      type: el.getAttribute('type')?.toLowerCase() || undefined,
      text: txt || aria || undefined,
      placeholder: placeholder || undefined,
      editable: editable || undefined,
      selector_hint: selectorHint || undefined,
      cx: Math.round(r.left + r.width / 2),
      cy: Math.round(r.top + r.height / 2),
    });
  });

  if (annotate && document.body) {
    document.body.appendChild(overlay);
  }

  return {
    url: location.href,
    title: document.title,
    viewport: { width: vw, height: vh },
    scrollY: Math.round(window.scrollY || 0),
    elements: items,
    truncated: candidates.length > maxCount,
  };
}
"""

_CLEAR_SOM_OVERLAY_JS = r"""
() => {
  const prevOverlay = document.getElementById('__af_som_overlay__');
  if (prevOverlay) prevOverlay.remove();
}
"""


def observe_web_som(page: Any, *, max_elements: int = 60, include_screenshot: bool = True) -> dict[str, Any]:
    """Annotate visible interactive elements with `[data-af-som="N"]` and capture a clean viewport snapshot."""
    meta = page.evaluate(_EXTRACT_SOM_JS, [max_elements, include_screenshot])
    data_url = ""
    if include_screenshot:
        try:
            raw = page.screenshot(type="jpeg", quality=75)
            data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
        finally:
            try:
                page.evaluate(_CLEAR_SOM_OVERLAY_JS)
            except Exception:
                pass

    elements = meta.get("elements") or []
    signature = hashlib.blake2s(json.dumps(meta, sort_keys=True, ensure_ascii=False).encode(), digest_size=16).hexdigest()
    return {
        "url": meta.get("url", ""),
        "title": meta.get("title", ""),
        "viewport": meta.get("viewport") or {},
        "scrollY": meta.get("scrollY", 0),
        "elements": elements,
        "truncated": bool(meta.get("truncated")),
        "signature": signature,
        "data_url": data_url,
    }
