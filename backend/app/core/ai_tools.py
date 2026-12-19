"""Platform tool registry allowing AI agents to inspect context, manage multidimensional tables, schedules, and compile workflows."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.core.code_sync import python_to_steps, steps_to_python
from app.core.rehearsal import preview_workflow
from app.core.runner import runner
from app.core.scheduler import schedule_manager, validate_schedule
from app.core.workspace_drafts import TableDraft, WorkflowDraft, check_table_reference, validate_step_count
from app.database import db
from app.models import (
    DataFieldCreate,
    DataPoolCreate,
    FieldType,
    ScheduleCreate,
    WorkflowCreate,
    WorkflowInput,
    WorkflowOutput,
    WorkflowStep,
)

VALID_FIELD_TYPES: set[str] = {
    "text", "number", "boolean", "select", "multi_select",
    "secret_ref", "link", "lookup", "rollup", "json",
}

ARCHITECT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_tables",
            "description": "查看当前系统已有的所有多维表格/数据池名称、模式、行数和字段结构（Schema）。在创建新表或引用表前优先调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_table_rows",
            "description": "查看指定多维表格的示例行数据，便于了解真实字段值格式。",
            "parameters": {
                "type": "object",
                "properties": {
                    "table_name": {"type": "string", "description": "多维表名称或 ID"},
                    "limit": {"type": "integer", "description": "返回前几条，默认 5，最多 20"},
                },
                "required": ["table_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_table",
            "description": "创建一个新的多维表格（支持字段 Schema 与初始行数据）。适合存储任务队列（如目标车型+话术）或去重/线索台账（如今日已私信用户）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "数据表名称，简洁清晰"},
                    "description": {"type": "string", "description": "用途说明"},
                    "mode": {
                        "type": "string",
                        "enum": ["consume_once", "cycle", "random"],
                        "description": "consume_once=用完即消(适合待处理任务/黑名单台账)，cycle=循环复用(适合车型配置/账号列表)，random=随机抽取",
                    },
                    "fields": {
                        "type": "array",
                        "description": "字段列定义列表",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "显示列名，如 车型关键词"},
                                "field_key": {"type": "string", "description": "英文/拼音模板引用键，如 keyword（供 {{row.keyword}} 使用）"},
                                "field_type": {
                                    "type": "string",
                                    "enum": ["text", "number", "boolean", "select", "multi_select", "json"],
                                },
                            },
                            "required": ["name", "field_key"],
                        },
                    },
                    "initial_rows": {
                        "type": "array",
                        "description": "初始行对象列表，key 使用对应 field_key",
                        "items": {"type": "object"},
                    },
                },
                "required": ["name", "mode", "fields"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_table_rows",
            "description": "向已有或刚创建的多维表格追加多行数据。",
            "parameters": {
                "type": "object",
                "properties": {
                    "table_name": {"type": "string", "description": "目标多维表名称或 ID"},
                    "rows": {
                        "type": "array",
                        "description": "待追加的行对象数组",
                        "items": {"type": "object"},
                    },
                },
                "required": ["table_name", "rows"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "link_tables",
            "description": "在两个多维表格之间建立双向关联列（Relation/Link），实现跨表关联与引用（例如：线索台账关联车型话术表、账号表关联代理IP表）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "src_table": {"type": "string", "description": "源数据表名称或 ID"},
                    "field_name": {"type": "string", "description": "关联列显示名称，如 关联车型"},
                    "field_key": {"type": "string", "description": "关联列键名，如 car_ref"},
                    "target_table": {"type": "string", "description": "目标关联表名称或 ID"},
                    "allow_multiple": {"type": "boolean", "description": "是否允许多选关联，默认 false"},
                },
                "required": ["src_table", "field_name", "target_table"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_workflows",
            "description": "列出已有工作流名称、ID 和简介，便于判断是新建、复用还是调用子流程。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_workflow_detail",
            "description": "读取指定已有工作流的完整 Python SDK 代码与步骤概况，便于在此基础上改造或升级流程。",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id_or_name": {"type": "string", "description": "工作流 ID 或精确名称"},
                },
                "required": ["workflow_id_or_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_schedules",
            "description": "列出当前已配置的定时任务。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_subworkflow",
            "description": (
                "创建一个独立、可复用的子流程并保存到系统，返回其 workflow_id。"
                "当需要把复杂逻辑拆分为子流程（或用户要求生成子流程并供当前流程调用）时先调用此工具，"
                "随后在主流程脚本里用 `ctx.call_workflow('<workflow_id>', {...})` 调用它。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "子流程名称"},
                    "description": {"type": "string", "description": "子流程功能说明"},
                    "python_code": {"type": "string", "description": "子流程的 ctx.* Python SDK 代码"},
                    "inputs": {
                        "type": "array",
                        "description": "可选：输入参数契约 [{key, type, required, desc}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string"},
                                "type": {"type": "string", "enum": ["string", "number", "boolean", "json", "any"]},
                                "required": {"type": "boolean"},
                                "desc": {"type": "string"},
                            },
                            "required": ["key"],
                        },
                    },
                    "outputs": {
                        "type": "array",
                        "description": "可选：输出变量契约 [{key, desc}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string"},
                                "desc": {"type": "string"},
                            },
                            "required": ["key"],
                        },
                    },
                },
                "required": ["name", "python_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compile_workflow_script",
            "description": (
                "把使用 Runfold Python SDK (ctx.*) 编写的自动化脚本编译校验为可视化步骤树。"
                "请根据语境设置 apply_mode："
                "append_current=仅追加新步骤到当前绑定流程末尾/选中位置；"
                "replace_current=用完整更新后的脚本替换当前绑定流程；"
                "create_new=创建一个全新独立的流程。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "工作流名称（最多48字）"},
                    "description": {"type": "string", "description": "工作流简述"},
                    "python_code": {"type": "string", "description": "ctx.* Python SDK 代码"},
                    "apply_mode": {
                        "type": "string",
                        "enum": ["auto", "replace_current", "append_current", "create_new"],
                        "description": "auto=有绑定流程时默认更新当前流程，无绑定流程时新建",
                    },
                },
                "required": ["name", "python_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plan_schedule",
            "description": (
                "根据用户语境规划或创建定时任务。当用户提到每天/每小时/工作日/定时执行时调用。"
                "若同时生成了新工作流草稿尚未保存，workflow_id 可留空，系统会在保存工作流时或确认后绑定；"
                "若指定已有 workflow_id 且 create_now=true，则直接落库创建定时任务。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "定时任务名称"},
                    "trigger_type": {"type": "string", "enum": ["cron", "interval", "once"]},
                    "cron_expr": {"type": "string", "description": "5位标准 Cron，如 '0 9 * * *' 表示每天9点"},
                    "interval_seconds": {"type": "integer", "description": "interval 模式下的间隔秒数（>=5）"},
                    "run_at": {"type": "string", "description": "once 模式下的 ISO 时间"},
                    "enabled": {"type": "boolean", "description": "默认 false（待确认后开启）或 true"},
                    "workflow_id": {"type": "string", "description": "要绑定的已有工作流 ID，新建草稿可留空"},
                    "create_now": {"type": "boolean", "description": "仅当绑定已有 workflow_id 时可直接创建"},
                },
                "required": ["name", "trigger_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_recording",
            "description": "当用户要求“开始录制/我来演练一遍”时，在本机桌面启动操作录制器并弹出悬浮控制条。",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_workflow_id": {"type": "string", "description": "可选：录制完成后自动追加到的工作流 ID"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_recording",
            "description": "停止当前正在进行的桌面录制，返回录制到的步骤数与 Python SDK 源码供后续抽象优化。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_workflow_dry_run",
            "description": "静态预演已保存工作流的步骤、循环上限和潜在影响。仅检查结构，不运行、排队或生成运行记录。不得将预演描述为执行或验证成功。",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "string", "description": "要预览的工作流 ID"},
                    "max_items": {"type": "integer", "minimum": 1, "maximum": 3, "description": "预览循环项数，默认 1。不会修改实际运行上限。"},
                },
                "required": ["workflow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_run_report",
            "description": "查询指定运行记录的状态、各步骤量化耗时（step_metrics）、错误日志与失败截图路径，用于自我诊断修复流程。",
            "parameters": {
                "type": "object",
                "properties": {
                    "run_id": {"type": "string", "description": "运行记录 ID"},
                },
                "required": ["run_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_workflow_metrics",
            "description": "查看指定工作流的历史量化执行统计（每步平均耗时、P95、成功率、重试次数、AI 步数与经验缓存命中率），找出瓶颈并做针对性优化。",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "string", "description": "工作流 ID"},
                },
                "required": ["workflow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_now",
            "description": (
                "立即在本机网页或桌面执行一次性操作任务（不保存废流程）。"
                "当用户要求马上打开页面、查个信息、点击操作或临时完成某件事，且无需建定时/批量任务时优先使用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "本次要立即完成的目标描述"},
                    "scope": {"type": "string", "enum": ["auto", "web", "desktop"], "description": "执行范围，默认 auto"},
                    "url": {"type": "string", "description": "可选：先打开的 HTTP/HTTPS 网址"},
                    "window_title": {"type": "string", "description": "可选：目标桌面窗口标题关键字"},
                    "max_steps": {"type": "integer", "description": "最大步数预算 (1-20)，默认 10"},
                    "silent_desktop": {"type": "boolean", "description": "桌面操作是否优先后台静默触发，默认 true"},
                    "vision_mode": {"type": "string", "enum": ["structure_first", "always"], "description": "结构优先省成本模式或始终截图，默认 structure_first"},
                    "suggest_name": {"type": "string", "description": "若后续用户想保存为流程时的建议名称"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_memory",
            "description": "保存用户长期习惯、业务规则或常用默认配置到记忆库（严禁保存密码、密钥或完整表行数据）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "简短英文或拼音记忆键，如 default_leads_table"},
                    "content": {"type": "string", "description": "记忆规则内容"},
                    "kind": {"type": "string", "enum": ["preference", "rule", "env"], "description": "记忆类型，默认 preference"},
                },
                "required": ["key", "content"],
            },
        },
    },
]


_READ_ONLY_NAMES = {
    "list_tables", "get_table_rows", "list_workflows", "get_workflow_detail", "list_schedules",
    "compile_workflow_script", "run_workflow_dry_run", "get_run_report", "analyze_workflow_metrics",
}
_DRAFT_TABLE_TOOL = {
    "type": "function",
    "function": {
        "name": "propose_table",
        "description": "为本轮对话提议一张空数据表，不写入数据库。field_key 使用简洁的英文或拼音标识符。",
        "parameters": TableDraft.model_json_schema(),
    },
}
_TABLE_NAMES = {"list_tables", "get_table_rows", "create_table", "add_table_rows", "link_tables"}
_ABSTRACT_NAMES = _TABLE_NAMES | {"create_subworkflow", "compile_workflow_script", "list_workflows", "get_workflow_detail"}
TABLE_TOOLS = [t for t in ARCHITECT_TOOLS if t["function"]["name"] in _TABLE_NAMES]
ABSTRACT_TOOLS = [t for t in ARCHITECT_TOOLS if t["function"]["name"] in _ABSTRACT_NAMES]


class ArchitectToolkit:
    """Stateful per-request tool executor that records created/planned platform artifacts."""

    def __init__(
        self, *, allow_mutations: bool = True, has_bound_workflow: bool = False,
        tools: list[dict[str, Any]] | None = None, allow_replace: bool = True,
        stream: Any = None, agent_bridge: Any = None, draft_mode: bool = False,
    ) -> None:
        self.allow_replace = allow_replace
        self.draft_mode = draft_mode
        self.allow_mutations = allow_mutations and not draft_mode
        self.has_bound_workflow = has_bound_workflow and not draft_mode
        self.table_draft: TableDraft | None = None
        self.stream = stream
        self.agent_bridge = agent_bridge
        available = ARCHITECT_TOOLS if tools is None else tools
        self.tools = [t for t in available if self.allow_mutations or t["function"]["name"] in _READ_ONLY_NAMES]
        if draft_mode:
            self.tools.append(_DRAFT_TABLE_TOOL)
        self._allowed_names = frozenset(t["function"]["name"] for t in self.tools)
        self.preview: dict[str, Any] | None = None
        self.created_tables: list[dict[str, Any]] = []
        self.updated_tables: list[dict[str, Any]] = []
        self.created_workflows: list[dict[str, Any]] = []
        self.created_schedules: list[dict[str, Any]] = []
        self.planned_schedules: list[dict[str, Any]] = []
        self.saved_memories: list[dict[str, Any]] = []
        self.compiled_workflow: dict[str, Any] | None = None
        self.execution_result: dict[str, Any] | None = None
        self.persist_suggestion: dict[str, Any] | None = None

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        # Providers can send undeclared tool calls. Enforce the same scope at dispatch.
        if name not in self._allowed_names:
            return {"ok": False, "error": f"当前模式不支持工具: {name}"}
        if self.preview is not None and name not in _READ_ONLY_NAMES:
            return {"ok": False, "error": "静态预演后不允许执行写入或录制操作"}
        handler = getattr(self, f"_tool_{name}", None)
        if not handler:
            return {"ok": False, "error": f"未知工具: {name}"}
        return handler(args or {})

    def _tool_list_tables(self, _: dict[str, Any]) -> dict[str, Any]:
        pools = db.list_pools()
        items = []
        for p in pools[:30]:
            items.append({
                "id": p["id"],
                "name": p["name"],
                "description": p.get("description", ""),
                "mode": p.get("mode", "consume_once"),
                "total_count": p.get("total_count", 0),
                "available_count": p.get("available_count", 0),
                "fields": [
                    {"name": f["name"], "field_key": f["field_key"], "field_type": f["field_type"]}
                    for f in (p.get("fields") or [])
                ],
            })
        return {"ok": True, "tables": items}

    def _tool_get_table_rows(self, args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("table_name") or "").strip()
        if not target:
            return {"ok": False, "error": "table_name 不能为空"}
        limit = max(1, min(20, int(args.get("limit") or 5)))
        pool = db.get_pool(target, page=1) if self.draft_mode else db.get_pool(target)
        if not pool:
            return {"ok": False, "error": f"未找到多维表: {target}"}
        rows = [
            {"id": it["id"], "status": it["status"], "value": it["value"]}
            for it in (pool.get("items") or [])[:limit]
        ]
        return {"ok": True, "table": pool["name"], "rows": rows, "total": pool.get("total_count", 0)}

    def _tool_propose_table(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            draft = TableDraft.model_validate(args)
            if self.compiled_workflow:
                check_table_reference(draft, self.compiled_workflow["steps"])
        except ValidationError as exc:
            return {"ok": False, "error": "数据表草稿无效，请核对名称、字段和空表要求。" + exc.errors()[0]["msg"]}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        self.table_draft = draft
        return {"ok": True, "table_draft": draft.model_dump(), "saved": False}

    def _tool_create_table(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读预览模式不允许直接创建数据表"}
        name = str(args.get("name") or "").strip()[:64]
        if not name:
            return {"ok": False, "error": "表名不能为空"}
        existing = db.get_pool(name)
        if existing:
            return {
                "ok": True,
                "already_exists": True,
                "table": {"id": existing["id"], "name": existing["name"], "mode": existing["mode"]},
            }
        mode = str(args.get("mode") or "consume_once")
        if mode not in ("consume_once", "cycle", "random"):
            mode = "consume_once"
        raw_fields = args.get("fields") or []
        fields: list[DataFieldCreate] = []
        for f in raw_fields[:30]:
            if not isinstance(f, dict):
                continue
            fname = str(f.get("name") or f.get("field_key") or "").strip()
            fkey = str(f.get("field_key") or fname).strip()
            ftype_raw = str(f.get("field_type") or "text").strip()
            ftype: FieldType = ftype_raw if ftype_raw in VALID_FIELD_TYPES else "text"  # type: ignore[assignment]
            if fname:
                fields.append(DataFieldCreate(name=fname, field_key=fkey, field_type=ftype))
        initial_rows = [r for r in (args.get("initial_rows") or []) if isinstance(r, dict)][:200]
        created = db.create_pool(
            DataPoolCreate(
                name=name,
                description=str(args.get("description") or "").strip()[:300],
                mode=mode,  # type: ignore[arg-type]
                fields=fields,
                initial_items=initial_rows,
            )
        )
        summary = {
            "id": created["id"],
            "name": created["name"],
            "mode": created["mode"],
            "row_count": created.get("total_count", len(initial_rows)),
            "fields": [f["field_key"] for f in (created.get("fields") or [])],
        }
        self.created_tables.append(summary)
        return {"ok": True, "table": summary}

    def _tool_add_table_rows(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许写入数据表"}
        target = str(args.get("table_name") or "").strip()
        rows = [r for r in (args.get("rows") or []) if isinstance(r, dict)][:200]
        if not target or not rows:
            return {"ok": False, "error": "table_name 和非空 rows 必填"}
        try:
            res = db.push_pool_items(target, rows, summary=True)
        except KeyError as exc:
            return {"ok": False, "error": str(exc)}
        info = {"id": res["pool"]["id"], "name": res["pool"]["name"], "added": res["added"]}
        self.updated_tables.append(info)
        return {"ok": True, **info}

    def _tool_link_tables(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许修改表结构"}
        src = str(args.get("src_table") or "").strip()
        dst = str(args.get("target_table") or "").strip()
        fname = str(args.get("field_name") or "").strip()
        fkey = str(args.get("field_key") or fname).strip()
        if not src or not dst or not fname:
            return {"ok": False, "error": "src_table、field_name、target_table 均必填"}
        target_pool = db.get_pool(dst, include_items=False)
        if not target_pool:
            return {"ok": False, "error": f"目标多维表不存在: {dst}"}
        try:
            field = db.create_pool_field(
                src,
                DataFieldCreate(
                    name=fname,
                    field_key=fkey,
                    field_type="link",
                    config={
                        "target_pool_id": target_pool["id"],
                        "allow_multiple": bool(args.get("allow_multiple", False)),
                    },
                    create_reverse=True,
                ),
            )
            return {"ok": True, "field": {"id": field["id"], "name": field["name"], "field_key": field["field_key"]}}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _tool_list_workflows(self, _: dict[str, Any]) -> dict[str, Any]:
        if self.draft_mode:
            return {"ok": True, "workflows": db.mobile_workflows()[:30]}
        wfs = db.list_workflows()
        return {
            "ok": True,
            "workflows": [
                {
                    "id": w.id,
                    "name": w.name,
                    "description": w.description,
                    "category": w.category,
                    "step_count": len(w.steps or []),
                }
                for w in wfs[:30]
            ],
        }

    def _tool_get_workflow_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        ident = str(args.get("workflow_id_or_name") or "").strip()
        if not ident:
            return {"ok": False, "error": "workflow_id_or_name 不能为空"}
        wf = db.get_workflow(ident)
        if not wf and self.draft_mode:
            target = next((w["id"] for w in db.mobile_workflows() if w["name"] == ident), None)
            wf = db.get_workflow(target) if target else None
        elif not wf:
            wf = next((w for w in db.list_workflows() if w.name == ident), None)
        if not wf:
            return {"ok": False, "error": f"未找到工作流: {ident}"}
        code = (wf.script_code or "").strip() or steps_to_python(wf.steps or [])
        return {
            "ok": True,
            "workflow": {
                "id": wf.id,
                "name": wf.name,
                "description": wf.description,
                "step_count": len(wf.steps or []),
                "python_code": code[:8000],
            },
        }

    def _tool_list_schedules(self, _: dict[str, Any]) -> dict[str, Any]:
        items = db.list_schedules()
        return {
            "ok": True,
            "schedules": [
                {
                    "id": s.id,
                    "name": s.name,
                    "workflow_id": s.workflow_id,
                    "workflow_name": s.workflow_name,
                    "trigger_type": s.trigger_type,
                    "cron_expr": s.cron_expr,
                    "interval_seconds": s.interval_seconds,
                    "enabled": s.enabled,
                }
                for s in items[:30]
            ],
        }

    def _validate_and_compile_python(self, code: str) -> tuple[list[WorkflowStep], int]:
        ok, steps, err, lineno = python_to_steps(code, [])
        if not ok:
            raise ValueError(f"脚本第 {lineno or '?'} 行语法错误: {err}")
        return steps, validate_step_count(steps)

    def _tool_create_subworkflow(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许创建子流程"}
        name = str(args.get("name") or "AI 子流程").strip()[:48] or "AI 子流程"
        description = str(args.get("description") or "").strip()[:300]
        code = str(args.get("python_code") or "").strip()
        if not code:
            return {"ok": False, "error": "python_code 不能为空"}
        try:
            steps, total_steps = self._validate_and_compile_python(code)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        inputs = [
            WorkflowInput(
                key=str(item.get("key") or "").strip(),
                type=item.get("type") if item.get("type") in ("string", "number", "boolean", "json", "any") else "string",
                required=bool(item.get("required", False)),
                desc=str(item.get("desc") or ""),
            )
            for item in (args.get("inputs") or [])
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        ]
        outputs = [
            WorkflowOutput(
                key=str(item.get("key") or "").strip(),
                desc=str(item.get("desc") or ""),
            )
            for item in (args.get("outputs") or [])
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        ]

        created = db.create_workflow(
            WorkflowCreate(
                name=name,
                description=description,
                category="子流程",
                mode="steps",
                steps=steps,
                script_code=steps_to_python(steps),
                inputs=inputs,
                outputs=outputs,
            )
        )
        info = {
            "id": created.id,
            "name": created.name,
            "step_count": total_steps,
            "inputs": [i.key for i in inputs],
            "outputs": [o.key for o in outputs],
        }
        self.created_workflows.append(info)
        return {"ok": True, "workflow_id": created.id, **info}

    def _tool_compile_workflow_script(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "AI 生成工作流").strip()[:48] or "AI 生成工作流"
        description = str(args.get("description") or "").strip()[:300]
        code = str(args.get("python_code") or "").strip()
        if not code:
            return {"ok": False, "error": "python_code 不能为空"}
        try:
            steps, total_steps = self._validate_and_compile_python(code)
            if self.draft_mode:
                WorkflowDraft(name=name, description=description, steps=steps).to_create()
            if self.table_draft:
                check_table_reference(self.table_draft, steps)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        raw_mode = str(args.get("apply_mode") or "auto").strip()
        if raw_mode not in ("auto", "replace_current", "append_current", "create_new"):
            raw_mode = "auto"
        if raw_mode == "auto":
            apply_mode = "replace_current" if self.has_bound_workflow else "create_new"
        elif not self.has_bound_workflow and raw_mode in ("replace_current", "append_current"):
            apply_mode = "create_new"
        else:
            apply_mode = raw_mode

        if apply_mode == "replace_current" and not self.allow_replace:
            return {"ok": False, "error": "当前脚本上下文不完整，请改用 append_current 追加或创建独立草稿"}
        self.compiled_workflow = {
            "name": name,
            "description": description,
            "steps": steps,
            "script_code": code,
            "apply_mode": apply_mode,
        }
        return {
            "ok": True,
            "name": name,
            "apply_mode": apply_mode,
            "top_level_steps": len(steps),
            "total_steps": total_steps,
            "step_types": [s.type for s in steps],
        }

    def _tool_plan_schedule(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "定时自动执行").strip()[:60]
        trigger_type = str(args.get("trigger_type") or "cron").strip()
        if trigger_type not in ("cron", "interval", "once"):
            return {"ok": False, "error": "trigger_type 仅支持 cron / interval / once"}
        cron_expr = str(args.get("cron_expr") or "").strip() or None
        interval_seconds = args.get("interval_seconds")
        run_at = str(args.get("run_at") or "").strip() or None
        enabled = bool(args.get("enabled", False))
        workflow_id = str(args.get("workflow_id") or "").strip()
        create_now = bool(args.get("create_now", False))

        probe = ScheduleCreate(
            workflow_id=workflow_id or "__pending__",
            name=name,
            enabled=enabled,
            trigger_type=trigger_type,  # type: ignore[arg-type]
            cron_expr=cron_expr,
            interval_seconds=int(interval_seconds) if interval_seconds is not None else None,
            run_at=run_at,
        )
        try:
            validate_schedule(probe)
        except Exception as exc:
            return {"ok": False, "error": f"定时规则无效: {exc}"}

        spec = {
            "name": name,
            "trigger_type": trigger_type,
            "cron_expr": cron_expr,
            "interval_seconds": probe.interval_seconds,
            "run_at": run_at,
            "enabled": enabled,
            "workflow_id": workflow_id,
        }
        if create_now and self.allow_mutations and workflow_id and db.get_workflow(workflow_id):
            created = db.create_schedule(probe)
            schedule_manager.sync_schedule(created)
            created.next_run_at = schedule_manager.get_next_run_time(created.id)
            item = created.model_dump()
            self.created_schedules.append(item)
            return {"ok": True, "created": True, "schedule": item}

        self.planned_schedules.append(spec)
        return {"ok": True, "created": False, "schedule": spec}

    def _tool_start_recording(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许启动录制"}
        from app.core.overlay_tools import toolbox_manager
        from app.core.recorder import recorder
        from app.core.window_engine import list_windows

        if len(list_windows()) == 0:
            return {"ok": False, "error": "当前后端运行在非交互桌面会话中，无法捕获本机键鼠录制"}
        if recorder.is_recording:
            return {"ok": True, "already_recording": True, "message": "录制器已在运行中，请直接操作后按 ESC 结束"}
        target_wf = str(args.get("target_workflow_id") or "").strip() or None
        st = recorder.start(target_workflow_id=target_wf, ignore_studio=True)
        toolbox_manager.open_recorder_pill()
        return {"ok": True, "recording": True, "status": st}

    def _tool_stop_recording(self, _: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许停止录制"}
        from app.core.overlay_tools import toolbox_manager
        from app.core.recorder import recorder

        if not recorder.is_recording:
            return {"ok": False, "error": "当前没有正在进行的录制"}
        res = recorder.stop()
        toolbox_manager.close_recorder_pill()
        raw_steps = [WorkflowStep(**s) for s in (res.get("steps") or [])]
        return {
            "ok": True,
            "step_count": len(raw_steps),
            "python_code": steps_to_python(raw_steps)[:6000] if raw_steps else "",
            "target_workflow_id": res.get("target_workflow_id") or "",
        }

    def _tool_run_workflow_dry_run(self, args: dict[str, Any]) -> dict[str, Any]:
        wf_id = str(args.get("workflow_id") or "").strip()
        self.preview = {
            "ok": False, "mode": "static_preview", "executed": False, "run_id": None,
            "summary": "静态预演未完成，未运行流程。",
        }
        try:
            cap = int(args.get("max_items") or 1)
        except (TypeError, ValueError, OverflowError):
            self.preview["error"] = "max_items 应为整数"
            return self.preview
        wf = db.get_workflow(wf_id) if wf_id else None
        if not wf:
            self.preview["error"] = "请提供已保存的工作流 ID"
            return self.preview
        self.preview = preview_workflow(wf, cap)
        return {**self.preview, "_terminate_loop": True}

    def _tool_get_run_report(self, args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id") or "").strip()
        if not run_id:
            return {"ok": False, "error": "run_id 不能为空"}
        run = db.get_run(run_id)
        if not run:
            return {"ok": False, "error": f"运行记录不存在: {run_id}"}
        metrics = db.get_run_step_metrics(run_id)
        recent_logs = [
            {"level": l["level"], "step": l.get("step_name") or "", "msg": l["message"][:200]}
            for l in (run.get("logs") or [])[-20:]
        ]
        return {
            "ok": True,
            "run_id": run_id,
            "status": run.get("status"),
            "duration_ms": run.get("duration_ms"),
            "completed_steps": run.get("completed_steps"),
            "total_steps": run.get("total_steps"),
            "error_message": run.get("error_message") or "",
            "screenshot_path": run.get("screenshot_path") or "",
            "step_metrics": metrics[:30],
            "recent_logs": recent_logs,
        }

    def _tool_analyze_workflow_metrics(self, args: dict[str, Any]) -> dict[str, Any]:
        wf_id = str(args.get("workflow_id") or "").strip()
        if not wf_id:
            return {"ok": False, "error": "workflow_id 不能为空"}
        if not db.workflow_exists(wf_id):
            return {"ok": False, "error": f"工作流不存在: {wf_id}"}
        return {"ok": True, **db.get_workflow_metrics_summary(wf_id)}

    def _synthesize_persist_suggestion(
        self,
        *,
        goal: str,
        scope: str,
        url: str,
        window_title: str,
        suggest_name: str,
        res: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not res.get("success"):
            return None
        steps_used = int(res.get("steps_used") or 0)
        if steps_used < 3:
            return None
        lines: list[str] = []
        eff_scope = "web" if url or scope == "web" else ("desktop" if scope == "desktop" else "auto")
        if url:
            lines.append("ctx.web.connect(mode='cdp', cdp_url='http://127.0.0.1:9222', channel='chrome', headless=False)")
            lines.append(f"ctx.web.goto({url!r}, wait_until='domcontentloaded')")
            lines.append(f"ctx.vars['res'] = ctx.ai.agent({goal!r}, scope='web', max_steps=12, allow_human_fallback=True)")
        else:
            wt_arg = f", window_title={window_title!r}" if window_title else ""
            lines.append(f"ctx.vars['res'] = ctx.ai.agent({goal!r}, scope={eff_scope!r}{wt_arg}, max_steps=12, allow_human_fallback=True)")
        code = "\n".join(lines)
        try:
            steps, _ = self._validate_and_compile_python(code)
        except ValueError:
            return None
        name = (suggest_name or goal).strip()[:32] or "对话沉淀流程"
        return {
            "name": name,
            "description": f"由即时操作沉淀（实跑 {steps_used} 步）：{goal[:120]}",
            "apply_mode": "create_new",
            "steps": [s.model_dump() for s in steps],
            "script_code": code,
        }

    def _tool_execute_now(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许立即执行桌面或网页操作"}
        goal = str(args.get("goal") or "").strip()
        if not goal:
            return {"ok": False, "error": "goal 不能为空"}
        url = str(args.get("url") or "").strip()
        if url:
            try:
                parsed = urlsplit(url)
                if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
                    raise ValueError
            except ValueError:
                return {"ok": False, "error": "仅支持不带登录信息的 HTTP/HTTPS 网址"}
        scope = str(args.get("scope") or "auto").strip().lower()
        if scope not in ("auto", "web", "desktop"):
            scope = "auto"
        window_title = str(args.get("window_title") or "").strip()
        max_steps = max(1, min(20, int(args.get("max_steps") or 10)))
        silent_desktop = bool(args.get("silent_desktop", True))
        vision_mode = str(args.get("vision_mode") or "structure_first").strip().lower()
        if vision_mode not in ("structure_first", "always"):
            vision_mode = "structure_first"
        suggest_name = str(args.get("suggest_name") or "").strip()

        def _on_action(act: dict[str, Any]) -> None:
            if self.stream is not None:
                try:
                    self.stream.emit("tool", name=f"execute_now:{act.get('tool', 'step')}")
                except Exception:
                    pass

        try:
            res = runner.run_ephemeral_agent(
                goal=goal,
                scope=scope,
                url=url,
                window_title=window_title,
                max_steps=max_steps,
                vision_mode=vision_mode,
                silent_desktop=silent_desktop,
                stream=self.stream,
                on_action=_on_action,
                ai_bridge=self.agent_bridge,
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        self.execution_result = {
            "success": bool(res.get("success")),
            "summary": str(res.get("summary") or ""),
            "steps_used": int(res.get("steps_used") or 0),
            "tokens_used": int(res.get("tokens_used") or 0),
            "cache_hit": bool(res.get("cache_hit", False)),
            "needs_review": bool(res.get("needs_review", False)),
            "structure_only_steps": int(res.get("structure_only_steps") or 0),
            "vision_frames_used": int(res.get("vision_frames_used") or 0),
            "timings": res.get("timings") or {},
            "action_trace": res.get("action_trace") or [],
            "data": res.get("data") or {},
        }
        if self.persist_suggestion is None:
            self.persist_suggestion = self._synthesize_persist_suggestion(
                goal=goal, scope=scope, url=url, window_title=window_title, suggest_name=suggest_name, res=res,
            )
        return {
            "ok": bool(res.get("success")),
            **self.execution_result,
            "has_persist_suggestion": self.persist_suggestion is not None,
        }

    def _tool_save_memory(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_mutations:
            return {"ok": False, "error": "当前只读模式不允许写入记忆"}
        key = str(args.get("key") or "").strip()
        content = str(args.get("content") or "").strip()
        kind = str(args.get("kind") or "preference").strip()
        if kind not in ("preference", "rule", "env"):
            kind = "preference"
        if not key or not content:
            return {"ok": False, "error": "key 与 content 不能为空"}
        if any(tok in content.lower() for tok in ("password", "api_key", "secret", "sk-")):
            return {"ok": False, "error": "记忆库禁止保存密码或密钥，请使用系统保险箱"}
        saved = db.upsert_assistant_memory(key, content, kind=kind)
        self.saved_memories.append({"key": saved["key"], "content": saved["content"], "kind": saved["kind"]})
        return {"ok": True, "memory": self.saved_memories[-1]}


def serialize_artifacts(kit: ArchitectToolkit) -> dict[str, Any]:
    """Build UI-friendly summary of tables, sub-workflows & schedules created or planned during planning."""
    return {
        "created_tables": kit.created_tables,
        "updated_tables": kit.updated_tables,
        "created_workflows": kit.created_workflows,
        "created_schedules": kit.created_schedules,
        "planned_schedules": kit.planned_schedules,
    }
