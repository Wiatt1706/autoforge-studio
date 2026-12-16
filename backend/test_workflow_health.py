"""Workflow-scoped diagnostics and step-sample aggregation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import database
from app.core import ai_optimizer
from app.models import WorkflowCreate, WorkflowStep


class WorkflowHealthTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(database, DB_PATH=root / "metrics.db", SECRET_KEY_PATH=root / "key")
        paths.start()
        self.addCleanup(paths.stop)
        self.db = database.Database()
        self.addCleanup(self.db.close_pooled_connections)
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="订单核对", steps=[WorkflowStep(id="check", name="核对", type="ai_agent")],
        ))
        self.run_id = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, {})

    def diagnose(self):
        with patch.object(ai_optimizer, "db", self.db):
            return ai_optimizer.build_quantitative_diagnosis(self.wf.id, self.wf.steps)

    def test_entirely_failed_sample_penalizes_step_and_overall_rate(self):
        self.db.record_step_metric(
            run_id=self.run_id, workflow_id=self.wf.id, step_id="check", step_type="ai_agent",
            step_name="核对", status="failed", duration_ms=50,
        )
        report = self.diagnose()
        self.assertEqual(report["metrics"]["overall_success_rate"], 0.0)
        self.assertEqual(report["health_score"], 100 - 18 - 57)
        self.assertIn("0.0%", report["summary"])
        issue, = report["bottlenecks"]
        self.assertEqual(issue["severity"], "high")
        self.assertIn("0.0%", issue["reason"])

    def test_unattributed_cache_failures_do_not_rate_an_unmeasured_workflow(self):
        before = self.diagnose()
        skill = self.db.save_skill_cache(scope_key="web:other", goal_key="unrelated")
        for _ in range(3):
            self.db.record_skill_cache_outcome(skill["id"], success=False)
        report = self.diagnose()
        self.assertEqual(report, before)
        self.assertEqual(report["stale_skills"], 0)
        self.assertFalse(report["stale_skills_available"])
        self.assertIn("暂无运行样本", report["summary"])
        self.assertNotIn("%", report["summary"])
        self.assertEqual(report["metrics"]["p95_step_ms"], 0)
        self.assertEqual(report["metrics"]["total_ai_tokens"], 0)

    def test_tokens_and_nearest_rank_p95_share_latest_step_sample_window(self):
        def sample(duration, tokens, step="check", status="completed"):
            return {
                "run_id": self.run_id, "workflow_id": self.wf.id, "step_id": step,
                "step_type": "ai_agent", "duration_ms": duration, "ai_tokens": tokens, "status": status,
            }

        self.db.record_step_metrics_batch([
            sample(9999, 10000),  # older than the 20-row window
            *(sample(n, 1) for n in range(1, 19)),
            sample(100, 5, status="failed"),
            sample(1000, 3, step="other"),
            {**sample(9000, 5000), "workflow_id": "another-workflow"},
        ])
        summary = self.db.get_workflow_metrics_summary(self.wf.id, limit_rows=20)
        self.assertEqual(summary["sample_count"], 20)
        self.assertEqual(summary["overall_success_rate"], 95.0)
        self.assertEqual(summary["total_ai_tokens"], 26)
        self.assertEqual(summary["p95_step_ms"], 100)
        buckets = {s["step_id"]: s for s in summary["steps"]}
        self.assertEqual(buckets["check"]["ai_tokens"], 23)
        self.assertEqual(buckets["check"]["p95_ms"], 100)  # rank 19 of 19
        self.assertEqual(buckets["other"]["p95_ms"], 1000)
