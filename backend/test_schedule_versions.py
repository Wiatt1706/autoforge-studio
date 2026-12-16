"""End-to-end schedule binding and recovery with isolated SQLite and no actual device actions."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.api import runs, schedules
from app.core.runner import WorkflowRunner
from app.core.scheduler import ScheduleManager
from app.database import Database
from app.models import ScheduleCreate, ScheduleUpdate, WorkflowCreate, WorkflowStep, WorkflowUpdate
from app.storage.schedule_schema import (
    init_schedule_schema, schedule_revision, scheduled_instant, workflow_revision,
)


class VersionedScheduleTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "test.db"
        self.enterContext(patch("app.database.DB_PATH", self.path))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        for module in ("app.core.scheduler", "app.core.runner", "app.api.schedules", "app.api.runs"):
            self.enterContext(patch(module + ".db", self.db))
        self.runner = WorkflowRunner()
        self.enterContext(patch("app.core.scheduler.runner", self.runner))
        self.enterContext(patch("app.core.runner.broadcaster"))
        self.enterContext(patch("app.core.scheduler.broadcaster"))
        runtime = self.enterContext(patch("app.core.runner.threading", wraps=threading))
        runtime.Thread = self.worker = Mock()
        self.manager = ScheduleManager()
        self.child = self.db.create_workflow(WorkflowCreate(
            name="child", steps=[WorkflowStep(type="log_message", params={"message": "child-v1"})]))
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="parent", variables={"source": "snapshot-only"},
            steps=[WorkflowStep(type="call_workflow", params={"workflow_id": self.child.id})]))
        self.version = self.publish(self.wf.id)
        self.sch = self.db.create_schedule(ScheduleCreate(
            workflow_id=self.wf.id, name="daily", version_id=self.version["id"],
            trigger_type="interval", interval_seconds=3600, variables={"region": "test-only"},
        ))
        self.now = datetime.now(timezone.utc) - timedelta(seconds=5)
        self.instant = scheduled_instant(self.now)

    def publish(self, workflow_id):
        revision = self.db.list_workflow_versions(workflow_id)["draft_revision"]
        return self.db.publish_workflow(workflow_id, revision)

    def admit(self, schedule, wf, revision=None):
        return self.db.create_scheduled_run(
            schedule.id, self.instant, revision or schedule_revision(schedule), workflow_revision(wf),
            wf.id, wf.name, "schedule:daily", 1, {**wf.variables, **schedule.variables},
        )

    def change_drafts(self):
        self.db.update_workflow(self.wf.id, WorkflowUpdate(name="parent-v2", variables={"new": True},
            steps=[WorkflowStep(type="log_message", params={"message": "changed"})]))
        self.db.delete_workflow(self.child.id)

    def client(self):
        app = FastAPI()
        app.include_router(schedules.router)
        return self.enterContext(TestClient(app))

    def test_old_schedule_and_ledger_migrate_with_matching_draft_digest(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE schedules(id TEXT);
            INSERT INTO schedules VALUES ('existing');
            CREATE TABLE schedule_occurrences(schedule_id TEXT, scheduled_for TEXT);
            INSERT INTO schedule_occurrences VALUES ('existing', 'old-tick');
        """)
        init_schedule_schema(conn)
        init_schedule_schema(conn)
        for table in ("schedules", "schedule_occurrences"):
            row = conn.execute(f"SELECT version_id, version_number FROM {table}").fetchone()
            self.assertEqual(tuple(row), ("", None))
        schedule = self.db.create_schedule(ScheduleCreate(name="legacy", workflow_id=self.wf.id))
        old_fields = {"workflow_id", "name", "enabled", "trigger_type", "cron_expr", "interval_seconds",
                      "run_at", "variables", "prevent_overlap", "max_retries", "updated_at"}
        raw = json.dumps(schedule.model_dump(include=old_fields), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        old_digest = sha256(raw.encode("utf-8")).hexdigest()
        self.assertEqual(schedule_revision(schedule), old_digest)
        self.assertTrue(self.admit(schedule, self.wf, revision=old_digest))
        candidate, = self.db.list_recoverable_scheduled_runs()
        self.assertEqual((candidate["recovery_error"], candidate["version_id"]), ("", ""))

    def test_create_update_and_explicit_unpin_validate_ownership(self):
        client = self.client()
        url = "/api/schedules"
        body = {"workflow_id": self.wf.id, "name": "new", "version_id": self.version["id"]}
        response = client.post(url, json=body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version_number"], 1)
        edit = url + "/" + response.json()["id"]
        foreign = self.publish(self.child.id)["id"]
        for version_id in ("not-found", foreign, None):
            self.assertEqual(client.post(url, json={**body, "version_id": version_id}).status_code, 422)
            self.assertEqual(client.put(edit, json={"version_id": version_id}).status_code, 422)
        disabled = client.put(edit, json={"enabled": False}).json()
        self.assertEqual(disabled["version_id"], self.version["id"])
        unpinned = client.put(edit, json={"version_id": ""}).json()
        self.assertEqual((unpinned["version_id"], unpinned["version_number"]), ("", None))
        self.assertEqual(len(self.db.list_schedules()), 2)

    def test_scheduler_uses_published_root_children_and_variables_after_edits(self):
        self.change_drafts()
        with patch.object(self.runner, "start_workflow_async", wraps=self.runner.start_workflow_async) as start:
            self.manager._fire_schedule(self.sch.id, self.instant, schedule_revision(self.sch))
        self.worker.return_value.start.assert_called_once()
        self.assertEqual(start.call_args.args[0].name, "parent")
        bundle = start.call_args.kwargs["frozen_workflows"]
        self.assertEqual(bundle[self.child.id].steps[0].params["message"], "child-v1")
        row, = self.db.list_schedule_occurrences(self.sch.id)
        run = self.db.get_run(row["run_id"])
        for entry in (row, run):
            self.assertEqual(entry["version_id"], self.version["id"])
            self.assertEqual(entry["version_number"], 1)
        self.assertEqual(run["variables"], {"source": "snapshot-only", "region": "test-only"})
        self.assertEqual(run["status"], "running")
        self.assertNotIn("snapshot-only", str(row))

    def test_restored_pinned_run_ignores_edits_and_rechecks_at_dispatch(self):
        rid = self.admit(self.sch, self.wf)
        self.change_drafts()
        candidate, = self.db.list_recoverable_scheduled_runs()
        self.assertEqual(candidate["recovery_error"], "")
        self.assertEqual(candidate["version_id"], self.version["id"])
        self.assertTrue(self.db.dispatch_recovered_schedule(rid))
        self.assertFalse(self.db.dispatch_recovered_schedule(rid))
        self.assertEqual(self.db.get_run(rid)["status"], "running")

    def test_live_queue_stops_pinned_run_if_schedule_changed_during_wait(self):
        self.db.update_workflow(self.child.id, WorkflowUpdate(name="child-v2"))
        new_id = self.publish(self.wf.id)["id"]
        for change, update, reason in (
            ("repin", ScheduleUpdate(version_id=new_id), "计划配置"),
            ("unpin", ScheduleUpdate(version_id=""), "计划配置"),
            ("disable", ScheduleUpdate(enabled=False), "停用"),
            ("edit", ScheduleUpdate(variables={"region": "changed"}), "计划配置"),
            ("delete", None, "删除"),
        ):
            with self.subTest(change=change):
                sch = self.db.create_schedule(ScheduleCreate(
                    workflow_id=self.wf.id, name=change, version_id=self.version["id"]))
                release = self.runner.claim_recording()
                self.manager._fire_schedule(sch.id, self.instant, schedule_revision(sch))
                row, = self.db.list_schedule_occurrences(sch.id)
                self.assertEqual(row["run_status"], "queued")
                if update is None:
                    self.db.delete_schedule(sch.id)
                else:
                    self.db.update_schedule(sch.id, update)
                release()
                self.worker.assert_not_called()
                run = self.db.get_run(row["run_id"])
                self.assertEqual((run["status"], run["current_step"]), ("stopped", ""))
                self.assertTrue(run["finished_at"])
                self.assertIn(reason, run["error_message"])
                row, = self.db.list_schedule_occurrences(sch.id)
                self.assertEqual((row["reason"], row["version_number"]), (run["error_message"], 1))

    def test_same_second_reenable_cannot_revive_pending_run(self):
        release = self.runner.claim_recording()
        self.manager._fire_schedule(self.sch.id, self.instant, schedule_revision(self.sch))
        with patch("app.storage.schedule_repo.utc_now_iso", return_value=self.sch.updated_at):
            self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=False))
            sch = self.db.update_schedule(self.sch.id, ScheduleUpdate(enabled=True))
        self.assertTrue(sch.enabled)
        self.assertNotEqual(schedule_revision(sch), schedule_revision(self.sch))
        release()
        self.worker.assert_not_called()
        row, = self.db.list_schedule_occurrences(sch.id)
        self.assertEqual(row["run_status"], "stopped")

    def test_live_queue_allows_one_shot_beyond_recovery_window(self):
        sch = self.db.create_schedule(ScheduleCreate(
            workflow_id=self.wf.id, name="once", version_id=self.version["id"],
            trigger_type="once", run_at=self.instant))
        release = self.runner.claim_recording()
        self.manager._fire_schedule(sch.id, self.instant, schedule_revision(sch))
        row, = self.db.list_schedule_occurrences(sch.id)
        self.assertEqual(row["run_status"], "queued")
        self.change_drafts()
        self.db.upsert_variable("later", "after admission")
        with patch("app.storage.schedule_repo._in_dispatch_window", return_value=False):
            candidate, = self.db.list_recoverable_scheduled_runs()
            self.assertIn("窗口", candidate["recovery_error"])
            release()
        self.worker.return_value.start.assert_called_once()
        handle, job = self.worker.call_args.kwargs["args"]
        self.assertEqual(handle.run_id, row["run_id"])
        self.assertEqual(job.frozen_workflows[self.child.id].name, "child")
        self.assertNotIn("later", job.merged_vars)
        self.assertEqual(self.db.get_run(row["run_id"])["status"], "running")

    def test_live_draft_queue_keeps_original_admission(self):
        sch = self.db.create_schedule(ScheduleCreate(workflow_id=self.wf.id, name="draft"))
        release = self.runner.claim_recording()
        self.manager._fire_schedule(sch.id, self.instant, schedule_revision(sch))
        self.db.update_workflow(self.wf.id, WorkflowUpdate(name="changed"))
        release()
        self.worker.return_value.start.assert_called_once()
        handle, job = self.worker.call_args.kwargs["args"]
        self.assertEqual((handle.version_id, job.workflow.name), ("", self.wf.name))

    def test_manual_version_job_does_not_require_schedule(self):
        release = self.runner.claim_recording()
        rid = self.runner.start_workflow_async(self.wf, version_id=self.version["id"])
        self.db.delete_schedule(self.sch.id)
        release()
        self.worker.return_value.start.assert_called_once()
        self.assertEqual(self.db.get_run(rid)["status"], "running")

    def test_startup_runs_the_captured_child_after_its_draft_was_deleted(self):
        rid = self.admit(self.sch, self.wf)
        self.change_drafts()
        for name in ("InputEngine", "VisionEngine", "UIAEngine", "WebSession", "AIBridge",
                     "minimize_studio_windows", "restore_studio_windows", "capture_to_file",
                     "RuntimeHUDProcess", "HumanInterventionGuard"):
            self.enterContext(patch("app.core.runner." + name))
        self.enterContext(patch("app.engine.telemetry.db", self.db))
        with self.runner.runtime_session(self.path):
            self.worker.return_value.start.assert_called_once()
            worker = self.worker.call_args.kwargs
            handle, job = worker["args"]
            self.assertEqual(handle.run_id, rid)
            self.assertEqual(handle.version_number, 1)
            self.assertEqual(job.frozen_workflows[self.child.id].name, "child")
            with patch.object(self.db, "get_workflow", side_effect=AssertionError("draft used")):
                worker["target"](*worker["args"])
            run = self.db.get_run(rid)
            self.assertEqual(run["status"], "completed", run["error_message"])
            self.assertIn("child-v1", [log["message"] for log in run["logs"]])

    def test_stale_tick_retains_original_binding_if_rebound_before_or_during_dispatch(self):
        self.db.update_workflow(self.child.id, WorkflowUpdate(name="child-v2"))
        new_id = self.publish(self.wf.id)["id"]
        new = self.db.update_schedule(self.sch.id, ScheduleUpdate(version_id=new_id))
        self.assertEqual(new.version_number, 2)
        original = schedule_revision(self.sch)
        self.manager._fire_schedule(self.sch.id, self.instant, original, self.version["id"], 1)
        result = self.db.create_scheduled_run(
            self.sch.id, scheduled_instant(self.now + timedelta(seconds=1)), original,
            workflow_revision(self.wf), self.wf.id, self.wf.name, "schedule:daily", 1, {},
            expected_version_id=self.version["id"], expected_version_number=1,
        )
        self.assertEqual(result, "")
        self.worker.assert_not_called()
        rows = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual([(r["status"], r["version_number"]) for r in rows], [("skipped", 1), ("skipped", 1)])

    def test_repin_only_child_change_cancels_stale_queue_and_preserves_history(self):
        rid = self.admit(self.sch, self.wf)
        self.db.update_workflow(self.child.id, WorkflowUpdate(name="child-v2"))
        next_id = self.publish(self.wf.id)["id"]
        new = self.db.update_schedule(self.sch.id, ScheduleUpdate(version_id=next_id))
        self.assertEqual(new.version_number, 2)
        same_time = new.model_copy(update={"updated_at": self.sch.updated_at})
        self.assertNotEqual(schedule_revision(same_time), schedule_revision(self.sch))
        self.assertFalse(self.db.dispatch_recovered_schedule(rid))
        self.assertIn("计划配置", self.db.get_run(rid)["error_message"])
        self.db.delete_run(rid)
        row, = self.db.list_schedule_occurrences(self.sch.id)
        self.assertEqual((row["version_id"], row["version_number"]), (self.version["id"], 1))
        self.assertIsNone(row["run_status"])

    def test_corrupt_snapshot_cannot_launch_or_recover_and_can_still_be_disabled(self):
        rid = self.admit(self.sch, self.wf)
        with self.db._tx() as conn:
            conn.execute("UPDATE workflow_versions SET snapshot_enc = 'invalid' WHERE id = ?", (self.version["id"],))
        self.assertFalse(self.db.dispatch_recovered_schedule(rid))
        tick = scheduled_instant(self.now + timedelta(seconds=1))
        self.manager._fire_schedule(self.sch.id, tick, schedule_revision(self.sch))
        row = self.db.list_schedule_occurrences(self.sch.id)[0]
        self.assertEqual((row["status"], row["version_number"]), ("failed", 1))
        self.assertIn("版本", row["reason"])
        self.worker.assert_not_called()
        client = self.client()
        url = "/api/schedules/" + self.sch.id
        self.assertEqual(client.put(url, json={"enabled": False}).status_code, 200)
        self.assertEqual(client.put(url, json={"enabled": True}).status_code, 422)
        self.assertFalse(self.db.get_schedule(self.sch.id).enabled)

    def test_mismatched_run_or_occurrence_never_dispatches(self):
        rid = self.admit(self.sch, self.wf)
        with self.db._tx() as conn:
            conn.execute("UPDATE runs SET version_id = '' WHERE id = ?", (rid,))
        self.assertIn("版本", self.db.list_recoverable_scheduled_runs()[0]["recovery_error"])
        with self.db._tx() as conn:
            conn.execute("UPDATE runs SET version_id = ? WHERE id = ?", (self.version["id"], rid))
            conn.execute("UPDATE schedule_occurrences SET version_number = 99 WHERE run_id = ?", (rid,))
        self.assertFalse(self.db.dispatch_recovered_schedule(rid))
        self.assertEqual(self.db.get_run(rid)["status"], "failed")

    def test_mobile_snapshot_exposes_only_the_version_reference(self):
        active = {"run_id": "abc", "version_id": self.version["id"], "version_number": 1,
                  "variables": {"private": True}}
        with patch.object(runs.runner, "active_runs_info", return_value=[active]):
            data = runs.mobile_snapshot(Response(), "schedules")
        for entry in (data["stats"]["active_runs"][0], data["schedules"][0]):
            self.assertEqual((entry["version_id"], entry["version_number"]), (self.version["id"], 1))
            self.assertNotIn("variables", entry)
        self.assertNotIn("snapshot-only", str(data))
        self.assertNotIn("test-only", str(data))
