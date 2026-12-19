"""Conversational AI Architect orchestrating tables, full SDK workflows, and schedules."""
from __future__ import annotations

from typing import Any, Callable, Optional

from app.core.ai_bridge import AIBridge
from app.core.ai_tools import TABLE_TOOLS, ArchitectToolkit, serialize_artifacts
from app.core.intent_router import route_intent
from app.core.operation_training import coach_prompt
from app.core.sensory_motor import get_sensory_motor

ARCHITECT_SYSTEM_PROMPT = """你是 Runfold（自动化数字员工工作站）内置的统一「智能对话助手与数字员工大脑」。
用户只有一个聊天/语音入口，无需切换模式。你需要**结合上下文、当前活动窗口与已有流程/数据池，自己判断用户意图**并选择最合适的工具：

1. **立即执行一次性任务（不建废流程）**：`execute_now`（适合“帮我打开/点一下/查一下/发给某人”等临时操作，支持结构优先省成本模式与后台静默触发）
2. **查看、创建或关联多维数据池**：`list_tables`, `get_table_rows`, `create_table`, `add_table_rows`, `link_tables`
3. **查看已有流程或创建子流程**：`list_workflows`, `get_workflow_detail`, `create_subworkflow`
4. **编排/修改/追加长期可复用工作流**：`compile_workflow_script`（自动校验并返回可视化步骤）
5. **规划或创建定时任务**：`plan_schedule`
6. **记住用户习惯/规则（非密钥）**：`save_memory`
7. **设备录制、静态预演与量化优化**：`start_recording`, `stop_recording`, `run_workflow_dry_run`, `get_run_report`, `analyze_workflow_metrics`
"""

SDK_PROMPT = """
### Runfold Python SDK (`ctx.*`) 编写规范：
- 连接浏览器（保留本机登录态）：`ctx.web.connect(mode='cdp', cdp_url='http://127.0.0.1:9222', channel='chrome', headless=False)`
- 打开网页：`ctx.web.goto('https://www.douyin.com', wait_until='domcontentloaded')`
- 遍历多维表格：`for row in ctx.iter_pool('目标车型与话术', max_items=50):`（内部可用 `{{row.字段key}}`）
- 遍历网页列表卡片：`for card in ctx.iter_list(source_mode='web_cards', selector='...', max_items=20, auto_scroll=True):`
- 用户要求可靠消费时，仅在一次消费表使用 ctx.iter_pool('任务', max_items=50, reliable_consume=True)。在循环内检查实际完成结果，失败时抛错。待核对行由用户确认，请勿自动释放、重置或重做。
- 查询多维表判重：`ctx.vars['seen'] = ctx.pool.find('已触达线索', 'user_id', '{{card_text}}', op='eq')`
- 写入多维表行：`ctx.pool.push('已触达线索', {'user_id': '{{card_text}}', 'car_model': '{{row.car_model}}', 'status': '已私信'})`
- 条件判断：`if ctx.check_var('seen_found', op='equals', target='False'):`
- 人工接管兜底（登录/验证码）：`ctx.vars['login_ok'] = ctx.approval.request(title='请扫码登录', prompt='完成后点击继续', approval_type='remote_takeover', capture_mode='full_screen')`
- AI 文本推理/改写话术：`ctx.vars['dm_text'] = ctx.ai.ask('根据话术模板微调一句自然私信：{{row.script}}', expect_json=False)`
- AI 自主尝试执行节点（应对动态/易改版页面）：
  `ctx.vars['res'] = ctx.ai.agent('在当前页面搜索车型 {{row.car_model}}，筛选今天发布的内容并进入用户主页发送私信：{{dm_text}}', success_criteria='私信发送成功提示出现', scope='web', max_steps=15, allow_human_fallback=True)`
- 调用子流程（支持互相调用与参数传递）：`ctx.vars['sub_res'] = ctx.call_workflow('wf_xxx', {'car_model': '{{row.car_model}}'})`
- 日志与等待：`ctx.log('...')`、`ctx.sleep(2.0)`
"""

