"""Explicit Runo commands compile to ordinary, unexecuted workflow steps."""
from __future__ import annotations

import re

from app.core.code_sync import steps_to_python
from app.database import db
from app.models import WorkflowStep


_COMMAND = re.compile(r"^(?:请帮我|帮我|请)?\s*(?:操作电脑|控制电脑|操作桌面)[\s，,：:。]*")
_REUSABLE = re.compile(r"重复|批量|每天|每周|定时|循环|数据池|建表|表格结构|流程")
_MAX_STEPS = 8


def desktop_draft(prompt: str, model_role: str) -> dict | None:
    match = _COMMAND.match(prompt)
    if not match or _REUSABLE.search(prompt):
        return None
    goal = prompt[match.end():].strip()
    if not goal:
        raise ValueError("请在「操作电脑」后说出要操作的应用和目标。")
    if "{{" in goal or len(goal) > 500:
        raise ValueError("请用 500 字以内的普通文字描述桌面目标，不要使用变量模板。")

    model = ""
    if model_role == "fast":
        model = (db.get_global_config().ai_fast_model or "").strip()
        if not model:
            raise ValueError("未配置快速模型，请切换到默认模型")
    step = WorkflowStep(
        type="ai_agent", name="AI 操作桌面",
        params={
            "scope": "desktop", "goal": goal, "max_steps": _MAX_STEPS,
            "stagnation_limit": 3, "allow_human_fallback": True,
            "use_skill_cache": False, "allow_pool_access": False,
            "fail_if_unsuccessful": True, "model": model,
        },
    )
    return {
        "reply": "桌面任务草稿已就绪。请先核对目标和权限，保存后再确认运行。",
        "source": "local",
        "workflow": {
            "name": "桌面 · " + " ".join(goal.split())[:36],
            "description": goal,
            "steps": [step.model_dump()],
            "script_code": steps_to_python([step]),
            "apply_mode": "create_new",
        },
        "artifacts": {"created_tables": [], "updated_tables": [], "created_workflows": [],
                      "created_schedules": [], "planned_schedules": []},
        "tool_trace": [],
    }
