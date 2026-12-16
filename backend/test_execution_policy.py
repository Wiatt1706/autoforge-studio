"""Desktop admission, handoff and queue tests without actual devices or windows."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from app.core.execution_policy import classify_workflow_concurrency
from app.core.recorder import ActionRecorder
from app.core.runner import WorkflowRunner
from app.database import Database
from app.models import WorkflowCreate, WorkflowSettings, WorkflowStep


class ExecutionPolicyTests(unittest.TestCase):
    def test_background_preference_cannot_override_device_requirements(self):
        settings = WorkflowSettings(concurrency_mode="parallel_background", browser_mode="persistent", headless=True)
        for node in (
            WorkflowStep(type="mouse_click"),
            WorkflowStep(type="ai_agent", params={"scope": "web", "allow_human_fallback": True}),
            WorkflowStep(type="ai_agent", params={"scope": "auto", "allow_human_fallback": False}),
            WorkflowStep(type="human_approval", params={"capture_mode": "none", "allow_takeover": True}),
            WorkflowStep(type="web_connect", params={"mode": "cdp", "headless": True}),
            WorkflowStep(type="call_workflow"),
            WorkflowStep(type="python_script"),
        ):
            with self.subTest(node=node.type, params=node.params):
                nested = WorkflowStep(type="loop", children=[WorkflowStep(type="condition_if", params={"cond_type": "var_check"}, else_children=[node])])
                wf = WorkflowCreate(name="nested", steps=[nested], settings=settings)
                self.assertEqual(classify_workflow_concurrency(wf), "exclusive_desktop")

    def test_pure_data_and_unattended_headless_web_allow_parallel_runs(self):
        settings = WorkflowSettings(browser_mode="persistent", headless=True)
        wf = WorkflowCreate(name="data", settings=settings, steps=[
            WorkflowStep(type="pool_find"),
            WorkflowStep(type="pool_push"),
            WorkflowStep(type="mouse_click", enabled=False),
            WorkflowStep(type="ai_agent", params={"scope": "web", "allow_human_fallback": False}),
        ])
        self.assertEqual(classify_workflow_concurrency(wf), "parallel_background")
        wf.settings.headless = False
        self.assertEqual(classify_workflow_concurrency(wf), "exclusive_desktop")

    def test_script_uses_resolved_steps_and_fails_closed_for_arbitrary_code(self):
        for code, expected in (
            ("ctx.ai.agent('查看窗口', scope='desktop')", "exclusive_desktop"),
            ("ctx.vars['r'] = ctx.ai.agent('查看窗口', **options)", "exclusive_desktop"),
            ("if ctx.mouse.pos():\n    ctx.log('check')", "exclusive_desktop"),
            ("while ctx.window.find('工作台'):\n    ctx.sleep(1)", "exclusive_desktop"),
            ("custom_task()", "exclusive_desktop"),
            ("ctx.vars['r'] = 'fixed'", "parallel_background"),
            ("ctx.pool.push('orders', 'one')", "parallel_background"),
        ):
            with self.subTest(code=code):
                wf = WorkflowCreate(name="script", mode="script", script_code=code)
                self.assertEqual(classify_workflow_concurrency(wf), expected)


class DesktopAdmissionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch("app.database.DB_PATH", root / "test.db"))
        stack.enter_context(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        stack.enter_context(patch("app.core.runner.db", self.db))
        stack.enter_context(patch("app.core.runner.broadcaster"))
        self.runner = WorkflowRunner()
        # Run admission and SQLite transitions, but never execute a workflow body.
        runtime_threads = stack.enter_context(patch("app.core.runner.threading", wraps=threading))
        runtime_threads.Thread = Mock()
        self.preview = stack.enter_context(patch.object(self.runner, "_test_single_step"))
        self.recorder = ActionRecorder()
        self.recorder.claim_desktop = self.runner.claim_recording
        stack.enter_context(patch("app.core.runner.recorder", self.recorder))
        stack.enter_context(patch("app.core.remote.access", busy=False))
        stack.enter_context(patch("app.core.hotkey_manager.hotkey_manager"))
        stack.enter_context(patch("app.core.recorder.mouse.Listener"))
        self.keyboard = stack.enter_context(patch("app.core.recorder.keyboard.Listener"))
        self.addCleanup(self.recorder.stop, discard=True)
        self.addCleanup(self.recorder.set_callbacks)
        self.desktop = self.db.create_workflow(WorkflowCreate(name="desktop", steps=[WorkflowStep(type="ai_agent")]))
        self.data = self.db.create_workflow(WorkflowCreate(name="data", steps=[WorkflowStep(type="pool_find")]))

    def preview_step(self):
        return self.runner.test_single_step(self.desktop.steps[0], {}, self.desktop.settings)

    def assert_desktop_reserved(self):
        self.assertTrue(self.runner.is_desktop_busy())
        self.assertTrue(self.runner.queue_snapshot()["desktop_busy"])
        with self.assertRaises(RuntimeError):
            self.runner.claim_remote("", "", Mock())
        with self.assertRaises(RuntimeError):
            self.runner.claim_recording()
        self.assertFalse(self.preview_step()["ok"])

    def test_recording_blocks_preview_and_remote_but_not_background_work(self):
        self.recorder.start()
        self.assert_desktop_reserved()
        skipped = self.runner.start_workflow_async(self.desktop, on_conflict="skip")
        queued = self.runner.start_workflow_async(self.desktop)
        data = self.runner.start_workflow_async(self.data)
        self.assertEqual(self.db.get_run(skipped)["status"], "stopped")
        self.assertEqual(self.db.get_run(queued)["status"], "queued")
        self.assertEqual(self.db.get_run(data)["status"], "running")
        self.assertEqual(self.runner.queue_snapshot()["background_running"], 1)
        self.recorder.stop(discard=True)
        self.assertEqual(self.runner.queue_snapshot()["desktop_run_id"], queued)
        self.assertEqual(self.db.get_run(queued)["status"], "running")
        self.preview.assert_not_called()

    def test_simultaneous_recording_and_remote_claims_grant_exactly_one_lease(self):
        ready = threading.Barrier(2, timeout=5)
        disconnect = Mock()

        def acquire(remote):
            ready.wait()
            try:
                if remote:
                    self.runner.claim_remote("", "", disconnect)
                    return lambda: self.runner.release_remote(disconnect)
                return self.runner.claim_recording()
            except RuntimeError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            leases = [release for release in workers.map(acquire, [False, True]) if release]
        self.assertEqual(len(leases), 1)
        self.assertTrue(self.runner.is_desktop_busy())
        leases[0]()
        self.assertFalse(self.runner.is_desktop_busy())

    def test_stale_recording_release_cannot_end_a_new_recording(self):
        previous = self.runner.claim_recording()
        previous()
        current = self.runner.claim_recording()
        previous()
        self.assertTrue(self.runner.is_desktop_busy())
        current()
        self.assertFalse(self.runner.is_desktop_busy())

    def test_preview_failure_releases_and_dispatches_the_highest_priority_job(self):
        def fail_preview(*_):
            self.assert_desktop_reserved()
            self.runner.start_workflow_async(self.desktop, priority=7)
            self.runner.start_workflow_async(self.desktop, priority=2)
            self.assertEqual(self.runner.queue_snapshot()["queued_count"], 2)
            raise ValueError("preview error")

        self.preview.side_effect = fail_preview
        with self.assertRaisesRegex(ValueError, "preview error"):
            self.preview_step()
        after = self.runner.queue_snapshot()
        self.assertEqual([entry["priority"] for entry in after["queued"]], [7])
        self.assertEqual(self.db.get_run(after["desktop_run_id"])["status"], "running")
        self.preview.assert_called_once()

    def test_remote_release_starts_replay_and_only_owner_can_handoff_to_recording(self):
        disconnect = Mock()
        self.runner.claim_remote("", "", disconnect)
        self.assert_desktop_reserved()
        run_id = self.runner.start_workflow_async(self.data, then_record=True)
        self.assertEqual(self.db.get_run(run_id)["status"], "queued")
        self.runner.release_remote(disconnect)
        self.assertEqual(self.runner.queue_snapshot()["desktop_run_id"], run_id)
        self.assert_desktop_reserved()
        with self.assertRaises(RuntimeError):
            self.recorder.start(owner_run_id="wrong")
        self.recorder.start(owner_run_id=run_id)
        self.assertTrue(self.recorder.is_recording)
        self.recorder.stop(discard=True)
        self.assertEqual(self.runner.queue_snapshot()["desktop_run_id"], run_id)

    def test_listener_start_failure_and_save_failure_release_desktop(self):
        self.keyboard.return_value.start.side_effect = OSError("hook failed")
        with self.assertRaisesRegex(OSError, "hook failed"):
            self.recorder.start()
        self.assertFalse(self.recorder.is_recording)
        self.assertFalse(self.runner.is_desktop_busy())
        self.keyboard.return_value.start.side_effect = None
        self.recorder.start()
        queued = self.runner.start_workflow_async(self.desktop)
        self.recorder.set_callbacks(on_finish=Mock(side_effect=ValueError("save failed")))
        with self.assertRaisesRegex(ValueError, "save failed"):
            self.recorder.stop()
        self.assertFalse(self.recorder.is_recording)
        self.assertEqual(self.runner.queue_snapshot()["desktop_run_id"], queued)
