"""Exercise the real SQLite, SDK, visual runner and startup boundary without desktop input."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from app import database
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.runner import WorkflowRunner
from app.core.run_context import StopRequestedError
from app.core.script_sdk import ExecutionContext
from app.models import DataPoolCreate, ScheduleCreate, ScheduleUpdate, WorkflowCreate, WorkflowSettings, WorkflowStep
from app.storage.schedule_schema import schedule_revision, scheduled_instant, workflow_revision


def loop(*steps, **params):
    return WorkflowStep(type="loop", params={"loop_mode": "data_pool", "pool_name": "jobs",
                        "max_items": 1, "reliable_consume": True, "on_item_error": "fail", **params},
                        children=list(steps))


def script(code, **config):
    return WorkflowStep(type="python_script", params={"code": code}, **config)


class IsolatedRuntime(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "autoforge.db"
        self.enterContext(patch.object(database, "DB_PATH", self.path))
        self.enterContext(patch.object(database, "SECRET_KEY_PATH", root / ".vault.key"))
        self.db = database.Database()
        self.addCleanup(self.db.close_pooled_connections)
        for name in ("runner", "step_executor", "script_sdk"):
            self.enterContext(patch("app.core." + name + ".db", self.db))
        self.enterContext(patch("app.engine.telemetry.db", self.db))
        self.enterContext(patch("app.core.ai_bridge.db", self.db))
        self.events = self.enterContext(patch("app.core.runner.broadcaster"))
        self.settings = WorkflowSettings(show_hud=False, default_delay_ms=0, failsafe_corner=False,
                                         screenshot_on_error=False)
        self.runner = WorkflowRunner()
        self.pool = self.db.create_pool(DataPoolCreate(
            name="jobs", initial_items=[{"name": f"test-{i}"} for i in range(5)]))
        self.ctx = ExecutionContext("run", {}, {}, Mock(), Mock(), Mock(), Mock(), Mock(), Mock(), Mock())
        self.ctx.sleep = Mock()

    def execute(self, *steps):
        self.runner._run_steps_list(list(steps), self.ctx, self.settings, None, Mock())

    def rows(self):
        return sorted(self.db.get_pool("jobs")["items"], key=lambda item: item["seq"])

    def fake_threads(self):
        runtime = self.enterContext(patch("app.core.runner.threading", wraps=threading))
        runtime.Thread = Mock()
        return runtime.Thread


class ReliableLoopTests(IsolatedRuntime):
    def test_visual_claim_reused_and_written_without_leaking_token(self):
        self.execute(loop(
            script("row = ctx.pool.read_item('jobs')\nassert row['reused'] and 'claim_token' not in row"),
            WorkflowStep(type="pool_update", params={"cells": {"name": "updated"}}),
        ))
        row, second = self.rows()[:2]
        self.assertEqual((row["value"]["name"], row["status"], second["status"]),
                         ("updated", "consumed", "available"))
        self.assertNotIn("claim_token", str(self.ctx.vars))
        self.assertFalse(self.ctx.pool.has_claim)

    def test_ignored_failure_does_not_confirm_or_retry(self):
        child = script("ctx.vars['calls'] = ctx.vars.get('calls', 0) + 1\nraise RuntimeError('uncertain')",
                       on_error="continue", retry_count=3)
        self.execute(loop(child, max_items=2))
        self.assertEqual(self.ctx.vars["calls"], 2)
        self.assertEqual([row["status"] for row in self.rows()[:3]], ["review", "review", "available"])
        self.ctx.sleep.assert_not_called()

    def test_nested_failure_neither_retries_parent_nor_claims_next_item(self):
        outer = loop(loop(script("raise RuntimeError('unknown')")))
        outer.retry_count = 3
        with self.assertRaisesRegex(RuntimeError, "unknown"):
            self.execute(outer)
        self.assertEqual([row["status"] for row in self.rows()[:3]], ["review", "review", "available"])
        self.ctx.sleep.assert_not_called()

    def test_loop_control_and_item_error(self):
        self.execute(loop(WorkflowStep(type="loop_control", params={"action": "break"}), max_items=4))
        self.execute(loop(WorkflowStep(type="loop_control", params={"action": "continue"})))
        self.execute(loop(script("raise RuntimeError('partial')"), on_item_error="continue_item", max_items=2))
        self.assertEqual([row["status"] for row in self.rows()],
                         ["review", "consumed", "review", "review", "available"])

    def test_stop_before_dispatch_and_abandoned_generator(self):
        self.ctx._stop_checker.side_effect = [None, StopRequestedError("stop")]
        with self.assertRaises(StopRequestedError):
            next(self.ctx.iter_pool("jobs", reliable_consume=True))
        self.assertTrue(all(row["status"] == "available" for row in self.rows()))
        self.ctx._stop_checker.side_effect = None
        iterator = self.ctx.iter_pool("jobs", reliable_consume=True)
        self.assertEqual(next(iterator)["name"], "test-0")
        self.assertEqual(self.rows()[0]["status"], "claimed")
        self.ctx.pool.close_claims()
        self.assertEqual(self.ctx.pool.current_row_id(), "")
        with self.assertRaisesRegex(RuntimeError, "运行已结束"):
            next(iterator)
        with self.assertRaisesRegex(RuntimeError, "运行已结束"):
            self.ctx.pool.pop("jobs")
        self.assertEqual(self.rows()[1]["status"], "available")
        iterator.close()
        self.assertEqual(self.rows()[0]["status"], "review")
        self.assertEqual(self.ctx.pool.review_count, 1)

    def test_python_round_trip_and_dynamic_loop_preserve_selection(self):
        step = loop(WorkflowStep(type="log_message", params={"message": "check"}), max_items=0, view_id="example")
        code = steps_to_python([step])
        ok, converted, *_ = python_to_steps(code, [])
        self.assertTrue(ok)
        self.assertTrue(converted[0].params["reliable_consume"])
        self.assertEqual(converted[0].params["max_items"], 0)
        self.assertEqual(converted[0].params["view_id"], "example")
        _, edited, *_ = python_to_steps(code.replace(", reliable_consume=True", "").replace(", view_id='example'", ""), [step])
        self.assertFalse(edited[0].params.get("reliable_consume"))
        self.assertFalse(edited[0].params.get("view_id"))
        for opts in ("reliable_consume=ctx.vars['safe']", "**ctx.vars['options']", "view_id=ctx.vars['view']"):
            _, steps, *_ = python_to_steps(f"for row in ctx.iter_pool('jobs', {opts}):\n    ctx.log('checked')")
            self.assertEqual(steps[0].type, "python_script")
        _, steps, *_ = python_to_steps("for row in ctx.iter_pool('jobs', max_items=1, reliable_consume=True):\n"
                                      "    ctx.vars['value'] = row['name']")
        self.execute(*steps)
        self.assertEqual(self.ctx.vars["value"], "test-0")
        self.assertEqual(self.rows()[0]["status"], "consumed")

    def test_nested_generated_loops_and_new_python_error_policy(self):
        step = loop(loop(WorkflowStep(type="log_message", params={"message": "nested"})))
        _, parsed, *_ = python_to_steps(steps_to_python([step]), [step])
        self.assertEqual(parsed[0].id, step.id)
        self.assertTrue(parsed[0].children[0].params["reliable_consume"])
        _, parsed, *_ = python_to_steps("for row in ctx.iter_pool('jobs', reliable_consume=True):\n"
                                        "    raise RuntimeError('failed')")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            self.execute(*parsed)
        self.assertEqual(self.ctx.pool.remaining("jobs"), 4)

    def test_preview_explains_review_without_claiming_any_rows(self):
        from app.core.rehearsal import preview_workflow
        report = preview_workflow(WorkflowCreate(name="preview", steps=[loop(script("pass"))]))
        self.assertTrue(report["loops"][0]["reliable_consume"])
        self.assertIn("逐行确认", report["summary"])
        self.assertEqual(self.ctx.pool.remaining("jobs"), 5)

    def test_empty_or_invalid_loop_does_not_consume(self):
        with self.assertRaises(ValueError):
            self.execute(loop())
        with self.assertRaises(ValueError):
            self.execute(loop(script("pass"), reliable_consume="false"))
        self.assertEqual(self.ctx.pool.remaining("jobs"), 5)

    def test_review_api_requires_remote_pin_and_rejects_stale_decisions(self):
        from fastapi.testclient import TestClient
        from main import app

        self.enterContext(patch("main.db", self.db))
        self.enterContext(patch("app.api.pools.db", self.db))
        config = self.db.get_global_config()
        config.mobile_pin = ""
        self.enterContext(patch.object(self.db, "get_global_config", return_value=config))
        client = TestClient(app, client=("192.168.100.2", 51234))
        self.addCleanup(client.close)
        self.execute(loop(WorkflowStep(type="loop_control", params={"action": "break"})))
        row = self.rows()[0]
        url = f"/api/pools/{self.pool['id']}/rows/{row['id']}/resolve"
        data = {"review_id": row["review_id"], "decision": "release"}
        self.assertEqual(client.post(url, json=data).status_code, 403)
        config.mobile_pin = "454545"
        self.assertEqual(client.post(url, json=data).status_code, 401)
        client.headers["X-AutoForge-Pin"] = config.mobile_pin
        self.assertEqual(client.post(url, json={**data, "decision": "other"}).status_code, 422)
        self.assertEqual(client.post(url, json=data).status_code, 200)
        self.assertEqual(client.post(url, json=data).status_code, 409)
        self.assertEqual(self.rows()[0]["status"], "available")

    def test_negative_results_are_not_acknowledged(self):
        self.ctx.http.request = Mock(return_value={"status": 500, "ok": False, "data": {}})
        self.execute(loop(WorkflowStep(type="http_request")))
        with patch("app.core.ai_agent.run_bounded_agent", return_value={"success": False, "needs_review": True}):
            for _ in self.ctx.iter_pool("jobs", 1, reliable_consume=True):
                self.ctx.ai.agent("check")
        with patch("app.core.script_sdk.approval_manager.request_approval", return_value={"approved": False}):
            self.execute(loop(WorkflowStep(type="human_approval", params={"on_reject": "continue"})))
        self.assertEqual(self.ctx.pool.review_count, 3)

    def test_inner_skip_remaining_marks_outer_run_failed(self):
        sub = self.db.create_workflow(WorkflowCreate(name="sub", settings=self.settings,
            steps=[script("raise RuntimeError('unknown')", on_error="skip_remaining")]))
        main = self.db.create_workflow(WorkflowCreate(name="main", settings=self.settings, steps=[
            loop(WorkflowStep(type="call_workflow", params={"workflow_id": sub.id}))]))
        threads = self.fake_threads()
        for name in ("InputEngine", "VisionEngine", "UIAEngine", "WebSession", "HumanInterventionGuard",
                     "minimize_studio_windows", "restore_studio_windows"):
            self.enterContext(patch("app.core.runner." + name))
        run_id = self.runner.start_workflow_async(main)
        worker = threads.call_args.kwargs
        worker["target"](*worker["args"])
        self.assertEqual(self.rows()[0]["status"], "review")
        run = self.db.get_run(run_id)
        self.assertEqual(run["status"], "failed")
        self.assertIn("待核对", run["error_message"])
        row = self.rows()[0]
        self.db.resolve_pool_claim("jobs", row["id"], row["review_id"], "complete")
        logs = self.db.get_run(run_id)["logs"]
        self.assertIn("人工确认已完成", logs[-1]["message"])
        self.assertNotIn(row["review_id"], str(logs))
        self.assertFalse(self.runner.is_workflow_running(main.id))

    def test_script_exit_is_failure(self):
        with self.assertRaisesRegex(RuntimeError, "提前退出"):
            self.execute(loop(script("raise SystemExit(1)")))
        self.assertEqual(self.rows()[0]["status"], "review")


class RecoveryTests(IsolatedRuntime):
    def setUp(self):
        super().setUp()
        self.threads = self.fake_threads()
        self.settings.concurrency_mode = "exclusive_desktop"
        self.workflow = self.db.create_workflow(WorkflowCreate(
            name="orders", settings=self.settings, steps=[WorkflowStep(type="log_message")]))
        self.sch = self.db.create_schedule(ScheduleCreate(workflow_id=self.workflow.id, name="morning",
            trigger_type="interval", interval_seconds=3600, variables={"source": "plan"}, prevent_overlap=False))

    def occurrence(self, delay=1):
        tick = datetime.now(timezone.utc) - timedelta(seconds=delay)
        return self.sch.id, scheduled_instant(tick), schedule_revision(self.sch), workflow_revision(self.workflow)

    def admit(self, delay=1):
        return self.db.create_scheduled_run(*self.occurrence(delay), self.workflow.id,
                                            self.workflow.name, "schedule:morning", 1, self.sch.variables)

    def complete_worker(self, index=0):
        worker = self.threads.call_args_list[index].kwargs
        handle, _job = worker["args"]
        with patch.object(self.runner, "_run_worker") as run:
            self.db.update_run(handle.run_id, status="completed")
            worker["target"](*worker["args"])
            run.assert_called_once()

    def test_startup_recovers_only_the_undispatched_active_schedule(self):
        running = self.admit(4)
        self.assertTrue(self.db.dispatch_queued_run(running))
        approval = self.db.create_approval(running, self.workflow.id, "orders", "result")
        manual = self.db.create_run(self.workflow.id, self.workflow.name, "manual", 1, {}, queued=True)
        pending = self.admit(2)
        self.db.claim_pool_item("jobs", running)
        started = self.db.claim_pool_item("jobs", running)
        self.db.start_pool_claim(started["claim_token"])
        with self.runner.runtime_session(self.path):
            self.threads.assert_called_once()
            _, job = self.threads.call_args.kwargs["args"]
            self.assertEqual(job.run_id, pending)
            self.assertEqual(job.merged_vars, self.sch.variables)
            self.assertEqual(self.db.get_run(pending)["status"], "running")
            self.assertFalse(self.db.dispatch_queued_run(pending))
            self.assertEqual(self.db.get_approval(approval["id"])["status"], "cancelled")
            self.assertEqual(self.db.get_run(running)["status"], "failed")
            self.assertIn("未自动重放", self.db.get_run(running)["error_message"])
            self.assertEqual(self.db.get_run(manual)["status"], "failed")
            self.assertEqual([r["status"] for r in self.rows()[:2]], ["available", "review"])
            self.assertEqual(len(self.db.list_runs()), 3)
            self.complete_worker()
        with self.runner.runtime_session(self.path):
            self.threads.assert_called_once()
            self.assertEqual(self.rows()[1]["status"], "review")

    def test_disabled_or_expired_schedule_never_restores(self):
        queued = self.admit()
        expired = self.admit(2)
        self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
        old = scheduled_instant(datetime.now(timezone.utc) - timedelta(minutes=10))
        with self.db._tx() as conn:
            conn.execute("UPDATE schedule_occurrences SET scheduled_for = ? WHERE run_id = ?", (old, expired))
        with self.runner.runtime_session(self.path):
            self.assertIn("停用", self.db.get_run(queued)["error_message"])
            self.assertIn("窗口", self.db.get_run(expired)["error_message"])
            rows = self.db.list_schedule_occurrences(self.sch.id)
            self.assertIn("停用", rows[0]["reason"])
            self.assertIn("窗口", rows[1]["reason"])
            self.threads.assert_not_called()

    def test_changed_schedule_is_rechecked_on_restored_desktop_handoff(self):
        first, second = self.admit(2), self.admit()
        with self.runner.runtime_session(self.path):
            self.assertEqual(self.db.get_run(first)["status"], "running")
            self.assertEqual(self.db.get_run(second)["status"], "queued")
            self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
            self.complete_worker()
            self.assertEqual(self.db.get_run(second)["status"], "failed")
            self.threads.assert_called_once()
            self.assertFalse(self.runner.is_desktop_busy())

    def test_single_owner_and_shutdown_do_not_dispatch_waiting_jobs(self):
        with self.runner.runtime_session(self.path):
            release = self.runner.claim_recording()
            run_id = self.runner.start_workflow_async(self.workflow, self.sch.variables,
                trigger_type="schedule:morning", schedule_occurrence=self.occurrence())
            with self.assertRaises(ValueError):
                self.db.delete_run(run_id)
            with self.assertRaises(RuntimeError), WorkflowRunner().runtime_session(self.path):
                self.fail("two owners")
            self.runner.begin_shutdown()
            release()
            with self.assertRaises(RuntimeError):
                self.runner.claim_recording()
            with self.assertRaises(RuntimeError):
                self.runner.start_workflow_async(self.workflow)
            self.assertEqual(self.db.get_run(run_id)["status"], "queued")
            self.threads.assert_not_called()
        with self.runner.runtime_session(self.path):
            self.assertEqual(self.db.get_run(run_id)["status"], "running")
            self.complete_worker()

    def test_abrupt_process_exit_keeps_commits_and_quarantines_inflight_work(self):
        # Abrupt termination skips Python finally blocks, SQLite cleanup and file unlock.
        env = dict(os.environ, AUTOFORGE_DATA_DIR=str(self.path.parent))
        child = subprocess.run([sys.executable, "-c", """
