"""AI Skill & Selector Cache: turns repeated AI explorations into fast deterministic replays with AI self-healing."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from app.core.run_context import _TEMPLATE_RE, _lookup_path, render_template
from app.database import db


def _normalize_goal_key(raw_goal: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(raw_goal or "").strip())
    if len(cleaned) <= 120:
        return cleaned
    digest = hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:12]
    return f"{cleaned[:80]}#{digest}"


def _extract_domain(url: str) -> str:
    try:
        return (urlsplit(str(url or "")).hostname or "").lower()
    except Exception:
        return ""


def _parameterize_text(raw_txt: str, raw_goal: str, vars_map: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    """
    Detect whether `raw_txt` equals or embeds one or more `{{var}}` values from `raw_goal` / `vars_map`.
    Returns `(exact_var_ref, text_template)`.
    """
    txt = str(raw_txt or "")
    if not txt or not vars_map:
        return None, None

    # 1. Exact match against expressions present in raw_goal
    candidates: list[tuple[str, str]] = []
    for m in _TEMPLATE_RE.finditer(raw_goal or ""):
        expr = m.group(1).strip()
        if expr.startswith(("secret.", "env.")):
            continue
        val = _lookup_path(expr, vars_map, {})
        if val is None:
            continue
        sval = str(val)
        if not sval:
            continue
        if sval == txt:
            return expr, None
        if len(sval) >= 2 and sval in txt:
            candidates.append((expr, sval))

    # 2. Substring replacement (longest value first) for composed strings like "2026 {{row.car_model}}"
    if candidates:
        candidates.sort(key=lambda pair: len(pair[1]), reverse=True)
        templated = txt
        changed = False
        for expr, sval in candidates:
            if sval in templated:
                templated = templated.replace(sval, "{{" + expr + "}}")
                changed = True
        if changed:
            return None, templated

    return None, None


def try_replay_cached_skill(
    ctx: Any,
    *,
    raw_goal: str,
    scope: str,
    reserve_web_action: Optional[Callable[[], None]] = None,
    log_fn: Optional[Callable[[str, str], None]] = None,
) -> Optional[dict[str, Any]]:
    """Attempt fast deterministic replay of a previously AI-verified web action sequence."""
    if scope == "desktop":
        return None
    page = getattr(getattr(ctx, "web", None), "_page", None)
    if page is None:
        return None

    try:
        domain = _extract_domain(page.url)
    except Exception:
        domain = ""
    if not domain:
        return None

    goal_key = _normalize_goal_key(raw_goal)
    scope_key = f"web:{domain}"
    try:
        entry = db.lookup_skill_cache(scope_key, goal_key)
    except Exception:
        return None
    if not entry:
        return None

    # Skip degraded cache entries whose recent failure rate exceeds hits
    hits = int(entry.get("hit_count") or 0)
    fails = int(entry.get("fail_count") or 0)
    if fails >= 3 and fails > hits:
        return None

    actions = (entry.get("meta") or {}).get("actions") or []
    if not actions or not isinstance(actions, list):
        return None

    vars_map = getattr(ctx, "vars", {}) or {}
    executed: list[dict[str, Any]] = []
    try:
        for idx, act in enumerate(actions, 1):
            if hasattr(ctx, "_stop_checker") and ctx._stop_checker:
                ctx._stop_checker()
            kind = act.get("action")
            sel = str(act.get("selector") or "").strip()
            if kind == "web_click":
                if not sel:
                    raise RuntimeError("cached selector empty")
                if reserve_web_action:
                    reserve_web_action()
                ctx.web.click(sel, timeout_ms=4500)
                executed.append({"step": idx, "tool": "cache_click", "selector": sel})
            elif kind == "web_input":
                if not sel:
                    raise RuntimeError("cached selector empty")
                var_ref = act.get("var_ref")
                text_tpl = act.get("text_template")
                if var_ref:
                    val = _lookup_path(str(var_ref), vars_map, {})
                    if val is None:
                        raise RuntimeError(f"missing template var {var_ref}")
                    txt = str(val)
                elif text_tpl:
                    txt = str(render_template(str(text_tpl), vars_map, {}))
                else:
                    txt = str(act.get("text") or "")
                if reserve_web_action:
                    reserve_web_action()
                ctx.web.input_text(
                    sel,
                    txt,
                    input_mode="type",
                    clear_before=bool(act.get("clear_before", True)),
                    press_enter=bool(act.get("press_enter", False)),
                    timeout_ms=4500,
                )
                executed.append({"step": idx, "tool": "cache_input", "selector": sel})
            elif kind == "web_scroll":
                if reserve_web_action:
                    reserve_web_action()
                delta_y = int(act.get("delta_y") or 550)
                ctx.web.scroll(delta_y=delta_y)
                executed.append({"step": idx, "tool": "cache_scroll", "delta_y": delta_y})
            elif kind == "web_press_key":
                key = str(act.get("key") or "Enter")
                ensured = ctx.web._ensure_page()
                ensured.keyboard.press(key)
                executed.append({"step": idx, "tool": "cache_key", "key": key})
            elif kind == "wait_ms":
                ms = max(100, min(5000, int(act.get("ms") or 500)))
                ctx.sleep(ms / 1000.0)
            else:
                raise RuntimeError(f"unsupported cached action {kind}")

        db.record_skill_cache_outcome(entry["id"], True)
        if log_fn:
            log_fn(f"⚡ 命中 AI 经验缓存 ({domain})，免推理快速完成 {len(executed)} 个动作", "success")
        return {
            "success": True,
            "summary": "命中 AI 经验缓存并高速完成",
            "steps_used": 0,
            "tokens_used": 0,
            "cache_hit": True,
            "data": (entry.get("meta") or {}).get("sample_data") or {},
            "history": executed,
        }
    except Exception as exc:
        try:
            db.record_skill_cache_outcome(entry["id"], False)
        except Exception:
            pass
        if log_fn:
            log_fn(f"⚡ 经验缓存未命中 ({exc})，自动切回 AI 自主探索自愈...", "info")
        return None


def save_verified_skill(
    *,
    domain: str,
    raw_goal: str,
    rendered_goal: str,
    vars_map: dict[str, Any],
    actions: list[dict[str, Any]],
    sample_data: Optional[dict[str, Any]] = None,
) -> None:
    """Persist a clean sequence of selector-backed web actions for zero-token future replays."""
    if not domain or not raw_goal or not actions:
        return
    cache_actions: list[dict[str, Any]] = []
    for act in actions:
        kind = act.get("tool")
        if kind not in ("web_click", "web_input", "web_scroll", "web_press_key", "wait_ms"):
            return
        if kind in ("web_click", "web_input"):
            sel = str(act.get("selector_hint") or "").strip()
            if not sel:
                return
            item: dict[str, Any] = {"action": kind, "selector": sel}
            if kind == "web_input":
                raw_txt = str(act.get("text") or "")
                exact_ref, text_tpl = _parameterize_text(raw_txt, raw_goal, vars_map) if raw_goal != rendered_goal else (None, None)
                if exact_ref:
                    item["var_ref"] = exact_ref
                elif text_tpl:
                    item["text_template"] = text_tpl
                else:
                    item["text"] = raw_txt
                item["clear_before"] = bool(act.get("clear_before", True))
                item["press_enter"] = bool(act.get("press_enter", False))
            cache_actions.append(item)
        elif kind == "web_scroll":
            direction = str(act.get("direction") or "down")
            amt = max(100, min(2000, int(act.get("amount") or 550)))
            delta_y = amt if direction == "down" else -amt
            cache_actions.append({"action": "web_scroll", "delta_y": delta_y})
        elif kind == "web_press_key":
            cache_actions.append({"action": "web_press_key", "key": str(act.get("key") or "Enter")})
        elif kind == "wait_ms":
            cache_actions.append({"action": "wait_ms", "ms": int(act.get("ms") or 500)})

    if not cache_actions or len(cache_actions) > 10:
        return

    goal_key = _normalize_goal_key(raw_goal)
    scope_key = f"web:{domain}"
    try:
        db.save_skill_cache(
            scope_key=scope_key,
            goal_key=goal_key,
            domain=domain,
            selector=cache_actions[0].get("selector", ""),
            action_kind=cache_actions[0]["action"],
            meta={"actions": cache_actions, "sample_data": sample_data or {}},
        )
    except Exception:
        pass
