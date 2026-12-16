"""Schedule persistence repository mixin."""
from __future__ import annotations

import json
import sqlite3
from typing import Optional

from app.models import Schedule, ScheduleCreate, ScheduleUpdate, new_id
from app.storage.connection import utc_now_iso


class ScheduleRepositoryMixin:
    def _row_to_schedule(self, row: sqlite3.Row) -> Schedule:
        return Schedule(
            id=row["id"],
            workflow_id=row["workflow_id"],
            workflow_name=row["workflow_name"] if "workflow_name" in row.keys() and row["workflow_name"] else "",
            name=row["name"],
            enabled=bool(row["enabled"]),
            trigger_type=row["trigger_type"],
            cron_expr=row["cron_expr"],
            interval_seconds=row["interval_seconds"],
            run_at=row["run_at"],
            variables=json.loads(row["variables_json"] or "{}"),
            prevent_overlap=bool(row["prevent_overlap"]),
            max_retries=row["max_retries"] or 0,
            last_run_at=row["last_run_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_schedules(self) -> list[Schedule]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """
                SELECT s.*, w.name as workflow_name
                FROM schedules s
                LEFT JOIN workflows w ON s.workflow_id = w.id
                ORDER BY s.created_at DESC
                """
            ).fetchall()
            return [self._row_to_schedule(r) for r in rows]

    def get_schedule(self, schedule_id: str) -> Optional[Schedule]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute(
                """
                SELECT s.*, w.name as workflow_name
                FROM schedules s
                LEFT JOIN workflows w ON s.workflow_id = w.id
                WHERE s.id = ?
                """,
                (schedule_id,),
            ).fetchone()
            return self._row_to_schedule(row) if row else None

    def create_schedule(self, data: ScheduleCreate) -> Schedule:
        now = utc_now_iso()
        sid = new_id("sch")
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO schedules (
                    id, workflow_id, name, enabled, trigger_type, cron_expr,
                    interval_seconds, run_at, variables_json, prevent_overlap,
                    max_retries, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    data.workflow_id,
                    data.name,
                    1 if data.enabled else 0,
                    data.trigger_type,
                    data.cron_expr,
                    data.interval_seconds,
                    data.run_at,
                    json.dumps(data.variables, ensure_ascii=False),
                    1 if data.prevent_overlap else 0,
                    data.max_retries,
                    now,
                    now,
                ),
            )
        return self.get_schedule(sid)  # type: ignore

    def update_schedule(self, schedule_id: str, data: ScheduleUpdate) -> Optional[Schedule]:
        existing = self.get_schedule(schedule_id)
        if not existing:
            return None
        merged = existing.model_dump()
        merged.update(data.model_dump(exclude_unset=True))
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                UPDATE schedules SET
                    name = ?, enabled = ?, trigger_type = ?, cron_expr = ?,
                    interval_seconds = ?, run_at = ?, variables_json = ?,
                    prevent_overlap = ?, max_retries = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    1 if merged["enabled"] else 0,
                    merged["trigger_type"],
                    merged["cron_expr"],
                    merged["interval_seconds"],
                    merged["run_at"],
                    json.dumps(merged["variables"], ensure_ascii=False),
                    1 if merged["prevent_overlap"] else 0,
                    merged["max_retries"],
                    now,
                    schedule_id,
                ),
            )
        return self.get_schedule(schedule_id)

    def delete_schedule(self, schedule_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            return cur.rowcount > 0

    def mark_schedule_ran(self, schedule_id: str) -> None:
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute("UPDATE schedules SET last_run_at = ? WHERE id = ?", (utc_now_iso(), schedule_id))
