"""Run records, logs, dashboard stats, and human approvals repository mixin."""
from __future__ import annotations

from datetime import datetime
import json
import sqlite3
from typing import Any, Optional

from app.models import new_id
from app.storage.connection import utc_now_iso


class RunRepositoryMixin:
    def create_run(self, workflow_id: str, workflow_name: str, trigger_type: str, total_steps: int, variables: dict[str, Any]) -> str:
        run_id = new_id("run")
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO runs (
                    id, workflow_id, workflow_name, trigger_type, status, started_at,
                    total_steps, completed_steps, variables_json
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, 0, ?)
                """,
                (run_id, workflow_id, workflow_name, trigger_type, now, total_steps, json.dumps(variables, ensure_ascii=False, default=str)),
            )
        return run_id

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = []
        vals = []
        for k, v in fields.items():
            if k in ("variables", "result"):
                cols.append(f"{k}_json = ?")
                vals.append(json.dumps(v, ensure_ascii=False, default=str))
            else:
                cols.append(f"{k} = ?")
                vals.append(v)
        vals.append(run_id)
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(f"UPDATE runs SET {', '.join(cols)} WHERE id = ?", vals)

    def add_run_log(
        self,
        run_id: str,
        level: str,
        message: str,
        step_id: Optional[str] = None,
        step_name: Optional[str] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute(
                """
                INSERT INTO run_logs (run_id, timestamp, level, step_id, step_name, message, extra_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, ts, level, step_id, step_name, message, json.dumps(extra or {}, ensure_ascii=False, default=str)),
            )
            log_id = cur.lastrowid
        return {
            "id": log_id,
            "run_id": run_id,
            "timestamp": ts,
            "level": level,
            "step_id": step_id,
            "step_name": step_name,
            "message": message,
            "extra": extra or {},
        }

    def add_run_logs_batch(self, entries: list[dict[str, Any]]) -> int:
        """Insert a batch of structured run log entries in one SQLite transaction."""
        if not entries:
            return 0
        now_ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        rows = [
            (
                e["run_id"],
                e.get("timestamp") or now_ts,
                e.get("level", "info"),
                e.get("step_id"),
                e.get("step_name"),
                e.get("message", ""),
                json.dumps(e.get("extra") or {}, ensure_ascii=False, default=str),
            )
            for e in entries
        ]
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.executemany(
                """
                INSERT INTO run_logs (run_id, timestamp, level, step_id, step_name, message, extra_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def mobile_recent_runs(self) -> list[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """
                SELECT id, workflow_name, started_at, status, duration_ms
                FROM runs WHERE status IN ('completed', 'stopped', 'failed')
                ORDER BY started_at DESC, rowid DESC LIMIT 5
                """
            )
            return [dict(row) for row in rows]

    def list_runs(self, limit: int = 50, workflow_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            if workflow_id:
                rows = conn.execute(
                    "SELECT * FROM runs WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
                    (workflow_id, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["variables"] = json.loads(d.pop("variables_json", "{}") or "{}")
                d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
                out.append(d)
            return out

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["variables"] = json.loads(d.pop("variables_json", "{}") or "{}")
            d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
            logs = conn.execute("SELECT * FROM run_logs WHERE run_id = ? ORDER BY id ASC", (run_id,)).fetchall()
            d["logs"] = [
                {
                    "id": l["id"],
                    "timestamp": l["timestamp"],
                    "level": l["level"],
                    "step_id": l["step_id"],
                    "step_name": l["step_name"],
                    "message": l["message"],
                    "extra": json.loads(l["extra_json"] or "{}"),
                }
                for l in logs
            ]
            return d

    def delete_run(self, run_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute("DELETE FROM run_logs WHERE run_id = ?", (run_id,))
            cur = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            return cur.rowcount > 0

    def prune_old_runs(self, *, max_runs: int = 500) -> int:
        """Retain the newest `max_runs` finished runs and purge older runs plus their logs."""
        keep = max(20, int(max_runs))
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute(
                """
                DELETE FROM runs
                WHERE status NOT IN ('running', 'queued')
                  AND id NOT IN (
                      SELECT id FROM runs ORDER BY started_at DESC, rowid DESC LIMIT ?
                  )
                """,
                (keep,),
            )
            deleted = cur.rowcount
            if deleted > 0:
                conn.execute("DELETE FROM run_logs WHERE run_id NOT IN (SELECT id FROM runs)")
            return deleted

    def get_stats(self) -> dict[str, Any]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._tx() as conn:  # type: ignore[attr-defined]
            total_workflows = conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
            active_schedules = conn.execute("SELECT COUNT(*) FROM schedules WHERE enabled = 1").fetchone()[0]
            run_agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_runs,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS total_success,
                    SUM(CASE WHEN started_at LIKE ? THEN 1 ELSE 0 END) AS today_runs,
                    SUM(CASE WHEN started_at LIKE ? AND status = 'completed' THEN 1 ELSE 0 END) AS today_success
                FROM runs
                """,
                (f"{today}%", f"{today}%"),
            ).fetchone()
            total_runs = int(run_agg["total_runs"] or 0)
            total_success = int(run_agg["total_success"] or 0)
            today_runs = int(run_agg["today_runs"] or 0)
            today_success = int(run_agg["today_success"] or 0)
            templates_count = conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0]
            pending_approvals = conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending'").fetchone()[0]
            pools_count = conn.execute("SELECT COUNT(*) FROM data_pools").fetchone()[0]
            return {
                "total_workflows": total_workflows,
                "active_schedules": active_schedules,
                "today_runs": today_runs,
                "today_success": today_success,
                "total_runs": total_runs,
                "success_rate": round((total_success / total_runs * 100), 1) if total_runs else 100.0,
                "templates_count": templates_count,
                "pending_approvals": pending_approvals,
                "pools_count": pools_count,
            }

    # ---------- Human-in-the-Loop Approvals ----------
    def _row_to_approval(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["options"] = json.loads(d.pop("options_json", "[]") or "[]")
        d["image_meta"] = json.loads(d.pop("image_meta_json", "{}") or "{}")
        d["response_data"] = json.loads(d.pop("response_data_json", "{}") or "{}")
        return d

    def create_approval(
        self,
        run_id: str,
        workflow_id: str,
        workflow_name: str,
        title: str,
        prompt: str = "",
        approval_type: str = "text_input",
        options: Optional[list[str]] = None,
        screenshot_filename: Optional[str] = None,
        image_meta: Optional[dict[str, Any]] = None,
        step_id: str = "",
        step_name: str = "",
        timeout_sec: int = 300,
    ) -> dict[str, Any]:
        aid = new_id("apr")
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO approvals (
                    id, run_id, workflow_id, workflow_name, step_id, step_name,
                    title, prompt, approval_type, options_json, screenshot_filename,
                    image_meta_json, status, timeout_sec, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    aid,
                    run_id,
                    workflow_id,
                    workflow_name,
                    step_id,
                    step_name,
                    title,
                    prompt,
                    approval_type,
                    json.dumps(options or [], ensure_ascii=False),
                    screenshot_filename,
                    json.dumps(image_meta or {}, ensure_ascii=False),
                    int(timeout_sec),
                    now,
                ),
            )
        return self.get_approval(aid)  # type: ignore

    def get_approval(self, approval_id: str) -> Optional[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            return self._row_to_approval(row) if row else None

    def list_approvals(self, status: Optional[str] = None, limit: int = 60) -> list[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            if status:
                rows = conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM approvals ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_approval(r) for r in rows]

    def resolve_approval_record(
        self,
        approval_id: str,
        status: str,
        response_text: str = "",
        response_data: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                UPDATE approvals SET status = ?, response_text = ?, response_data_json = ?, resolved_at = ?
                WHERE id = ?
                """,
                (status, response_text, json.dumps(response_data or {}, ensure_ascii=False), now, approval_id),
            )
        return self.get_approval(approval_id)

    def delete_approval(self, approval_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM approvals WHERE id = ?", (approval_id,))
            return cur.rowcount > 0

    def update_approval_screenshot(
        self,
        approval_id: str,
        screenshot_filename: str,
        image_meta: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "UPDATE approvals SET screenshot_filename = ?, image_meta_json = ? WHERE id = ?",
                (screenshot_filename, json.dumps(image_meta or {}, ensure_ascii=False), approval_id),
            )
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            return self._row_to_approval(row) if row else None
