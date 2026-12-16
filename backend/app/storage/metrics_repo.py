"""Step quantification metrics and AI skill/selector cache repository mixin."""
from __future__ import annotations

import json
from typing import Any, Optional

from app.models import new_id
from app.storage.connection import utc_now_iso


class MetricsRepositoryMixin:
    def record_step_metric(
        self,
        *,
        run_id: str,
        workflow_id: str,
        step_id: str,
        step_name: str,
        step_type: str,
        status: str,
        duration_ms: int,
        retry_count: int = 0,
        ai_tokens: int = 0,
        ai_steps: int = 0,
        cache_hit: bool = False,
        error_message: str = "",
    ) -> None:
        self.record_step_metrics_batch([{
            "run_id": run_id,
            "workflow_id": workflow_id,
            "step_id": step_id,
            "step_name": step_name,
            "step_type": step_type,
            "status": status,
            "duration_ms": duration_ms,
            "retry_count": retry_count,
            "ai_tokens": ai_tokens,
            "ai_steps": ai_steps,
            "cache_hit": cache_hit,
            "error_message": error_message,
        }])

    def record_step_metrics_batch(self, items: list[dict[str, Any]]) -> int:
        if not items:
            return 0
        now = utc_now_iso()
        rows = [
            (
                it["run_id"],
                it.get("workflow_id", ""),
                it["step_id"],
                it.get("step_name", ""),
                it["step_type"],
                it["status"],
                int(it.get("duration_ms", 0) or 0),
                int(it.get("retry_count", 0) or 0),
                int(it.get("ai_tokens", 0) or 0),
                int(it.get("ai_steps", 0) or 0),
                1 if it.get("cache_hit") else 0,
                str(it.get("error_message", "") or "")[:500],
                it.get("created_at") or now,
            )
            for it in items
        ]
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.executemany(
                """
                INSERT INTO step_metrics (
                    run_id, workflow_id, step_id, step_name, step_type, status,
                    duration_ms, retry_count, ai_tokens, ai_steps, cache_hit, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_run_step_metrics(self, run_id: str) -> list[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                "SELECT * FROM step_metrics WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["cache_hit"] = bool(d["cache_hit"])
                out.append(d)
            return out

    def get_workflow_metrics_summary(self, workflow_id: str, limit_rows: int = 500) -> dict[str, Any]:
        """Compute quantitative per-step performance, reliability, and AI cost metrics."""
        with self._tx() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """
                SELECT step_id, step_name, step_type, status, duration_ms, retry_count, ai_tokens, ai_steps, cache_hit
                FROM step_metrics
                WHERE workflow_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (workflow_id, max(1, min(5000, int(limit_rows)))),
            ).fetchall()

        by_step: dict[str, dict[str, Any]] = {}
        total_execs = 0
        total_ok = 0
        total_ms = 0
        total_ai_steps = 0
        total_cache_hits = 0

        for r in rows:
            total_execs += 1
            if r["status"] == "completed":
                total_ok += 1
            dur = int(r["duration_ms"] or 0)
            total_ms += dur
            ai_s = int(r["ai_steps"] or 0)
            total_ai_steps += ai_s
            c_hit = bool(r["cache_hit"])
            if c_hit:
                total_cache_hits += 1

            sid = r["step_id"]
            bucket = by_step.setdefault(sid, {
                "step_id": sid,
                "step_name": r["step_name"] or sid,
                "step_type": r["step_type"],
                "executions": 0,
                "success_count": 0,
                "durations": [],
                "retries": 0,
                "ai_tokens": 0,
                "ai_steps": 0,
                "cache_hits": 0,
            })
            bucket["executions"] += 1
            if r["status"] == "completed":
                bucket["success_count"] += 1
            bucket["durations"].append(dur)
            bucket["retries"] += int(r["retry_count"] or 0)
            bucket["ai_tokens"] += int(r["ai_tokens"] or 0)
            bucket["ai_steps"] += ai_s
            if c_hit:
                bucket["cache_hits"] += 1

        step_summaries: list[dict[str, Any]] = []
        for b in by_step.values():
            durs = sorted(b.pop("durations"))
            n = b["executions"]
            p95_idx = min(len(durs) - 1, int(round(0.95 * (len(durs) - 1)))) if durs else 0
            step_summaries.append({
                **b,
                "success_rate": round(b["success_count"] / n * 100, 1) if n else 100.0,
                "avg_ms": int(round(sum(durs) / n)) if n else 0,
                "p95_ms": durs[p95_idx] if durs else 0,
            })
        step_summaries.sort(key=lambda s: (-s["avg_ms"], s["success_rate"]))

        return {
            "workflow_id": workflow_id,
            "sample_count": total_execs,
            "overall_success_rate": round(total_ok / total_execs * 100, 1) if total_execs else 100.0,
            "avg_step_ms": int(round(total_ms / total_execs)) if total_execs else 0,
            "total_ai_steps": total_ai_steps,
            "total_cache_hits": total_cache_hits,
            "steps": step_summaries,
        }

    # ---------- AI Skill / Selector Cache ----------
    def lookup_skill_cache(self, scope_key: str, goal_key: str) -> Optional[dict[str, Any]]:
        with self._tx() as conn:  # type: ignore[attr-defined]
            row = conn.execute(
                "SELECT * FROM ai_skill_cache WHERE scope_key = ? AND goal_key = ?",
                (scope_key, goal_key),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
            return d

    def save_skill_cache(
        self,
        *,
        scope_key: str,
        goal_key: str,
        domain: str = "",
        selector: str = "",
        action_kind: str = "web_click",
        meta: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        cid = new_id("skc")
        meta_str = json.dumps(meta or {}, ensure_ascii=False)
        with self._tx() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO ai_skill_cache (
                    id, scope_key, goal_key, domain, selector, action_kind, meta_json,
                    hit_count, fail_count, last_verified_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?)
                ON CONFLICT(scope_key, goal_key) DO UPDATE SET
                    domain = excluded.domain,
                    selector = excluded.selector,
                    action_kind = excluded.action_kind,
                    meta_json = excluded.meta_json,
                    last_verified_at = excluded.last_verified_at,
                    updated_at = excluded.updated_at
                """,
                (cid, scope_key, goal_key, domain, selector, action_kind, meta_str, now, now, now),
            )
        return self.lookup_skill_cache(scope_key, goal_key) or {"id": cid, "selector": selector}

    def record_skill_cache_outcome(self, cache_id: str, success: bool) -> None:
        now = utc_now_iso()
        col = "hit_count" if success else "fail_count"
        with self._tx() as conn:  # type: ignore[attr-defined]
            if success:
                conn.execute(
                    f"UPDATE ai_skill_cache SET {col} = {col} + 1, last_verified_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, cache_id),
                )
            else:
                conn.execute(
                    f"UPDATE ai_skill_cache SET {col} = {col} + 1, updated_at = ? WHERE id = ?",
                    (now, cache_id),
                )

    def list_skill_cache(self, *, domain: str = "", limit: int = 80) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 300))
        with self._tx() as conn:  # type: ignore[attr-defined]
            if domain:
                rows = conn.execute(
                    "SELECT * FROM ai_skill_cache WHERE domain = ? ORDER BY updated_at DESC LIMIT ?",
                    (domain.lower(), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ai_skill_cache ORDER BY updated_at DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                d = dict(row)
                d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
                out.append(d)
            return out

    def delete_skill_cache(self, cache_id: str) -> bool:
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM ai_skill_cache WHERE id = ?", (cache_id,))
            return cur.rowcount > 0

    def prune_old_metrics(self, *, max_rows: int = 20000) -> int:
        keep = max(100, int(max_rows))
        with self._tx() as conn:  # type: ignore[attr-defined]
            cur = conn.execute(
                """
                DELETE FROM step_metrics
                WHERE rowid NOT IN (
                    SELECT rowid FROM step_metrics ORDER BY rowid DESC LIMIT ?
                )
                """,
                (keep,),
            )
            return cur.rowcount