import os
from app.config import DB_PATH
from app.core.runtime_owner import lock_runtime
from app.database import db
owner = lock_runtime(DB_PATH)
run = db.create_run("test", "child", "manual", 1, {})
complete = db.claim_pool_item("jobs", run)["claim_token"]
db.start_pool_claim(complete)
db.finish_pool_claim(complete, "consumed")
db.claim_pool_item("jobs", run)
inflight = db.claim_pool_item("jobs", run)["claim_token"]
db.start_pool_claim(inflight)
(DB_PATH.parent / "external_result").write_text("done", encoding="utf8")
os._exit(23)
"""], env=env, cwd=Path(__file__).resolve().parent, capture_output=True, timeout=30)
        self.assertEqual(child.returncode, 23, child.stderr)
        self.assertEqual((self.path.parent / "external_result").read_text(encoding="utf8"), "done")
        with self.runner.runtime_session(self.path):
            self.assertEqual([row["status"] for row in self.rows()[:3]], ["consumed", "available", "review"])
            self.assertEqual(self.db.list_runs()[0]["status"], "failed")
            self.threads.assert_not_called()

    def test_failed_thread_creation_does_not_strand_desktop(self):
        self.threads.return_value.start.side_effect = RuntimeError("no thread")
        with self.assertLogs(level="ERROR"):
            rid = self.runner.start_workflow_async(self.workflow, self.sch.variables,
                trigger_type="schedule:morning", schedule_occurrence=self.occurrence())
        self.assertEqual(self.db.get_run(rid)["status"], "failed")
        self.assertFalse(self.runner.is_desktop_busy())
        self.assertFalse(self.db.list_recoverable_scheduled_runs())
