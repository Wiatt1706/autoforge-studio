"""Conservative replay of verified search/filter interactions. Never cache business results."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Callable
from urllib.parse import urlsplit

from app.core.run_context import _TEMPLATE_RE, _lookup_path, StopRequestedError, TakeoverRecordError
from app.core.web_engine import WebAccessRestricted
from app.database import db
from app.engine.agent_actions import AgentActions, RejectedAction


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _domain(url: str) -> str:
    parts = urlsplit(url)
    return parts.hostname or "" if parts.scheme in ("https", "http") else ""


def _target(el: dict) -> str:
    return _digest([el.get(k) for k in ("tag", "role", "type", "text", "placeholder", "selector_hint")])


def _state(frame: dict) -> str:
    # Focus, pixel offsets and transient SoM numbers alone cannot prove completion.
    items = [{k: v for k, v in e.items() if k not in ("id", "cx", "cy", "focused")} for e in frame["elements"]]
    return _digest([frame["url"], frame["title"], frame.get("scrollY", 0), items])


def _unique_target(frame: dict, target: str, kind: str) -> dict:
    matches = [el for el in frame["elements"] if _target(el) == target]
    if len(matches) != 1 or frame.get("truncated"):
        raise RejectedAction("当前页面无法唯一定位目标")
    el = matches[0]
    if not el.get("selector_hint") or el.get("dialog") or el.get("disabled"):
        raise RejectedAction("当前目标不适合自动回放")
    label = el.get("text") or el.get("placeholder") or ""
    if kind == "web_click":
        if not re.fullmatch(r"搜索|查询|筛选|排序|展开|收起|下一页|上一页|search|filter|sort|next|previous", label, re.I):
            raise RejectedAction("只复用搜索、筛选和翻页控件")
    elif el.get("tag") != "input" or not (
        el.get("type") == "search" or (
            el.get("type") in (None, "", "text") and re.search(r"搜索|检索|查询|search", label, re.I)
        )
    ):
        raise RejectedAction("只复用搜索框输入")
    return el


class WebSkill:
    """One invocation. Only complete, bounded, parameterized traces are eligible."""

    def __init__(self, raw_goal: str, variables: dict, namespace: str):
        self.key = _digest([namespace, raw_goal])
        self.raw_goal = raw_goal
        self.variables = variables
        self.refs = {m[1].strip() for m in _TEMPLATE_RE.finditer(raw_goal)}
        self.eligible = not any(k.startswith(("secret.", "env.")) for k in self.refs)
        self.actions: list[dict] = []
        self.domain = ""

    def _value(self, key: str) -> str:
        if key not in self.refs or key.startswith(("secret.", "env.")):
            raise RejectedAction("目标没有引用该变量")
        value = _lookup_path(key, self.variables, {})
        if not isinstance(value, (str, int, float)) or not str(value).strip() or not str(value).isprintable():
            raise RejectedAction("缓存变量不可用")
        return str(value)

    def _input(self, text: str) -> dict:
        # A single unambiguous slot with optional literal context supplied by the user.
        matches = []
        for ref in self.refs:
            value = self._value(ref)
            if text.count(value) == 1:
                before, _, after = text.partition(value)
                if before.strip() in self.raw_goal and after.strip() in self.raw_goal:
                    matches.append({"ref": ref, "before": before, "after": after})
        if len(matches) != 1:
            raise RejectedAction("搜索词无法唯一参数化")
        return matches[0]

    def acknowledge(self, frame: dict, name: str, args: dict) -> None:
        if not self.eligible:
            return
        if not self.actions:
            self.domain = _domain(frame["url"])
        if (not self.domain or _domain(frame["url"]) != self.domain or frame.get("truncated")
                or len(self.actions) >= 10 or name not in ("web_input", "web_click", "web_press_key", "web_scroll")):
            self.eligible = False
            return
        item = {"action": name, "state": _state(frame)}
        try:
            if name in ("web_click", "web_input"):
                el = next(e for e in frame["elements"] if e["id"] == args["element_id"])
                item["target"] = _target(el)
                _unique_target(frame, item["target"], name)
                if name == "web_input":
                    if not args.get("clear_before", True):
                        raise RejectedAction("不回放追加输入")
                    item.update(self._input(args["text"]), press_enter=args.get("press_enter", False))
            elif name == "web_press_key":
                prev = self.actions[-1] if self.actions else {}
                if args["key"] != "Enter" or prev.get("action") != "web_input" or prev.get("press_enter"):
                    raise RejectedAction("不回放独立按键")
                item["target"] = prev["target"]
                if not _unique_target(frame, item["target"], name).get("focused"):
                    raise RejectedAction("搜索框已失焦")
            else:
                item.update(direction=args["direction"], amount=args.get("amount", 550))
        except (RejectedAction, StopIteration):
            self.eligible = False
            return
        self.actions.append(item)

    def save(self, frame: dict) -> None:
        if (not self.eligible or not self.actions or frame.get("truncated")
                or _domain(frame["url"]) != self.domain):
            return
        terminal = _state(frame)
        if terminal in (self.actions[0]["state"], self.actions[-1]["state"]):
            return
        if self.refs != {s["ref"] for s in self.actions if "ref" in s}:
            return
        try:
            db.save_skill_cache(
                scope_key=f"web:v2:{self.domain}", goal_key=self.key, domain=self.domain,
                action_kind=self.actions[0]["action"],
                meta={"version": 2, "actions": self.actions, "terminal": terminal},
            )
        except Exception:
            return  # Persistence cannot turn a completed action into a retry.

    def _resolve(self, item: dict, frame: dict, previous: dict) -> dict:
        if frame.get("truncated") or _state(frame) != item["state"]:
            raise RejectedAction("页面状态与经验不一致")
        kind = item["action"]
        if kind == "web_scroll":
            return {"direction": item["direction"], "amount": item["amount"]}
        el = _unique_target(frame, item["target"], kind)
        if kind == "web_press_key":
            if (previous.get("action") != "web_input" or previous.get("press_enter")
                    or previous.get("target") != item["target"] or not el.get("focused")):
                raise RejectedAction("回车目标已变化")
            return {"key": "Enter"}
        args = {"element_id": el["id"]}
        if kind == "web_input":
            text = item["before"] + self._value(item["ref"]) + item["after"]
            if self._input(text) != {k: item[k] for k in ("before", "ref", "after")}:
                raise RejectedAction("输入模板已变化")
            args.update(text=text, press_enter=item["press_enter"])
        elif kind != "web_click":
            raise RejectedAction("缓存动作类型不支持")
        return args

    def replay(self, page: Any, actions: AgentActions, observe: Callable[[], dict], cap: int) -> dict | None:
        if not self.eligible or not isinstance(page.url, str):
            return None
        domain = _domain(page.url)
        if not domain:
            return None
        try:
            entry = db.lookup_skill_cache(f"web:v2:{domain}", self.key)
            if not entry or entry["fail_count"] >= 3 and entry["fail_count"] > entry["hit_count"]:
                return None
            meta = entry["meta"]
            steps = meta["actions"]
            if meta["version"] != 2 or not isinstance(steps, list) or not 1 <= len(steps) <= min(cap, 10):
                return None
            if self.refs != {s["ref"] for s in steps if "ref" in s}:
                return None
            for key in self.refs:
                self._value(key)
        except Exception:
            return None

        history = []
        dispatched = False
        try:
            for idx, step in enumerate(steps):
                frame = observe()
                args = self._resolve(step, frame, steps[idx - 1] if idx else {})
                try:
                    result = actions.dispatch(step["action"], args, frame)
                except RejectedAction:
                    raise
                except Exception:
                    dispatched = True  # The browser may have received the input before timing out.
                    raise
                dispatched = True
                history.append({"step": idx + 1, "tool": step["action"], "result": result})
            final = observe()
            verified = not final.get("truncated") and _state(final) == meta["terminal"]
        except (StopRequestedError, TakeoverRecordError, WebAccessRestricted):
            raise
        except Exception:
            verified = False

        try:
            db.record_skill_cache_outcome(entry["id"], verified)
        except Exception:
            pass
        if not dispatched:
            return None
        return {
            "success": verified, "cache_hit": verified, "needs_review": not verified,
            "summary": "经验回放完成，已核对当前网页状态" if verified else "经验回放结果待核对，已停止自动重试",
            "steps_used": 0, "tokens_used": 0, "history": history, "data": {},
        }