ARCHITECT_SYSTEM_PROMPT += SDK_PROMPT + """
### 语境决策规则（核心！）：
1. **分清“立即做一次”还是“沉淀为流程+数据池”**：
   - 仅当用户想马上操作当前界面/打开网页查一次、且没有周期/批量/复用要求时，优先用 `execute_now` 直接帮用户干完，不要创建一次性废流程污染列表。
   - 若涉及每天/定时/批量遍历/线索去重台账/长期复用，优先建好结构化多维数据池（`create_table` + 合适时 `link_tables`）并用 `compile_workflow_script` 编译流程。
2. **在当前流程后加步骤 / 选中步骤后插入**：若已有绑定流程且用户说“在后面加上… / 追加… / 接着…”，调用 `compile_workflow_script(..., apply_mode='append_current')`，脚本中只写**新增的步骤**；若需改写中间某步、包进循环或重排，则基于当前脚本改写完整版并传 `apply_mode='replace_current'`。
3. **生成子流程并在流程中调用**：若用户说“拆一个子流程 / 为当前流程生成一个 XX 子流程”，或逻辑适合模块化复用：
   - 先调用 `create_subworkflow` 创建子流程拿到 `workflow_id`；
   - 若绑定了当前流程且上下文需要调用它，再调用 `compile_workflow_script` 在当前流程中插入 `ctx.call_workflow('<workflow_id>', {...})`。
4. **创建全新独立流程**：若在首页提问，或用户明确说“帮我新建一个单独的流程…”，传 `apply_mode='create_new'`。
5. **混合架构优先**：外层用确定性步骤管理多维表与去重；面对易变网页页面用 `ctx.ai.agent(...)` 并开启 `allow_human_fallback=True` 应对登录和验证码（严禁尝试绕过验证码）。
6. 编写脚本后必须调用工具校验通过；若编译报错，根据报错立即修正重试。
7. 若用户提到定时执行（如每天几点、每隔多久），调用 `plan_schedule`。
8. 用户要求试跑或预演时，只查询已有流程并用 run_workflow_dry_run 静态检查。禁止同时录制、建表、写入或创建定时任务。预演不运行流程，不产生 run_id，不能说明运行成功，也不能用历史记录代替本次结果。真实运行需用户在工作台或手机端启动。
9. 只有用户明确要求开始或停止录制时才调用对应工具。只使用本次提供的工具。
10. 最终用清晰简洁的中文向用户汇报你判断的意图以及实际执行结果、创建的表/子流程/步骤变更/定时规则。"""

RUNO_DRAFT_PROMPT = """你是 Runfold 的 Runo 助手。本轮只能查询或在内存中设计草稿。
根据用户明确描述和对话中的重复工作，找出每次不同的输入、固定操作、判断条件、完成标志和需要人确认的环节。
只咨询时正常回答。缺少关键细节就先问一个具体问题，不编造账号、网址、文件路径、选择器或业务数据。
要求建立台账或数据池时调用 propose_table 设计一张空表，禁止填充样例行。字段使用简洁英文或拼音 field_key。
要求把批量或重复工作做成流程时，先用 list_tables 查可复用的表。需要新表时先 propose_table，再在同一轮
用 compile_workflow_script 校验包含 ctx.iter_pool('精确表名', max_items=50) 或 ctx.pool.* 的流程。
逐行读取时使用 {{row.field_key}}。写入表格使用字典及已定义的字段键。只需要流程时可直接编译。
每次最多提议一张新表和一个新流程。工作流 apply_mode 固定 create_new。工具返回错误时请修正并重试。
禁止真实操作、启动录制、保存、定时、发送或运行。说明哪些工作可以复用，哪些需要用户核对。
不要宣称已建表或已执行。只有用户在卡片确认后才会保存，运行还需要另行确认。
""" + SDK_PROMPT


