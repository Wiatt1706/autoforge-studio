"""Workflow and parameter preset repository mixin."""
from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any, Optional

from app.models import (
    ParamPreset,
    ParamPresetCreate,
    ParamPresetUpdate,
    Workflow,
    WorkflowCreate,
    WorkflowInput,
    WorkflowOutput,
    WorkflowSettings,
    WorkflowStep,
    WorkflowUpdate,
    new_id,
)
from app.storage.connection import utc_now_iso


class WorkflowRepositoryMixin:
    @staticmethod
    def _load_json(row: sqlite3.Row, key: str, default: Any) -> Any:
        try:
            raw = row[key]
        except (IndexError, KeyError):
            return default
        if raw in (None, ""):
            return default
        try:
            return json.loads(raw)
        except Exception:
            return default

    def _row_to_workflow(self, row: sqlite3.Row) -> Workflow:
        return Workflow(
            id=row["id"],
            name=row["name"],
            description=row["description"] or "",
            category=row["category"] or "自定义",
            tags=json.loads(row["tags_json"] or "[]"),
            mode=row["mode"] or "steps",
            steps=[WorkflowStep(**s) for s in json.loads(row["steps_json"] or "[]")],
            script_code=row["script_code"] or "",
            variables=json.loads(row["variables_json"] or "{}"),
            inputs=[WorkflowInput(**i) for i in self._load_json(row, "inputs_json", [])],
            outputs=[WorkflowOutput(**o) for o in self._load_json(row, "outputs_json", [])],
            settings=WorkflowSettings(**json.loads(row["settings_json"] or "{}")),
            webhook_token=row["webhook_token"],
            hotkey=row["hotkey"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_run_at=row["last_run_at"],
            last_run_status=row["last_run_status"],
        )

    def list_workflows(self) -> list[Workflow]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute("SELECT * FROM workflows ORDER BY updated_at DESC").fetchall()
            return [self._row_to_workflow(r) for r in rows]

    def mobile_workflows(self) -> list[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """
                SELECT id, name, substr(coalesce(description,''), 1, 200) AS description,
                    CASE WHEN json_valid(steps_json) THEN json_array_length(steps_json)
                         ELSE 0 END AS step_count
                FROM workflows ORDER BY updated_at DESC
                """
            )
            return [dict(row) for row in rows]

    def get_workflow(self, workflow_id: str) -> Optional[Workflow]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            return self._row_to_workflow(row) if row else None

    def create_workflow(self, data: WorkflowCreate) -> Workflow:
        now = utc_now_iso()
        wf_id = new_id("wf")
        token = secrets.token_urlsafe(18)
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, description, category, tags_json, mode, steps_json,
                    script_code, variables_json, inputs_json, outputs_json, settings_json, webhook_token, hotkey,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wf_id,
                    data.name,
                    data.description,
                    data.category,
                    json.dumps(data.tags, ensure_ascii=False),
                    data.mode,
                    json.dumps([s.model_dump() for s in data.steps], ensure_ascii=False),
                    data.script_code,
                    json.dumps(data.variables, ensure_ascii=False),
                    json.dumps([i.model_dump() for i in data.inputs], ensure_ascii=False),
                    json.dumps([o.model_dump() for o in data.outputs], ensure_ascii=False),
                    data.settings.model_dump_json(),
                    token,
                    data.hotkey,
                    now,
                    now,
                ),
            )
        return self.get_workflow(wf_id)  # type: ignore

    def update_workflow(self, workflow_id: str, data: WorkflowUpdate) -> Optional[Workflow]:
        existing = self.get_workflow(workflow_id)
        if not existing:
            return None
        merged = existing.model_dump()
        patch = data.model_dump(exclude_unset=True)
        merged.update(patch)
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                UPDATE workflows SET
                    name = ?, description = ?, category = ?, tags_json = ?,
                    mode = ?, steps_json = ?, script_code = ?, variables_json = ?,
                    inputs_json = ?, outputs_json = ?,
                    settings_json = ?, hotkey = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["description"],
                    merged["category"],
                    json.dumps(merged["tags"], ensure_ascii=False),
                    merged["mode"],
                    json.dumps(merged["steps"], ensure_ascii=False),
                    merged["script_code"],
                    json.dumps(merged["variables"], ensure_ascii=False),
                    json.dumps(merged.get("inputs") or [], ensure_ascii=False),
                    json.dumps(merged.get("outputs") or [], ensure_ascii=False),
                    json.dumps(merged["settings"], ensure_ascii=False),
                    merged["hotkey"],
                    now,
                    workflow_id,
                ),
            )
        return self.get_workflow(workflow_id)

    def delete_workflow(self, workflow_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            return cur.rowcount > 0

    def update_workflow_last_run(self, workflow_id: str, status: str) -> None:
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "UPDATE workflows SET last_run_at = ?, last_run_status = ? WHERE id = ?",
                (now, status, workflow_id),
            )

    @staticmethod
    def _row_to_preset(row: sqlite3.Row) -> ParamPreset:
        return ParamPreset(
            id=row["id"],
            name=row["name"] or "",
            description=row["description"] or "",
            target_workflow_id=row["target_workflow_id"] or "",
            values=json.loads(row["values_json"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_param_presets(self, target_workflow_id: Optional[str] = None) -> list[ParamPreset]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            if target_workflow_id:
                rows = conn.execute(
                    "SELECT * FROM param_presets WHERE target_workflow_id IN ('', ?) ORDER BY updated_at DESC",
                    (target_workflow_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM param_presets ORDER BY updated_at DESC").fetchall()
            return [self._row_to_preset(r) for r in rows]

    def get_param_preset(self, preset_id: str) -> Optional[ParamPreset]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT * FROM param_presets WHERE id = ?", (preset_id,)).fetchone()
            return self._row_to_preset(row) if row else None

    def create_param_preset(self, data: ParamPresetCreate) -> ParamPreset:
        now = utc_now_iso()
        pid = new_id("preset")
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO param_presets (id, name, description, target_workflow_id, values_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data.name.strip() or "未命名预设",
                    data.description,
                    data.target_workflow_id,
                    json.dumps(data.values, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_param_preset(pid)  # type: ignore

    def update_param_preset(self, preset_id: str, data: ParamPresetUpdate) -> Optional[ParamPreset]:
        existing = self.get_param_preset(preset_id)
        if not existing:
            return None
        merged = existing.model_dump()
        merged.update(data.model_dump(exclude_unset=True))
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                UPDATE param_presets SET name = ?, description = ?, target_workflow_id = ?, values_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["description"],
                    merged["target_workflow_id"],
                    json.dumps(merged["values"], ensure_ascii=False),
                    utc_now_iso(),
                    preset_id,
                ),
            )
        return self.get_param_preset(preset_id)

    def delete_param_preset(self, preset_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM param_presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0
