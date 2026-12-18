"""Runo contracts use the normal Studio APIs with a private workflow database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import runs, workflows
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