def run_architect(
    prompt: str,
    *,
    history: Optional[list[dict[str, str]]] = None,
    existing_workflow_id: str = "",
    existing_workflow_name: str = "",
    existing_script_code: str = "",
    selected_step_hint: str = "",
    allow_mutations: bool = True,
    draft_mode: bool = False,
    ask_bridge: Optional[AIBridge] = None,
    tool_loop_fn: Optional[Callable[..., dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Run multi-turn Tool-Use AI Architect bound to optional workflow context."""
    user_prompt = str(prompt or "").strip()
    if not user_prompt:
        raise ValueError("请描述需要搭建或修改的内容")

    system = RUNO_DRAFT_PROMPT if draft_mode else ARCHITECT_SYSTEM_PROMPT + coach_prompt(user_prompt, "architect")
    if not allow_mutations and not draft_mode:
        system += (
            "\n本次为只读对话。可以查询信息、静态预演或生成流程草稿。"
            "不要尝试操控电脑、保存或运行任务，不得声称已执行。"
            "需要执行时，引导用户在流程列表预览并确认。"
        )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for turn in (history or [])[-6:]:
        u = str(turn.get("user") or "").strip()
        a = str(turn.get("assistant") or "").strip()
        if u:
            messages.append({"role": "user", "content": u[:800]})
        if a:
            messages.append({"role": "assistant", "content": a[:800]})

    has_bound = bool(existing_workflow_id.strip() or existing_workflow_name.strip() or existing_script_code.strip())
    truncated = len(existing_script_code.strip()) > 6000
    context_lines: list[str] = []
    if has_bound:
        context_lines.append(
            f"【当前绑定流程】名称：{existing_workflow_name or '未命名'}"
            + (f"（ID: {existing_workflow_id}）" if existing_workflow_id else "")
        )
        if selected_step_hint.strip():
            context_lines.append(f"【当前选中步骤】{selected_step_hint.strip()}")
        if truncated:
            context_lines.append("当前脚本超过上下文限制，只可追加步骤或创建独立草稿，禁止替换现有流程。")
        if existing_script_code.strip():
            context_lines.append(f"【当前流程脚本】\n```python\n{existing_script_code.strip()[:6000]}\n```")
        else:
            context_lines.append("【当前流程状态】暂无步骤（空流程）")

    snapshot = None
    if tool_loop_fn is None and not draft_mode:
        try:
            snapshot = get_sensory_motor().capture_context_snapshot(user_prompt)
            snap_text = snapshot.to_prompt_text()
            if snap_text:
                context_lines.append(snap_text)
        except Exception:
            snapshot = None

    bridge = ask_bridge or (AIBridge() if tool_loop_fn is None else None)
    decision = route_intent(
        user_prompt,
        snapshot,
        has_bound_workflow=has_bound,
        bridge=bridge if tool_loop_fn is None and not draft_mode else None,
    )
    if tool_loop_fn is None and not draft_mode:
        context_lines.append(
            f"【快脑路由建议】通道={decision.lane} | 感知={decision.perception_mode} | "
            f"风险={decision.risk_tier} | 建议原因={decision.reason}"
        )

    context_prefix = ("\n".join(context_lines) + "\n\n【用户指令】\n") if context_lines else ""
    messages.append({"role": "user", "content": context_prefix + user_prompt})

    agent_bridge = None
    if bridge is not None and not draft_mode:
        agent_bridge = AIBridge(
            base_url=bridge.base_url,
            api_key=bridge.api_key,
            model=bridge.model,
            vision_model=bridge.vision_model,
            fast_model=bridge.fast_model,
            stream=None,
        )
    kit = ArchitectToolkit(
        allow_mutations=allow_mutations,
        draft_mode=draft_mode,
        has_bound_workflow=has_bound,
        allow_replace=not truncated,
        stream=getattr(bridge, "stream", None) if bridge is not None else None,
        agent_bridge=agent_bridge,
    )
    if tool_loop_fn is not None:
        loop_res = tool_loop_fn(messages, kit.tools, kit.execute, max_rounds=8)
    else:
        assert bridge is not None
        loop_res = bridge.run_tool_loop(
            messages,
            kit.tools,
            kit.execute,
            max_rounds=8,
            temperature=0.15,
            timeout_sec=120.0,
            max_tokens=3200,
        )

    workflow_payload: dict[str, Any] | None = None
    if kit.compiled_workflow:
        cw = kit.compiled_workflow
        workflow_payload = {
            "name": cw["name"],
            "description": cw["description"],
            "apply_mode": cw.get("apply_mode", "create_new"),
            "steps": [s.model_dump() for s in cw["steps"]],
            "script_code": cw["script_code"],
        }

    compact_trace = [
        {
            "round": item["round"],
            "tool": item["tool"],
            "ok": bool(item["result"].get("ok", True)) if isinstance(item["result"], dict) else True,
        }
        for item in (loop_res.get("tool_trace") or [])
    ]

    # A static inspection cannot substantiate a model's claims of execution.
    reply = str(loop_res.get("content") or "").strip() or "已完成方案规划。"
    if kit.preview:
        reply = kit.preview["summary"] + kit.preview.get("error", "")
    return {
        "reply": reply,
        **({"table_draft": kit.table_draft.model_dump() if kit.table_draft else None} if draft_mode else {}),
        "preview": kit.preview,
        "route": decision.to_dict(),
        "workflow": workflow_payload,
        "execution": kit.execution_result,
        "persist_suggestion": kit.persist_suggestion,
        "artifacts": serialize_artifacts(kit),
        "tool_trace": compact_trace,
    }


TABLE_ARCHITECT_SYSTEM = """你是 Runfold 多维表格架构助手。
根据用户描述设计合理的多维表格字段结构（text/number/boolean/select/multi_select），需要多表关联时可调用 `link_tables` 建立双向关联，并通过 `create_table` 创建表和典型初始数据。
field_key 必须使用简洁的英文或拼音键名（便于流程中使用 {{row.field_key}}）。
完成后用简洁中文总结创建了哪些表和字段。"""


def generate_tables_with_ai(
    prompt: str,
    *,
    ask_bridge: Optional[AIBridge] = None,
    tool_loop_fn: Optional[Callable[..., dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Generate multidimensional tables, fields, relations, and initial rows from natural language."""
    user_prompt = str(prompt or "").strip()
    if not user_prompt:
        raise ValueError("请描述需要生成的多维表格结构与用途")

    messages = [
        {"role": "system", "content": TABLE_ARCHITECT_SYSTEM},
        {"role": "user", "content": user_prompt},
    ]
    kit = ArchitectToolkit(tools=TABLE_TOOLS)
    if tool_loop_fn is not None:
        loop_res = tool_loop_fn(messages, kit.tools, kit.execute, max_rounds=6)
    else:
        bridge = ask_bridge or AIBridge()
        loop_res = bridge.run_tool_loop(
            messages,
            kit.tools,
            kit.execute,
            max_rounds=6,
            temperature=0.15,
            timeout_sec=90.0,
            max_tokens=2400,
        )

    return {
        "reply": str(loop_res.get("content") or "").strip() or "多维表格已生成。",
        "artifacts": serialize_artifacts(kit),
        "primary_id": (kit.created_tables[0]["id"] if kit.created_tables else ""),
    }
