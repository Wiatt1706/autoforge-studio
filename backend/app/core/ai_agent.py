"""Bounded autonomous Observe -> Think -> Act -> Verify runtime agent step (`ai_agent`)."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from app.core.vision_engine import capture_to_base64_jpeg
from app.core.web_som import observe_web_som
from app.database import db
from app.engine.skill_cache import _extract_domain, save_verified_skill, try_replay_cached_skill

AGENT_SYSTEM_PROMPT = """你是运行在 Runfold 自动化引擎内部的「自主操作数字员工」。
你的职责是通过反复「观察界面 -> 执行原子动作 -> 验证结果」，可靠地达成用户指定的目标。

工作原则：
1. 优先使用页面元素编号 `element_id`（对应截图上的红色数字角标）进行 `web_click` / `web_input`，比盲猜坐标更精准。
2. 每次只执行 1 个最关键的动作，然后观察下一帧画面确认是否生效。
3. 若点击视频/作者打开了新标签页，或需要退回列表页，可使用 `web_list_tabs`、`web_switch_tab` 或 `web_back`。
4. 若涉及客户防重/台账记录，先调用 `pool_find` 判重再发消息，发送成功后再用 `pool_push` 记入台账。
5. 如果某操作没有生效（例如弹窗挡住、元素点不到、需要滚动），请尝试替代路径，禁止无限重复同一无效动作。
6. 遇到登录二维码、滑块/图形验证码、短信二次校验等风控拦截时，严禁尝试绕过，必须调用 `ask_human` 交由人工处理。
7. 一旦确认目标已完全达成（或确认不可能完成），必须立刻调用 `finish` 工具结束执行并说明结果。"""


def _build_agent_tools(*, is_web: bool, allow_human: bool, allow_pool: bool = True) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    if is_web:
        tools.extend([
            {
                "type": "function",
                "function": {
                    "name": "web_click",
                    "description": "点击当前网页中指定编号 element_id 的可交互元素（对应红色数字角标）",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "element_id": {"type": "integer", "description": "元素编号"},
                            "reason": {"type": "string", "description": "点击原因"},
                        },
                        "required": ["element_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_input",
                    "description": "向指定编号 element_id 的输入框或富文本私信框输入文本（自动拟人键入，兼容 contenteditable）",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "element_id": {"type": "integer", "description": "输入框编号"},
                            "text": {"type": "string", "description": "要输入的文本内容"},
                            "clear_before": {"type": "boolean", "description": "输入前是否清空，默认 true"},
                            "press_enter": {"type": "boolean", "description": "输入后是否按回车发送，默认 false"},
                        },
                        "required": ["element_id", "text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_scroll",
                    "description": "滚动当前网页以查看更多内容或按钮",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "direction": {"type": "string", "enum": ["down", "up"]},
                            "amount": {"type": "integer", "description": "滚动像素，默认 550"},
                        },
                        "required": ["direction"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_press_key",
                    "description": "在当前网页发送单个按键，如 Escape、Enter、Tab",
                    "parameters": {
                        "type": "object",
                        "properties": {"key": {"type": "string"}},
                        "required": ["key"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_goto",
                    "description": "跳转到指定 HTTP/HTTPS 网址",
                    "parameters": {
                        "type": "object",
                        "properties": {"url": {"type": "string"}},
                        "required": ["url"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_back",
                    "description": "浏览器后退到上一页",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_list_tabs",
                    "description": "查看当前浏览器所有打开的标签页索引、标题和 URL",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "web_switch_tab",
                    "description": "切换到指定索引或标题关键字的浏览器标签页",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "index": {"type": "integer", "description": "标签页索引（从0开始）"},
                            "match": {"type": "string", "description": "标题或URL匹配关键字"},
                        },
                    },
                },
            },
        ])
    else:
        tools.extend([
            {
                "type": "function",
                "function": {
                    "name": "desktop_click",
                    "description": "点击桌面截图中的指定像素坐标 (x, y)",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
                            "button": {"type": "string", "enum": ["left", "right"]},
                            "clicks": {"type": "integer"},
                        },
                        "required": ["x", "y"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "desktop_type",
                    "description": "在当前聚焦位置输入文本",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "press_enter": {"type": "boolean"},
                        },
                        "required": ["text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "desktop_hotkey",
                    "description": "按下组合快捷键，如 ctrl+w 或 alt+tab",
                    "parameters": {
                        "type": "object",
                        "properties": {"keys": {"type": "string"}},
                        "required": ["keys"],
                    },
                },
            },
        ])

    tools.append({
        "type": "function",
        "function": {
            "name": "wait_ms",
            "description": "短暂等待页面加载或动画完成（100~10000 毫秒）",
            "parameters": {
                "type": "object",
                "properties": {"ms": {"type": "integer"}},
                "required": ["ms"],
            },
        },
    })

    if allow_pool:
        tools.extend([
            {
                "type": "function",
                "function": {
                    "name": "pool_find",
                    "description": "在多维表格中查询某字段是否已存在记录（常用于私信前判重）",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "table_name": {"type": "string", "description": "多维表名称"},
                            "field_key": {"type": "string", "description": "字段键名"},
                            "value": {"type": "string", "description": "匹配值"},
                        },
                        "required": ["table_name", "field_key", "value"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "pool_push",
                    "description": "向多维表格追加一条结构化记录（如已触达用户台账）",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "table_name": {"type": "string", "description": "多维表名称"},
                            "row": {"type": "object", "description": "行字段对象"},
                        },
                        "required": ["table_name", "row"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "set_var",
                    "description": "将提取到的结果写入当前工作流变量供后续步骤使用",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string"},
                            "value": {"type": "string"},
                        },
                        "required": ["key", "value"],
                    },
                },
            },
        ])

    if allow_human:
        tools.append({
            "type": "function",
            "function": {
                "name": "ask_human",
                "description": "遇到登录扫码、验证码、人机校验或需人工判断时，暂停并通知手机/桌面人工接管处理",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "简短标题"},
                        "prompt": {"type": "string", "description": "给操作者的说明"},
                    },
                    "required": ["title", "prompt"],
                },
            },
        })

    tools.append({
        "type": "function",
        "function": {
            "name": "finish",
            "description": "当目标已达成（或确定无法达成）时立即调用此工具结束本节点",
            "parameters": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean", "description": "是否成功达成目标"},
                    "summary": {"type": "string", "description": "结果简述"},
                    "data": {"type": "object", "description": "可选：提取到的结构化数据"},
                },
                "required": ["success", "summary"],
            },
        },
    })
    return tools


def run_bounded_agent(
    ctx: Any,
    *,
    goal: str,
    raw_goal: str = "",
    success_criteria: str = "",
    scope: str = "auto",
    max_steps: int = 12,
    stagnation_limit: int = 3,
    allow_human_fallback: bool = True,
    allow_pool_access: bool = True,
    use_skill_cache: bool = True,
    model: str = "",
    window_title: str = "",
    log_fn: Optional[Callable[[str, str], None]] = None,
    hud_fn: Optional[Callable[[str], None]] = None,
    reserve_web_action: Optional[Callable[[], None]] = None,
) -> dict[str, Any]:
    """Execute a bounded Observe -> Think -> Act -> Verify loop against the live browser or desktop."""
    goal_text = str(goal or "").strip()
    if not goal_text:
        raise ValueError("AI 自主代理节点缺少 goal（目标描述）")

    cap = max(1, min(30, int(max_steps or 12)))
    stag_cap = max(2, min(8, int(stagnation_limit or 3)))
    scope_mode = str(scope or "auto").strip().lower()
    effective_raw_goal = str(raw_goal or goal_text).strip()

    history_log: list[dict[str, Any]] = []
    recorded_actions: list[dict[str, Any]] = []
    last_sig = ""
    stagnant_count = 0
    total_tokens = 0
    start_domain = ""
    desktop_snap_meta: dict[str, Any] = {}
    current_elements: dict[int, dict[str, Any]] = {}

    def _log(msg: str, level: str = "info") -> None:
        if log_fn:
            log_fn(msg, level)

    if use_skill_cache:
        cached_res = try_replay_cached_skill(
            ctx,
            raw_goal=effective_raw_goal,
            scope=scope_mode,
            reserve_web_action=reserve_web_action,
            log_fn=_log,
        )
        if cached_res is not None:
            return cached_res

    def _has_web_page() -> bool:
        if scope_mode == "desktop":
            return False
        page = getattr(ctx.web, "_page", None)
        if page is not None:
            return True
        if scope_mode == "web":
            ctx.web._ensure_page()
            return getattr(ctx.web, "_page", None) is not None
        return False

    def _observe() -> tuple[bool, str, str, str]:
        nonlocal desktop_snap_meta, current_elements, start_domain
        if _has_web_page():
            page = ctx.web._ensure_page()
            obs = observe_web_som(page, max_elements=60, include_screenshot=True)
            elems = obs.get("elements") or []
            current_elements = {int(el["id"]): el for el in elems if isinstance(el, dict) and "id" in el}
            if not start_domain:
                start_domain = _extract_domain(obs.get("url", ""))
            elements_json = json.dumps(elems[:50], ensure_ascii=False)
            text = (
                f"当前网页 URL: {obs['url']}\n"
                f"页面标题: {obs['title']}\n"
                f"可交互元素列表 (编号对应截图红标):\n{elements_json}"
            )
            return True, text, obs["data_url"], obs["signature"]

        current_elements = {}

        snap = capture_to_base64_jpeg(window_title=window_title, max_width=1440, quality=80)
        desktop_snap_meta = snap
        img_w = int(snap["orig_width"] * snap["scale"])
        img_h = int(snap["orig_height"] * snap["scale"])
        text = f"当前桌面截图尺寸: {img_w}x{img_h} 像素（窗口过滤: {window_title or '全屏'}）"
        sig = f"desktop|{img_w}x{img_h}|{window_title}"
        return False, text, snap["data_url"], sig

    def _exec_tool(name: str, args: dict[str, Any], is_web: bool) -> dict[str, Any]:
        if name == "finish":
            return {
                "_finish": True,
                "success": bool(args.get("success", False)),
                "summary": str(args.get("summary") or ""),
                "data": args.get("data") if isinstance(args.get("data"), dict) else {},
            }

        if name == "wait_ms":
            ms = max(100, min(10000, int(args.get("ms") or 1000)))
            ctx.sleep(ms / 1000.0)
            return {"ok": True, "waited_ms": ms}

        if name == "ask_human":
            if not allow_human_fallback:
                return {"ok": False, "error": "当前节点未开启人工接管兜底"}
            title = str(args.get("title") or "AI 需要人工协助")
            prompt = str(args.get("prompt") or "请处理当前页面阻塞（如登录/验证码）后继续")
            _log(f"🙋 AI 请求人工协助：{title}", "warn")
            res = ctx.approval.request(
                title=title,
                prompt=prompt,
                approval_type="remote_takeover",
                capture_mode="full_screen",
                timeout_sec=300,
            )
            return {"ok": True, "human_result": res}

        if name == "pool_find":
            tname = str(args.get("table_name") or "").strip()
            fkey = str(args.get("field_key") or "").strip()
            val = args.get("value", "")
            matches = db.find_pool_rows(tname, field_ident=fkey, value=val, limit=1)
            return {"ok": True, "found": bool(matches), "row": matches[0] if matches else None}

        if name == "pool_push":
            tname = str(args.get("table_name") or "").strip()
            row = args.get("row")
            if not tname or not isinstance(row, dict):
                return {"ok": False, "error": "table_name 与 row(对象) 必填"}
            res = db.push_pool_items(tname, [row], summary=True)
            return {"ok": True, "added": res["added"], "table": res["pool"]["name"]}

        if name == "set_var":
            k = str(args.get("key") or "").strip()
            if not k:
                return {"ok": False, "error": "key 不能为空"}
            if hasattr(ctx, "vars") and isinstance(ctx.vars, dict):
                ctx.vars[k] = args.get("value", "")
            return {"ok": True, "key": k}

        if is_web:
            if reserve_web_action and name in ("web_click", "web_input", "web_scroll", "web_goto", "web_back"):
                reserve_web_action()
            if name == "web_click":
                eid = int(args.get("element_id"))
                ctx.web.click(f'[data-af-som="{eid}"]', timeout_ms=6000)
                return {"ok": True, "clicked_element": eid}
            if name == "web_input":
                eid = int(args.get("element_id"))
                txt = str(args.get("text") or "")
                ctx.web.input_text(
                    f'[data-af-som="{eid}"]',
                    txt,
                    input_mode="type",
                    clear_before=bool(args.get("clear_before", True)),
                    press_enter=bool(args.get("press_enter", False)),
                    timeout_ms=6000,
                )
                return {"ok": True, "input_element": eid, "length": len(txt)}
            if name == "web_scroll":
                direction = str(args.get("direction") or "down")
                amt = max(100, min(2000, int(args.get("amount") or 550)))
                delta = amt if direction == "down" else -amt
                ctx.web.scroll(delta_y=delta)
                return {"ok": True, "scrolled": delta}
            if name == "web_press_key":
                key = str(args.get("key") or "Enter")
                page = ctx.web._ensure_page()
                page.keyboard.press(key)
                return {"ok": True, "pressed": key}
            if name == "web_goto":
                url = str(args.get("url") or "").strip()
                ctx.web.goto(url)
                return {"ok": True, "url": url}
            if name == "web_back":
                page = ctx.web._ensure_page()
                page.go_back(wait_until="domcontentloaded", timeout=8000)
                return {"ok": True, "url": page.url}
            if name == "web_list_tabs":
                return {"ok": True, "tabs": ctx.web.list_tabs()}
            if name == "web_switch_tab":
                idx = args.get("index")
                match = str(args.get("match") or "")
                switched = ctx.web.switch_tab(
                    match=match,
                    index=int(idx) if idx is not None else None,
                )
                return {"ok": True, **switched}
        else:
            if name == "desktop_click":
                scale = float(desktop_snap_meta.get("scale") or 1.0)
                off_x = int(desktop_snap_meta.get("offset_x") or 0)
                off_y = int(desktop_snap_meta.get("offset_y") or 0)
                abs_x = int(round(float(args.get("x", 0)) / scale)) + off_x
                abs_y = int(round(float(args.get("y", 0)) / scale)) + off_y
                ctx.mouse.click(
                    abs_x,
                    abs_y,
                    button=str(args.get("button") or "left"),
                    clicks=int(args.get("clicks") or 1),
                )
                return {"ok": True, "x": abs_x, "y": abs_y}
            if name == "desktop_type":
                txt = str(args.get("text") or "")
                ctx.input.type(txt, press_enter=bool(args.get("press_enter", False)))
                return {"ok": True, "length": len(txt)}
            if name == "desktop_hotkey":
                keys = str(args.get("keys") or "")
                ctx.keyboard.hotkey(keys)
                return {"ok": True, "keys": keys}

        return {"ok": False, "error": f"不支持的动作: {name}"}

    for step_idx in range(1, cap + 1):
        ctx._stop_checker()
        is_web, obs_text, data_url, sig = _observe()

        if sig == last_sig:
            stagnant_count += 1
        else:
            stagnant_count = 0
        last_sig = sig

        stagnation_note = ""
        if stagnant_count >= stag_cap:
            stagnation_note = (
                f"\n⚠️ 警告：界面已连续 {stagnant_count} 步无明显变化。"
                "请勿重复之前相同操作，请换其他入口/滚动查找/调用 ask_human 或 finish(success=false) 退出。"
            )

        trace_lines = "\n".join(
            f"第{h['step']}步: 调用 {h['tool']}({json.dumps(h['args'], ensure_ascii=False)}) -> {json.dumps(h['result'], ensure_ascii=False)[:180]}"
            for h in history_log[-8:]
        )

        prompt_parts: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"【目标】{goal_text}\n"
                    + (f"【完成标准】{success_criteria}\n" if success_criteria else "")
                    + f"【步数预算】当前第 {step_idx}/{cap} 步\n"
                    + (f"【已执行轨迹】\n{trace_lines}\n" if trace_lines else "")
                    + f"\n【当前观察】\n{obs_text}{stagnation_note}\n\n请选择下一步工具调用。"
                ),
            }
        ]
        if data_url:
            prompt_parts.append({"type": "image_url", "image_url": {"url": data_url}})

        tools = _build_agent_tools(is_web=is_web, allow_human=allow_human_fallback, allow_pool=allow_pool_access)
        if hud_fn:
            hud_fn(f"🤖 AI 第 {step_idx}/{cap} 步 · 思考观察中")
        resp = ctx.ai.chat_with_tools(
            [
                {"role": "system", "content": AGENT_SYSTEM_PROMPT},
                {"role": "user", "content": prompt_parts},
            ],
            tools=tools,
            model=model,
            use_vision=bool(data_url),
            tool_choice="required" if step_idx < cap else "auto",
            temperature=0.1,
            timeout_sec=90.0,
            max_tokens=1000,
        )

        usage = resp.get("usage") or {}
        if isinstance(usage, dict):
            total_tokens += int(usage.get("total_tokens") or 0)

        calls = resp.get("tool_calls") or []
        if not calls:
            return {
                "success": False,
                "summary": resp.get("content") or "模型未返回可执行工具动作",
                "steps_used": step_idx,
                "tokens_used": total_tokens,
                "cache_hit": False,
                "data": {},
                "history": history_log,
            }

        # Execute the primary tool call for this observation frame
        tc = calls[0]
        tname = tc["name"]
        targs = tc["arguments"]
        try:
            res = _exec_tool(tname, targs, is_web)
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}

        if res.get("_finish"):
            if res["success"] and use_skill_cache and start_domain and recorded_actions:
                save_verified_skill(
                    domain=start_domain,
                    raw_goal=effective_raw_goal,
                    rendered_goal=goal_text,
                    vars_map=getattr(ctx, "vars", {}) or {},
                    actions=recorded_actions,
                    sample_data=res.get("data") or {},
                )
            _log(
                f"🤖 AI 代理结束（{'成功' if res['success'] else '未达成'}，共 {step_idx} 步）：{res['summary']}",
                "success" if res["success"] else "warn",
            )
            return {
                "success": bool(res["success"]),
                "summary": res["summary"],
                "steps_used": step_idx,
                "tokens_used": total_tokens,
                "cache_hit": False,
                "data": res.get("data") or {},
                "history": history_log,
            }

        if is_web and res.get("ok"):
            if tname in ("web_click", "web_input"):
                eid = int(targs.get("element_id") or 0)
                sel_hint = (current_elements.get(eid) or {}).get("selector_hint") or ""
                recorded_actions.append({"tool": tname, "selector_hint": sel_hint, **targs})
            else:
                recorded_actions.append({"tool": tname, **targs})

        _log(f"🤖 AI 第 {step_idx}/{cap} 步：{tname} -> {str(res)[:120]}", "info")
        if hud_fn:
            hud_fn(f"🤖 AI 第 {step_idx}/{cap} 步 · {tname}")
        history_log.append({"step": step_idx, "tool": tname, "args": targs, "result": res})

        if stagnant_count >= stag_cap + 1:
            return {
                "success": False,
                "summary": f"连续 {stagnant_count} 步界面无进展，已触发防死循环熔断",
                "steps_used": step_idx,
                "tokens_used": total_tokens,
                "cache_hit": False,
                "data": {},
                "history": history_log,
            }

    return {
        "success": False,
        "summary": f"已达最大尝试步数上限 ({cap} 步) 仍未确认达成目标",
        "steps_used": cap,
        "tokens_used": total_tokens,
        "cache_hit": False,
        "data": {},
        "history": history_log,
    }
