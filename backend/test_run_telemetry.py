"""Run telemetry follows actual dispatch and verified control, without device input."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from app.core.runner import ActiveRunHandle, WorkflowRunner
from app.database import Database
from app.models import ScheduleCreate, WorkflowCreate, WorkflowSettings, WorkflowStep
from app.storage.schedule_schema import schedule_revision, scheduled_instant, workflow_revision


class RunTelemetryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.database.DB_PATH", self.root / "test.db"))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", self.root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        self.enterContext(patch("app.core.runner.db", self.db))
        self.enterContext(patch("app.core.runner.broadcaster"))
        self.runner = WorkflowRunner()
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="test", steps=[WorkflowStep(type="log_message")],
            settings=WorkflowSettings(show_hud=False, screenshot_on_error=False),
        ))

    def create(self, *, queued=False):
        return self.db.create_run(self.wf.id, self.wf.name, "manual", 1, {}, queued=queued)

    def state(self, run_id):
        run = self.db.get_run(run_id)
        return run["status"], run["dispatched"], run["takeover_count"]

    def scheduled(self):
        schedule = self.db.create_schedule(ScheduleCreate(name="clock", workflow_id=self.wf.id))
        return self.db.create_scheduled_run(
            schedule.id, scheduled_instant(datetime.now(timezone.utc)),
            schedule_revision(schedule), workflow_revision(self.wf),
            self.wf.id, self.wf.name, "schedule:clock", 1, {},
        )

    def test_restart_distinguishes_waiting_from_dispatched_even_without_steps(self):
        direct, active, waiting = self.create(), self.create(queued=True), self.create(queued=True)
        self.assertEqual(self.state(direct), ("running", 1, 0))
        self.assertEqual(self.state(waiting), ("queued", 0, None))
        self.assertTrue(self.db.dispatch_queued_run(active))
        self.db.record_run_takeover(active)
        self.assertFalse(self.db.dispatch_queued_run(active))
        self.db.close_interrupted_runs()
        self.assertEqual(self.state(direct), ("failed", 1, 0))
        self.assertEqual(self.state(active), ("failed", 1, 1))
        self.assertEqual(self.state(waiting), ("failed", 0, None))
        self.assertFalse(self.db.dispatch_queued_run(waiting))

    def test_old_queue_dispatches_once_without_inventing_historical_counts(self):
        old, waiting = self.create(), self.scheduled()
        self.assertEqual(self.state(waiting), ("queued", 0, None))
        with self.db._tx() as conn:
            conn.execute("UPDATE runs SET dispatched = NULL, takeover_count = NULL")
        self.db.close_interrupted_runs()
        self.assertEqual(self.state(old), ("failed", None, None))
        self.assertTrue(self.db.dispatch_recovered_schedule(waiting))
        self.assertEqual(self.state(waiting), ("running", 1, 0))
        self.assertFalse(self.db.dispatch_recovered_schedule(waiting))

    def test_cancelled_or_already_dispatched_schedule_cannot_relaunch(self):
        cancelled, inconsistent = self.scheduled(), self.scheduled()
        self.db.fail_schedule_recovery(cancelled, "expired")
        self.assertEqual(self.state(cancelled), ("failed", 0, None))
        self.db.update_run(inconsistent, dispatched=1, takeover_count=1)
        self.assertFalse(self.db.dispatch_queued_schedule(inconsistent, recovered=False))
        self.assertEqual(self.state(inconsistent), ("stopped", 1, 1))

    def test_status_projection_skips_payloads_and_log_loading(self):
        run_id = self.create()
        self.db.add_run_log(run_id, "info", "test", extra={"source": "log"})
        self.db.update_run(run_id, variables={"large": "payload"}, result={"ok": True})
        (summary,) = self.db.list_runs(workflow_id=self.wf.id)
        self.assertEqual(summary, self.db.get_run(run_id, include_logs=False))
        self.assertNotIn("logs", summary)
        full = self.db.get_run(run_id)
        self.assertEqual(full.pop("logs")[0]["extra"], {"source": "log"})
        self.assertEqual(summary, full)
        with patch("app.storage.run_repo.json.loads", side_effect=AssertionError("unexpected JSON parse")):
            self.assertIsNone(self.db.get_run_status("missing"))
            self.assertEqual(self.db.get_run_status(run_id), {
                "id": run_id, "status": "running", "version_number": None, "error_message": None,
            })

    def test_late_takeover_write_survives_worker_completion(self):
        run_id = self.create()
        handle = ActiveRunHandle(run_id, self.wf.id, self.wf.name)
        handle.assistance = {"id": "ticket"}
        self.runner._active_runs[run_id] = handle
        end = Mock()
        pending = self.runner.claim_remote(run_id, "ticket", end)
        self.db.update_run(run_id, status="completed")
        del self.runner._active_runs[run_id]
        pending()
        self.runner.release_remote(end)
        self.assertEqual(self.state(run_id), ("completed", 1, 1))

    def test_approval_needs_control_and_reconnects_do_not_inflate_count(self):
        run_id = self.create()
        handle = ActiveRunHandle(run_id, self.wf.id, self.wf.name)
        self.runner._active_runs[run_id] = handle
        end = Mock()
        self.assertIsNone(self.runner.claim_remote("", "", end))
        self.runner.release_remote(end)
        handle.approval_takeover = {"id": "approval"}
        with self.assertRaises(RuntimeError):
            self.runner.claim_remote(run_id, "bad", end)
        self.runner.claim_remote(run_id, "approval", end)
        self.runner.release_remote(end)  # negotiation ended without an authorized heartbeat
        self.assertEqual(self.state(run_id), ("running", 1, 0))
        connected = self.runner.claim_remote(run_id, "approval", end)
        connected()
        connected()
        self.runner.release_remote(end)
        self.assertIsNone(self.runner.claim_remote(run_id, "approval", end))
        self.runner.release_remote(end)
        self.assertEqual(self.state(run_id), ("running", 1, 1))
        handle.approval_takeover = None
        handle.assistance = {"id": "next"}
        self.runner.claim_remote(run_id, "next", end)()
        self.runner.release_remote(end)
        self.assertEqual(self.state(run_id), ("running", 1, 2))

    async def test_only_fresh_usable_control_heartbeat_triggers_one_write(self):
        from app.api import remote
        from app.core import remote_media
        from app.core.remote import DesktopAccess

        run_id = self.create()
        handle = ActiveRunHandle(run_id, self.wf.id, self.wf.name)
        handle.assistance = {"id": "assist"}
        self.runner._active_runs[run_id] = handle
        access = DesktopAccess(self.root / "test-access.json")
        for module in (remote, remote_media):
            self.enterContext(patch.object(module, "access", access))
        self.enterContext(patch.object(access, "valid", return_value=True))
        self.enterContext(patch.object(remote, "runner", self.runner))
        self.enterContext(patch.object(remote, "broadcaster"))
        self.enterContext(patch.object(remote_media, "desktop_size", return_value=(100, 100)))
        self.enterContext(patch.object(remote_media, "list_monitors", return_value=[]))
        self.enterContext(patch.object(remote_media.Session, "supervise"))
        self.enterContext(patch("app.core.remote.InputEngine"))
        request = remote.DesktopRequest(nonce="a" * 32, proof="b" * 64, run_id=run_id, ticket="assist")
        session = remote.claim(request, "a" * 64, "1234", [])
        self.addCleanup(session.pool.shutdown)
        self.addAsyncCleanup(session.pc.close)
        await session.task
        beat = {"op": "alive", "tick": time.monotonic() * 1000}
        session.receive(dict(beat, tick=beat["tick"] - 2000), False)
        session.unavailable = True
        session.receive(beat, False)
        session.unavailable = False
        session.local_until = time.monotonic() + 1
        session.receive(beat, False)
        self.assertIsNone(session.takeover_write)
        session.local_until = 0
        session.receive(beat, False)
        write = session.takeover_write
        session.receive(beat, False)
        self.assertIs(write, session.takeover_write)
        await write
        self.assertEqual(self.state(run_id), ("running", 1, 1))
        self.runner.release_remote(access.disconnect)

    def test_worker_preserves_unknown_zero_and_reported_tokens_even_on_failure(self):
        for engine in ("InputEngine", "VisionEngine", "UIAEngine", "WebSession"):
            self.enterContext(patch("app.core.runner." + engine))
        bridge = self.enterContext(patch("app.core.runner.AIBridge")).return_value

        for amount, expected in ((Mock(), None), (None, None), (0, 0), (43, 43)):
            with self.subTest(tokens=expected):
                run_id = self.create()
                handle = ActiveRunHandle(run_id, self.wf.id, self.wf.name)
                self.runner._run_lanes[run_id] = "parallel_background"
                bridge.reported_tokens = amount
                failure = RuntimeError("failed after model call") if expected == 43 else None
                with patch.object(self.runner, "_run_steps_list", return_value=1, side_effect=failure):
                    self.runner._run_worker(handle, self.wf, {}, None, None, None, False, {})
                run = self.db.get_run(run_id)
                self.assertEqual(run["status"], "failed" if failure else "completed")
                self.assertEqual(run["run_ai_tokens"], expected)
