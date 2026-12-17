"""Exercise the actual tools router with isolated storage and no desktop hooks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, PropertyMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import recorder as recording
from app.api import tools
from app.core.overlays.recorder import LocalHttp
from app.core.recorder import ActionRecorder
from app.database import Database
from app.models import DataPoolCreate, WorkflowCreate, WorkflowStep


class RecorderApiTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.database.DB_PATH", root / "isolated.db"))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        self.enterContext(patch.object(recording, "db", self.db))
        self.windows = self.enterContext(patch.object(recording, "list_windows", return_value=[{"title": "test"}]))
        self.toolbox = self.enterContext(patch.object(recording, "toolbox_manager"))
        self.enterContext(patch("app.core.hotkey_manager.hotkey_manager"))
        self.busy = self.enterContext(patch("app.core.remote.DesktopAccess.busy", new_callable=PropertyMock,
                                            return_value=False))
        self.mouse = self.enterContext(patch("app.core.recorder.mouse.Listener"))
        self.keyboard = self.enterContext(patch("app.core.recorder.keyboard.Listener"))
        self.input = self.enterContext(patch("app.core.input_engine.InputEngine"))
        self.recorder = ActionRecorder()
        self.release = Mock()
        self.recorder.claim_desktop = Mock(return_value=self.release)
        self.enterContext(patch.object(recording, "recorder", self.recorder))
        self.addCleanup(self.recorder.stop, discard=True)
        app = FastAPI()
        app.include_router(tools.router)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 8000)))

    def post(self, endpoint, **body):
        return self.client.post("/api/tools/recorder/" + endpoint, json=body)

    def test_quick_start_and_editor_options_reach_recorder(self):
        response = self.post("start", target_workflow_id="wf", delay_mode="inline", show_pill=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["recording"])
        self.assertEqual(response.json()["target_workflow_id"], "wf")
        self.assertEqual(response.json()["options"]["delay_mode"], "inline")
        self.toolbox.open_recorder_pill.assert_called_once()
        self.mouse.return_value.start.assert_called_once()
        self.keyboard.return_value.start.assert_called_once()
        self.assertTrue(self.post("pause").json()["paused"])
        self.assertFalse(self.post("resume").json()["paused"])
        self.assertFalse(self.post("stop?discard=true").json()["recording"])
        self.release.assert_called_once()
        status = self.post("start", target_workflow_id="wf", insert_after_step_id="s",
                           min_delay_ms=600, use_relative_coords=True, show_pill=False).json()
        self.assertEqual(status["insert_after_step_id"], "s")
        self.assertTrue(status["options"]["use_relative_coords"])
        self.assertEqual(status["options"]["min_delay_ms"], 600)
        self.toolbox.open_recorder_pill.assert_called_once()

    def test_busy_or_noninteractive_desktop_is_actionable_and_does_not_start_hooks(self):
        self.windows.return_value = []
        response = self.post("start")
        self.assertEqual(response.status_code, 409)
        self.assertIn("桌面", response.json()["detail"])
        self.windows.return_value = [{}]
        self.busy.return_value = True
        response = self.post("start")
        self.assertEqual(response.status_code, 409)
        self.assertIn("手机", response.json()["detail"])
        self.mouse.assert_not_called()
        self.toolbox.open_recorder_pill.assert_not_called()

    def test_hook_failure_releases_desktop_and_can_retry(self):
        self.keyboard.return_value.start.side_effect = PermissionError("private details")
        response = self.post("start")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private details", response.text)
        self.assertIn("监听", response.json()["detail"])
        self.toolbox.open_recorder_pill.assert_not_called()
        self.assertFalse(self.recorder.is_recording)
        self.release.assert_called_once()
        self.keyboard.return_value.start.side_effect = None
        self.assertTrue(self.post("start").json()["recording"])

    def test_live_web_pick_and_desktop_fallback_use_their_real_dispatch_paths(self):
        with patch.object(recording, "check_cdp_status") as cdp, \
                patch.object(recording, "pick_web_element_over_cdp") as web, \
                patch.object(recording, "run_pick_point_subprocess") as point:
            cdp.return_value = {"connected": True}
            web.return_value = {"tag": "INPUT", "value": "  data  ", "selector": "#sku"}
            data = self.post("live-extract", mode="web_element").json()
            self.assertEqual((data["via"], data["text"], data["selector"]), ("cdp", "data", "#sku"))
            point.assert_not_called()
            cdp.return_value = {"connected": False}
            point.return_value = {"window": {"title": "test"}, "uia": {"value": "desk", "automation_id": "sku"}}
            data = self.post("live-extract", mode="web_element").json()
            self.assertEqual((data["via"], data["text"]), ("uia", "desk"))
            point.return_value = {"cancelled": True}
            self.assertTrue(self.post("live-extract", mode="uia_element").json()["cancelled"])
            web.assert_called_once()

    def test_context_reads_only_one_indexed_example_per_pool(self):
        pool = self.db.create_pool(DataPoolCreate(name="example"))
        self.db.push_pool_items(pool["id"], [{"sku": f"item {n}"} for n in range(100)], summary=True)
        self.db.pop_pool_item(pool["id"], "first")
        self.assertNotIn("sample_value", self.db.list_pools()[0])
        self.db.upsert_variable("plain", "public")
        self.db.upsert_variable("password", "private", is_secret=True)
        with patch.object(self.db, "get_pool", side_effect=AssertionError("full table read")), \
                patch.object(self.db._cipher, "decrypt", side_effect=AssertionError("secret preview")):
            response = self.client.get("/api/tools/recorder/context-data")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertNotIn("private", response.text)
        self.assertNotIn("secret.password", response.json()["preview_values"])
        self.assertEqual(response.json()["preview_values"]["plain"], "public")
        example = next(p for p in response.json()["pools"] if p["id"] == pool["id"])
        self.assertEqual(example["sample_value"], {"sku": "item 1"})
        self.assertEqual(example["available_count"], 99)

    def test_local_picker_resolves_one_reference_only_during_preview(self):
        self.db.upsert_variable("example", "synthetic", is_secret=True)
        self.db.upsert_variable("other", "unused", is_secret=True)
        self.assertTrue(self.post("start").json()["recording"])
        body = {"steps": [{"type": "text_input", "params": {"text": "{{secret.example}}"}}],
                "live_secret_key": "example"}
        path = "/api/tools/recorder/insert-step"
        self.assertEqual(self.post("insert-step", **body).status_code, 403)
        headers = {"X-Runfold-Local": "studio", "X-Runfold-Relayed": "true"}
        self.assertEqual(self.client.post(path, json=body, headers=headers).status_code, 403)
        transport = Mock()
        transport.post.side_effect = lambda path, timeout, **kwargs: self.client.post(path, **kwargs)
        with patch.object(LocalHttp, "_get_client", return_value=transport), \
                patch.object(self.db._cipher, "decrypt", wraps=self.db._cipher.decrypt) as decrypt:
            result = LocalHttp("http://127.0.0.1").post_json(path, body)
            decrypt.assert_called_once()
        self.input.return_value.smart_input.assert_called_once()
        self.assertEqual(self.input.return_value.smart_input.call_args.args[0], "synthetic")
        self.assertNotIn("synthetic", str(result))
        self.assertEqual(result["steps"][0]["params"]["text"], "{{secret.example}}")

    def test_widget_poll_does_not_read_full_workflows_or_run_variables(self):
        wf = self.db.create_workflow(WorkflowCreate(name="rec", variables={"private": 1},
                                                    steps=[WorkflowStep(type="wait")]))
        runs = [{"run_id": "r", "current_step_name": "wait", "variables": {"private": 2}}]
        with patch.object(self.db, "_row_to_workflow", side_effect=AssertionError("unnecessary workflow read")), \
                patch.object(recording.runner, "active_runs_info", return_value=runs):
            response = self.client.get("/api/tools/widget-state")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("private", response.text)
        self.assertNotIn("steps", response.json()["recorder"])
        self.assertIn({"id": wf.id, "name": "rec", "mode": "steps"}, response.json()["workflows"])
        self.assertEqual(response.json()["active_runs"], [{"run_id": "r", "current_step_name": "wait"}])
