"""Schedule persistence and real scheduler events, with all workflow workers stubbed."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from apscheduler.events import (
    EVENT_JOB_EXECUTED, EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED,
    JobExecutionEvent, JobSubmissionEvent,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.schedules import router
from app.core.runner import WorkflowRunner
from app.core.scheduler import ScheduleManager
from app.database import Database
from app.models import ScheduleCreate, ScheduleUpdate, WorkflowCreate, WorkflowStep, WorkflowUpdate
from app.storage.schedule_schema import schedule_revision, scheduled_instant, workflow_revision


class ScheduleOccurrenceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch("app.database.DB_PATH", root / "test.db"))
        stack.enter_context(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        for module in ("app.core.runner", "app.core.scheduler", "app.api.schedules"):
            stack.enter_context(patch(f"{module}.db", self.db))
        for module in ("app.core.runner", "app.core.scheduler"):
            stack.enter_context(patch(f"{module}.broadcaster"))
        self.runner = WorkflowRunner()
        stack.enter_context(patch("app.core.scheduler.runner", self.runner))
        runtime_threads = stack.enter_context(patch("app.core.runner.threading", wraps=threading))
        runtime_threads.Thread = self.worker = Mock()
        self.manager = ScheduleManager()
        stack.enter_context(patch.object(self.manager, "_launch_retention_hygiene"))
        self.addCleanup(self.manager.shutdown)
        self.wf = self.db.create_workflow(WorkflowCreate(name="data", steps=[WorkflowStep(type="pool_find")]))
        self.sch = self.db.create_schedule(ScheduleCreate(
            workflow_id=self.wf.id, name="orders", trigger_type="interval", interval_seconds=3600,
            variables={"tag": "private-value"},
        ))
        self.now = datetime.now(timezone.utc) - timedelta(seconds=4)
        self.instant = scheduled_instant(self.now)

    def admit(self, *, db=None, instant=None, **kwargs):
        return (db or self.db).create_scheduled_run(
            self.sch.id, instant or self.instant, schedule_revision(self.sch), workflow_revision(self.wf),
            self.wf.id, self.wf.name, "schedule:orders", 1, self.sch.variables, **kwargs,
        )

    def test_concurrent_connections_claim_one_physical_tick_even_after_run_log_prune(self):
        other = Database()
        self.addCleanup(other.close_pooled_connections)
        ready = threading.Barrier(2, timeout=5)

        def claim(db):
            ready.wait()
            return self.admit(db=db)

        with ThreadPoolExecutor(max_workers=2) as workers:
            ids = [rid for rid in workers.map(claim, (self.db, other)) if rid]
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(self.db.list_runs()), 1)
        self.assertEqual(self.db.get_run(ids[0])["status"], "queued")
        self.assertIsNotNone(self.db.get_schedule(self.sch.id).last_run_at)
        self.db.update_run(ids[0], status="completed")
        self.db.delete_run(ids[0])
        same_tick = self.now.astimezone(timezone(timedelta(hours=8))).isoformat()
        self.assertEqual(self.admit(instant=same_tick), "")
        self.assertEqual(self.db.list_schedule_occurrences(self.sch.id)[0]["run_id"], ids[0])
        self.assertEqual(self.db.list_runs(), [])

    def test_failed_run_insert_rolls_back_entire_claim(self):
        with self.db._tx() as conn:
            conn.execute("CREATE TRIGGER reject_run BEFORE INSERT ON runs BEGIN SELECT RAISE(ABORT, 'full'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.admit()
        self.assertEqual(self.db.list_schedule_occurrences(self.sch.id), [])
        self.assertIsNone(self.db.get_schedule(self.sch.id).last_run_at)

    def test_cleanup_preserves_linked_runs_and_recent_outcomes(self):
        rid = self.admit()
        old = scheduled_instant(self.now - timedelta(days=8))
        with self.db._tx() as conn:
            conn.execute("UPDATE schedule_occurrences SET scheduled_for = ? WHERE run_id = ?", (old, rid))
        stale = scheduled_instant(self.now - timedelta(days=9))
        self.db.record_schedule_outcome(self.sch.id, stale, "skipped", "old")
        self.db.record_schedule_outcome(self.sch.id, self.instant, "failed", "recent")
        self.assertEqual(self.db.prune_old_schedule_occurrences(), 1)
        self.assertEqual([r["scheduled_for"] for r in self.db.list_schedule_occurrences(self.sch.id)], [self.instant, old])
        self.db.update_run(rid, status="completed")
        self.assertEqual(self.db.prune_old_schedule_occurrences(), 0)
        self.db.delete_run(rid)
        self.assertEqual(self.db.prune_old_schedule_occurrences(), 1)
        self.assertFalse(self.admit(instant=old))

    def test_real_event_uses_planned_time_and_duplicate_does_not_launch_twice(self):
        self.manager.start()
        received = threading.Event()
        scheduler = self.manager._scheduler
        scheduler.add_listener(lambda event: received.set(), EVENT_JOB_EXECUTED)
        scheduler.modify_job(self.sch.id, next_run_time=self.now)
        self.assertTrue(received.wait(5))
        self.manager._fire_schedule(self.sch.id, self.instant, schedule_revision(self.sch))
        rows = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["scheduled_for"], self.instant)
        self.assertEqual(rows[0]["run_status"], "running")
        self.worker.return_value.start.assert_called_once()
        self.manager.shutdown()
        self.manager.start()
        anchor = datetime.fromisoformat(self.sch.updated_at).timestamp()
        job = self.manager._scheduler.get_job(self.sch.id)
        self.assertEqual((job.next_run_time.timestamp() - anchor) % self.sch.interval_seconds, 0)
        self.assertEqual(self.db.list_recoverable_scheduled_runs(), [])

    def test_skipped_overlap_and_conflict_never_advance_last_run(self):
        self.assertFalse(self.admit(overlapping=True))
        self.assertFalse(self.admit(instant=scheduled_instant(self.now + timedelta(seconds=1)), conflict_reason="busy"))
        rows = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual([r["status"] for r in rows], ["skipped", "skipped"])
        self.assertEqual(rows[0]["reason"], "busy")
        self.assertIsNone(self.db.get_schedule(self.sch.id).last_run_at)
        self.assertEqual(self.db.list_runs(), [])
        self.assertFalse(self.admit())
        self.sch = self.db.update_schedule(self.sch.id, ScheduleUpdate(prevent_overlap=False))
        self.assertTrue(self.admit(instant=scheduled_instant(self.now + timedelta(seconds=2)), overlapping=True))

    def test_disabling_or_editing_a_schedule_invalidates_an_old_tick(self):
        with patch("app.storage.schedule_repo.utc_now_iso", return_value=self.sch.updated_at):
            self.db.update_schedule(self.sch.id, ScheduleUpdate(variables={"tag": "changed"}))
            self.assertFalse(self.admit())
            self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
            self.assertFalse(self.admit(instant=scheduled_instant(self.now + timedelta(seconds=1))))
        self.assertEqual(self.db.list_runs(), [])
        self.assertEqual([r["status"] for r in self.db.list_schedule_occurrences(self.sch.id)], ["skipped", "skipped"])

    def test_workflow_edited_in_same_second_cannot_launch_stale_script(self):
        with patch("app.storage.workflow_repo.utc_now_iso", return_value=self.wf.updated_at):
            self.db.update_workflow(self.wf.id, WorkflowUpdate(mode="script", script_code="changed()"))
        self.assertFalse(self.admit())
        row, = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual(row["status"], "skipped")
        self.assertIn("工作流", row["reason"])
        self.assertEqual(self.db.list_runs(), [])

    def test_recovery_checks_exact_workflow_variables_and_deletion(self):
        rid = self.admit()

        def error():
            candidate, = self.db.list_recoverable_scheduled_runs()
            self.assertEqual(candidate["run_id"], rid)
            self.assertNotIn("private-value", str(candidate))
            return candidate["recovery_error"]

        self.assertEqual(error(), "")
        self.db.upsert_variable("other", "x", is_secret=True)
        self.assertEqual(error(), "")
        self.db.upsert_variable("other", "y")
        self.assertIn("变量", error())
        with patch("app.storage.workflow_repo.utc_now_iso", return_value=self.wf.updated_at):
            self.db.update_workflow(self.wf.id, WorkflowUpdate(mode="script", script_code="secret_source()"))
        self.assertIn("工作流", error())
        self.db.update_schedule(self.sch.id, ScheduleUpdate(variables={"changed": True}))
        self.assertIn("计划配置", error())
        self.db.delete_schedule(self.sch.id)
        self.assertIn("删除", error())

    def test_expired_or_started_run_is_never_an_automatic_retry(self):
        rid = self.admit()
        with self.db._tx() as conn:
            old = scheduled_instant(self.now - timedelta(minutes=5))
            conn.execute("UPDATE schedule_occurrences SET scheduled_for = ? WHERE run_id = ?", (old, rid))
        self.assertIn("窗口", self.db.list_recoverable_scheduled_runs()[0]["recovery_error"])
        self.db.update_run(rid, status="running")
        self.assertEqual(self.db.list_recoverable_scheduled_runs(), [])
        self.assertFalse(self.admit(instant=scheduled_instant(self.now - timedelta(minutes=2))))
        self.assertEqual(self.db.list_schedule_occurrences(self.sch.id)[0]["status"], "missed")

    def test_recovered_dispatch_has_a_single_winner_and_never_mutates_other_jobs(self):
        rid = self.admit()
        other = Database()
        self.addCleanup(other.close_pooled_connections)
        ready = threading.Barrier(2, timeout=5)

        def dispatch(db):
            ready.wait()
            return db.dispatch_recovered_schedule(rid)

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(workers.map(dispatch, (self.db, other)), [True, False])
        run = self.db.get_run(rid)
        self.assertEqual((run["status"], run["current_step"]), ("running", "启动中..."))
        self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
        self.assertFalse(self.db.dispatch_recovered_schedule(rid))
        self.assertEqual(self.db.get_run(rid), run)
        manual = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, {}, queued=True)
        self.assertFalse(self.db.dispatch_recovered_schedule(manual))
        self.assertEqual(self.db.get_run(manual)["status"], "queued")
        self.assertFalse(self.db.dispatch_recovered_schedule("missing"))

    def test_dispatch_rechecks_restored_job_after_waiting_in_queue(self):
        for change, reason in (
            ("expiry", "窗口"), ("disabled", "停用"), ("deleted", "删除"),
            ("schedule", "计划配置"), ("workflow", "工作流"), ("variables", "变量"),
        ):
            with self.subTest(change=change):
                self.sch = self.db.create_schedule(ScheduleCreate(workflow_id=self.wf.id, name=change))
                rid = self.admit()
                candidate, = self.db.list_recoverable_scheduled_runs()
                self.assertEqual(candidate["recovery_error"], "")
                if change == "expiry":
                    old = scheduled_instant(self.now - timedelta(minutes=2))
                    with self.db._tx() as conn:
                        conn.execute("UPDATE schedule_occurrences SET scheduled_for = ? WHERE run_id = ?", (old, rid))
                elif change == "disabled":
                    self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
                elif change == "deleted":
                    self.db.delete_schedule(self.sch.id)
                elif change == "schedule":
                    self.db.update_schedule(self.sch.id, ScheduleUpdate(variables={"new": True}))
                elif change == "workflow":
                    self.wf = self.db.update_workflow(self.wf.id, WorkflowUpdate(name="renamed"))
                else:
                    self.db.upsert_variable("new", "non-secret")
                self.assertFalse(self.db.dispatch_recovered_schedule(rid))
                run = self.db.get_run(rid)
                self.assertEqual(run["status"], "failed")
                self.assertTrue(run["finished_at"])
                self.assertEqual(run["current_step"], "")
                self.assertIn(reason, run["error_message"])

    def test_missed_one_shot_and_scheduler_errors_are_not_resent(self):
        once = self.db.create_schedule(ScheduleCreate(
            name="once", workflow_id=self.wf.id, trigger_type="once", run_at=self.instant,
        ))
        self.manager.start()
        self.manager.reload_all()
        self.assertEqual([r["status"] for r in self.db.list_schedule_occurrences(once.id)], ["missed"])
        self.manager._on_schedule_event(JobExecutionEvent(EVENT_JOB_MISSED, self.sch.id, "default", self.now))
        self.manager._on_schedule_event(JobSubmissionEvent(
            EVENT_JOB_MAX_INSTANCES, self.sch.id, "default", [self.now + timedelta(seconds=1)],
        ))
        instant = scheduled_instant(self.now + timedelta(seconds=2))
        with patch.object(self.runner, "start_workflow_async", side_effect=ValueError("private-value")):
            self.manager._fire_schedule(self.sch.id, instant, schedule_revision(self.sch))
        self.assertFalse(self.admit(instant=instant))
        rows = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual([r["status"] for r in rows], ["failed", "skipped", "missed"])
        self.assertNotIn("private-value", str(rows))
        self.worker.assert_not_called()

    def test_restarting_after_admitted_one_shot_does_not_launch_or_reclassify_it(self):
        once = self.db.create_schedule(ScheduleCreate(
            name="once", workflow_id=self.wf.id, trigger_type="once", run_at=self.instant,
        ))
        self.manager._fire_schedule(once.id, self.instant, schedule_revision(once))
        self.manager.start()
        self.manager.shutdown()
        self.manager.start()
        self.assertIsNone(self.manager.get_next_run_time(once.id))
        row, = self.db.list_schedule_occurrences(once.id)
        self.assertEqual(row["status"], "admitted")
        self.worker.return_value.start.assert_called_once()

    def test_history_api_limits_results_and_omits_sensitive_fields(self):
        rid = self.admit()
        self.db.record_schedule_outcome(self.sch.id, self.instant, "failed", "late duplicate")
        app = FastAPI()
        app.include_router(router)
        with TestClient(app) as client:
            url = f"/api/schedules/{self.sch.id}/occurrences"
            response = client.get(url + "?limit=1")
            self.assertEqual(response.status_code, 200)
            row, = response.json()
            self.assertEqual(row["run_id"], rid)
            self.assertEqual(row["status"], "admitted")
            self.assertEqual(row["run_status"], "queued")
            self.assertNotIn("private-value", response.text)
            self.assertNotIn("revision", response.text)
            self.assertEqual(client.get(url + "?limit=101").status_code, 422)
            self.assertEqual(client.get("/api/schedules/not-found/occurrences").status_code, 404)
