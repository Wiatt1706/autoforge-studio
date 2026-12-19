"""Runo contracts use the normal Studio APIs with a private workflow database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import runs, workflows
from app.core.runner import ActiveRunHandle, StopRequestedError, TakeoverRecordError, WorkflowRunner
from app.database import Database
from app.models import WorkflowCreate, WorkflowStep, WorkflowUpdate


class RunoTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.database.DB_PATH", directory / "test.db"))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", directory / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        self.enterContext(patch("app.core.runner.db", self.db))
        for module in (runs, workflows):
            self.enterContext(patch.object(module, "db", self.db))
        app = FastAPI()
        app.include_router(workflows.router)
        app.include_router(runs.router)
        self.client = self.enterContext(TestClient(app))
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="test", steps=[WorkflowStep(type="wait", params={"ms": 200})],
            variables={"private": "test-secret"},
        ))
        self.path = "/api/workflows/" + self.wf.id

    def test_preview_and_revision_match_the_dispatched_copy(self):
        rows = self.client.get("/api/workflows/summaries").json()
        self.assertIn({"id": self.wf.id, "name": "test", "description": "", "step_count": 1}, rows)
        with patch.object(workflows.runner, "start_workflow_async", return_value="run_test") as start:
            report = self.client.get(self.path + "/preview").json()
            self.assertNotIn("test-secret", str(report))
            self.assertEqual(report["edit_revision"], self.wf.edit_revision)
            self.db.update_workflow(self.wf.id, WorkflowUpdate(name="changed"))
            body = {"expected_edit_revision": report["edit_revision"]}
            self.assertEqual(self.client.post(self.path + "/run", json=body).status_code, 409)
            start.assert_not_called()
            body["expected_edit_revision"] = self.client.get(self.path + "/preview").json()["edit_revision"]
            self.assertEqual(self.client.post(self.path + "/run", json=body).status_code, 200)
            self.assertEqual(start.call_args.args[0].edit_revision, body["expected_edit_revision"])
            self.assertTrue(start.call_args.args[0].settings.show_hud)
            response = self.client.post(self.path + "/run", json={**body, "companion_hud": True})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(start.call_args.args[0].settings.show_hud)
            self.assertTrue(self.db.get_workflow(self.wf.id).settings.show_hud)

    def test_read_only_commands_do_not_control_other_tasks(self):
        with patch.object(workflows, "execute_control_command", return_value={"reply": "ok"}) as control:
            for prompt in ["停止", "暂停", "继续"]:
                response = self.client.post("/api/workflows/architect", json={"prompt": prompt, "allow_mutations": False})
                self.assertIn("未操作", response.json()["reply"])
            control.assert_not_called()
            self.client.post("/api/workflows/architect", json={"prompt": "停止"})
            control.assert_called_once_with("stop")

    def test_model_choice_only_changes_the_current_request(self):
        config = self.db.get_global_config()
        config.ai_model = "main"
        config.ai_fast_model = "quick"
        config.ai_api_key = "test-secret"
        with patch.object(self.db, "get_global_config", return_value=config), \
             patch("app.core.ai_bridge.db", self.db), \
             patch.object(workflows, "run_architect", return_value={"reply": "ok"}) as ask:
            self.assertEqual(self.client.get("/api/workflows/assistant-models").json(),
                             {"default": "main", "fast": "quick"})
            data = {"prompt": "test", "model_role": "fast", "allow_mutations": False}
            response = self.client.post("/api/workflows/architect", json=data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(ask.call_args.kwargs["ask_bridge"].model, "quick")
            self.assertFalse(ask.call_args.kwargs["allow_mutations"])
            self.assertEqual(config.ai_model, "main")
            config.ai_fast_model = ""
            self.assertEqual(self.client.post("/api/workflows/architect", json=data).status_code, 422)
            data["model_role"] = "arbitrary"
            self.assertEqual(self.client.post("/api/workflows/architect", json=data).status_code, 422)
            ask.assert_called_once()

    def test_status_only_contains_public_progress_for_the_selected_run(self):
        rid = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, self.wf.variables)
        with patch.object(runs.runner, "run_progress", return_value={
            "current_step_name": "wait", "assistance": self.wf.variables,
        }) as progress:
            status = self.client.get(f"/api/runs/{rid}/status").json()
            progress.assert_called_once_with(rid)
            self.assertEqual(status["current_step_name"], "wait")
            self.assertNotIn("test-secret", str(status))
            self.assertEqual(self.client.get("/api/runs/missing/status").status_code, 404)

    def test_pointer_only_follows_the_selected_running_desktop_owner(self):
        runner = WorkflowRunner()
        rid = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, self.wf.variables)
        handle = ActiveRunHandle(rid, self.wf.id, self.wf.name)
        runner._active_runs[rid] = handle
        self.enterContext(patch.object(runs, "runner", runner))

        def active():
            return self.client.get(f"/api/runs/{rid}/status").json()["desktop_control"]

        runner._desktop_run_id = "another-run"
        self.assertFalse(active())
        runner._desktop_run_id = rid
        self.assertTrue(active())
        handle.pause_event.clear()
        self.assertFalse(active())
        handle.pause_event.set()
        handle.paused_reason = "approval"
        self.assertFalse(active())
        handle.paused_reason = ""
        runner._remote_end = lambda: None
        self.assertFalse(active())
        runner._remote_end = None
        self.assertTrue(active())
        release = runner.claim_recording(rid)
        self.assertFalse(active())
        release()
        self.assertTrue(active())
        self.assertTrue(runner.takeover_record_run(rid))
        self.assertFalse(active())
        handle.stop_event.set()
        self.assertFalse(active())
        with self.assertRaises(StopRequestedError):
            handle.check_stop()
        with self.assertRaises(StopRequestedError):
            runner.claim_recording(rid)
        self.assertFalse(runner.takeover_record_run(rid))

    def test_stop_between_takeover_and_recording_never_installs_hooks(self):
        runner = WorkflowRunner()
        rid = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, self.wf.variables)
        handle = ActiveRunHandle(rid, self.wf.id, self.wf.name)
        runner._active_runs[rid] = handle
        runner._run_lanes[rid] = "parallel_background"
        self.wf.settings.show_hud = False
        for engine in ("InputEngine", "VisionEngine", "UIAEngine", "WebSession", "AIBridge"):
            self.enterContext(patch("app.core.runner." + engine))
        recorder = self.enterContext(patch("app.core.runner.recorder"))
        self.enterContext(patch.object(runner, "_run_steps_list", side_effect=TakeoverRecordError))

        def stop_during_transition(event, _):
            if event == "replay_ready_for_record":
                handle.stop_event.set()

        with patch("app.core.runner.broadcaster.emit", side_effect=stop_during_transition):
            runner._run_worker(handle, self.wf, {}, None, None, None, False, {})
        recorder.start.assert_not_called()
        run = self.db.get_run(rid)
        self.assertEqual(run["status"], "stopped")
        self.assertIn("取消衔接录制", run["error_message"])

    def test_prompt_and_step_failure_have_separate_controls(self):
        rid = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, self.wf.variables)
        status_url = f"/api/runs/{rid}/status"
        data = {"paused_reason": "approval", "paused": False, "last_error": "old error"}
        with patch.object(runs.runner, "run_progress", return_value=data), \
             patch.object(runs.approval_manager, "pending_id", return_value="ticket") as pending:
            response = self.client.get(status_url)
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertTrue(response.json()["paused"])
            self.assertEqual(response.json()["approval_id"], "ticket")
            self.assertNotIn("old error", response.text)
            data.update(paused_reason="error", paused=True, current_step_id="step", last_error="bad input")
            failure = self.client.get(status_url).json()
            self.assertNotIn("approval_id", failure)
            self.assertEqual(failure["current_step_id"], "step")
            self.assertEqual(failure["error_message"], "bad input")
            pending.assert_called_once_with(rid)
