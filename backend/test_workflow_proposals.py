"""End-to-end draft concurrency and proposal validation, with no real model or input devices."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import workflows
from app.core.ai_architect import run_architect
from app.core.ai_bridge import MissingModelConfig
from app.core.code_sync import steps_to_python
from app.database import Database
from app.models import WorkflowCreate, WorkflowStep, WorkflowUpdate


def wait(step_id="delay", **kwargs):
    return WorkflowStep(id=step_id, type="wait", name="settle",
                        params={"ms": 2000, "smart_wait": False, **kwargs}, retry_count=2)


class ProposalTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.database.DB_PATH", root / "test.db"))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        for module in ("app.api.versions", "app.api.workflows", "app.core.ai_optimizer"):
            self.enterContext(patch(module + ".db", self.db))
        bridge = self.enterContext(patch("app.core.workflow_proposals.AIBridge"))
        self.loop = bridge.return_value.run_tool_loop
        self.loop.side_effect = MissingModelConfig("offline")
        app = FastAPI()
        app.include_router(workflows.router)
        self.client = self.enterContext(TestClient(app))

        self.child = self.db.create_workflow(WorkflowCreate(name="child", steps=[wait("child-wait")]))
        self.private = "customer-private-input"
        steps = [
            WorkflowStep(type="if", id="branch", children=[wait()], else_children=[
                WorkflowStep(type="text_input", id="input", params={"text": self.private}, comment="retain")]),
            WorkflowStep(type="call_workflow", id="sub", params={"workflow_id": self.child.id}),
            WorkflowStep(type="python_script", id="custom", params={"code": "x = 'private-python'"}),
        ]
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="private-name", steps=steps, hotkey="Ctrl+F11", variables={"customer": self.private},
            script_code=steps_to_python(steps),
        ))
        self.base = f"/api/workflows/{self.wf.id}"
        self.revision = self.db.list_workflow_versions(self.wf.id)["draft_revision"]

    def review(self, kind="abstract"):
        return self.client.post(self.base + "/proposals", json={"expected_revision": self.revision, "kind": kind})

    def apply(self, token, **extra):
        return self.client.post(self.base + "/proposals/apply", json={
            "expected_revision": self.revision, "token": token, **extra,
        })

    def test_only_minimal_candidate_data_is_sent_apply_preserves_metadata(self):
        def model(messages, tools, execute, **kwargs):
            self.assertEqual([tool["function"]["name"] for tool in tools], ["suggest_edits"])
            payload = json.dumps(messages)
            for value in (self.private, "private-python", self.wf.name, self.wf.webhook_token, self.child.id):
                self.assertNotIn(value, payload)
            self.assertIn("delay", payload)
            self.assertIn("input", payload)
            entry = {"step_id": "delay", "action": "wait_ms", "milliseconds": 750}
            self.assertTrue(execute("suggest_edits", {"edits": [entry]})["ok"])
            self.assertFalse(execute("suggest_edits", {"edits": [entry]})["ok"])
            return {"content": "proposed"}

        self.loop.side_effect = model
        result = self.review("optimize")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("report", result.json())
        proposal = result.json()["proposal"]
        self.assertEqual(self.wf, self.db.get_workflow(self.wf.id))
        self.assertEqual(proposal["diff"]["changes"][0]["step_id"], "delay")
        token = proposal["token"]
        self.assertNotIn(self.private, token)
        saved = self.apply(token)
        self.assertEqual(saved.status_code, 200, saved.text)
        expected = self.wf.model_copy(deep=True)
        expected.steps[0].children[0].params["ms"] = 750
        current = self.db.get_workflow(self.wf.id)
        self.assertEqual(current.steps, expected.steps)
        self.assertEqual(saved.json()["steps"], proposal["steps"])
        self.assertEqual(current.script_code, steps_to_python(expected.steps))
        self.assertEqual((current.hotkey, current.webhook_token), (self.wf.hotkey, self.wf.webhook_token))
        self.assertEqual(self.apply(token).status_code, 409)
        self.assertFalse(self.db.list_workflow_versions(self.wf.id)["versions"])

    def test_offline_preview_uses_existing_unique_defaults_never_replaces_custom_source(self):
        proposal = self.review().json()["proposal"]
        branch = proposal["steps"][0]
        self.assertTrue(branch["children"][0]["params"]["smart_wait"])
        self.assertEqual(branch["else_children"][0]["params"]["text"], "{{customer}}")
        self.assertEqual(self.db.get_workflow(self.wf.id), self.wf)
        self.db.update_workflow(self.wf.id, WorkflowUpdate(variables={"a": self.private, "b": self.private}))
        self.revision = self.db.list_workflow_versions(self.wf.id)["draft_revision"]
        branch = self.review().json()["proposal"]["steps"][0]
        self.assertEqual(branch["else_children"][0]["params"]["text"], self.private)
        custom = "# keep this comment\n" + self.wf.script_code
        self.db.update_workflow(self.wf.id, WorkflowUpdate(script_code=custom))
        self.revision = self.db.list_workflow_versions(self.wf.id)["draft_revision"]
        self.loop.reset_mock()
        self.assertEqual(self.review().status_code, 422)
        self.loop.assert_not_called()
        self.assertEqual(self.db.get_workflow(self.wf.id).script_code, custom)

    def test_tamper_wrong_owner_and_concurrent_child_edit_do_not_overwrite(self):
        token = self.review().json()["proposal"]["token"]
        self.assertEqual(self.apply("broken" + token[6:]).status_code, 409)
        self.assertEqual(self.apply(token, steps=[]).status_code, 422)
        other = self.client.post(f"/api/workflows/{self.child.id}/proposals/apply", json={
            "expected_revision": self.revision, "token": token,
        })
        self.assertEqual(other.status_code, 409)
        self.db.update_workflow(self.child.id, WorkflowUpdate(name="changed"))
        self.assertEqual(self.apply(token).status_code, 409)
        self.assertEqual(self.review().status_code, 409)
        self.assertEqual(self.db.get_workflow(self.wf.id), self.wf)

    def test_change_during_model_roundtrip_invalidates_preview(self):
        def model(messages, tools, execute, **kwargs):
            self.db.update_workflow(self.wf.id, WorkflowUpdate(name="other window"))
            execute("suggest_edits", {"edits": [{"step_id": "delay", "action": "smart_wait"}]})
            return {}

        self.loop.side_effect = model
        self.assertEqual(self.review().status_code, 409)
        self.assertEqual(self.db.get_workflow(self.wf.id).name, "other window")

    def test_invalid_duplicate_and_out_of_scope_edits_are_ignored(self):
        steps = [wait(f"w{i:03}") for i in range(85)]
        self.db.update_workflow(self.wf.id, WorkflowUpdate(steps=steps, script_code=steps_to_python(steps)))
        self.revision = self.db.list_workflow_versions(self.wf.id)["draft_revision"]

        def model(messages, tools, execute, **kwargs):
            self.assertNotIn("w080", messages[-1]["content"])
            item = {"step_id": "w000", "action": "smart_wait"}
            self.assertFalse(execute("run_workflow", {})["ok"])
            for batch in ([item, item], [dict(item, step_id="w080")], [dict(item, action="bind_text")],
                          [dict(item, milliseconds=100)], [dict(item, action="wait_ms", milliseconds="500")],
                          [dict(item, action="wait_ms", milliseconds=2000)], [dict(item, command="anything")],
                          [dict(item, step_id=f"w{i:03}") for i in range(41)]):
                self.assertFalse(execute("suggest_edits", {"edits": batch})["ok"])
            return {"content": "done"}

        self.loop.side_effect = model
        self.assertIsNone(self.review().json()["proposal"])
        self.assertEqual(self.db.get_workflow(self.wf.id).steps, steps)
        self.loop.side_effect = MissingModelConfig("offline")
        limited = self.review().json()["proposal"]
        self.assertEqual(len(limited["diff"]["changes"]), 40)
        self.assertEqual(limited["steps"][40:], [s.model_dump() for s in steps[40:]])

    def test_stale_editor_put_does_not_overwrite_applied_change(self):
        initial = self.client.get(self.base).json()
        self.db.update_workflow_last_run(self.wf.id, "success")
        self.assertEqual(self.client.get(self.base).json()["edit_revision"], initial["edit_revision"])
        with patch("app.storage.workflow_repo.utc_now_iso", return_value=initial["updated_at"]):
            token = self.review().json()["proposal"]["token"]
            applied = self.apply(token).json()
            self.assertEqual(applied["updated_at"], initial["updated_at"])
            self.assertNotEqual(applied["edit_revision"], initial["edit_revision"])
            payload = {"expected_edit_revision": initial["edit_revision"], "name": "stale", "steps": initial["steps"]}
            self.assertEqual(self.client.put(self.base, json=payload).status_code, 409)
            self.assertEqual(self.client.get(self.base).json(), applied)
            result = self.client.put(self.base, json={"expected_edit_revision": applied["edit_revision"], "name": "fresh"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["steps"], applied["steps"])
            self.assertEqual(self.client.put(self.base, json={"description": "legacy"}).status_code, 200)

    def test_remote_without_pin_cannot_access_versions_or_proposals(self):
        import main

        with patch.object(main, "db") as db:
            db.get_global_config.return_value.mobile_pin = ""
            remote = TestClient(main.app, client=("192.168.0.3", 10000))
            self.addCleanup(remote.close)
            for path in ("/versions", "/mobile-steps?version_id=v1", "/versions/v1/diff"):
                self.assertEqual(remote.get(self.base + path).status_code, 403)
            for path in ("/proposals", "/proposals/apply", "/versions/v1/run"):
                self.assertEqual(remote.post(self.base + path, json={}).status_code, 403)
            db.get_global_config.return_value.mobile_pin = "1234"
            self.assertEqual(remote.get(self.base + "/versions").status_code, 401)
            allowed = remote.get(self.base + "/versions", headers={"X-AutoForge-Pin": "1234"})
            self.assertEqual(allowed.status_code, 200)
            self.assertIn("no-store", allowed.headers["cache-control"])

    def test_architect_cannot_replace_with_truncated_context(self):
        def model(messages, tools, execute, **kwargs):
            for mode in ("auto", "replace_current", "unsupported", "append_current"):
                response = execute("compile_workflow_script", {"apply_mode": mode, "python_code": "ctx.sleep(1)"})
                if mode != "append_current":
                    self.assertFalse(response["ok"])
                    self.assertIn("append_current", response["error"])
                else:
                    self.assertTrue(response["ok"], response)
            return {}

        result = run_architect("improve", existing_workflow_id=self.wf.id,
                               existing_script_code="a" * 6001, tool_loop_fn=model)
        self.assertEqual(result["workflow"]["apply_mode"], "append_current")

    def test_optimizer_does_not_mix_same_step_from_different_versions_or_drafts(self):
        def record(version, duration):
            rid = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, {},
                                     version_id=version.get("id", ""), version_number=version.get("version_number"))
            self.db.record_step_metric(run_id=rid, workflow_id=self.wf.id, step_id="delay", step_name="delay",
                                       step_type="wait", status="completed", duration_ms=duration)
            self.db.update_run(rid, status="completed", duration_ms=duration)

        first = self.db.publish_workflow(self.wf.id, self.revision)
        record(first, 2000)
        self.db.update_workflow(self.child.id, WorkflowUpdate(name="changed"))
        self.revision = self.db.list_workflow_versions(self.wf.id)["draft_revision"]
        record({}, 5500)
        report = self.review("optimize").json()["report"]
        self.assertEqual(report["metrics"]["p95_step_ms"], 5500)
        self.assertIn("草稿", report["summary"])
        second = self.db.publish_workflow(self.wf.id, self.revision)
        self.assertEqual(self.review("optimize").json()["report"]["metrics"]["sample_count"], 0)
        record(second, 1200)
        record(first, 9000)
        running = self.db.create_run(self.wf.id, self.wf.name, "manual", 1, {},
                                     version_id=second["id"], version_number=2)
        self.db.record_step_metric(run_id=running, workflow_id=self.wf.id, step_id="delay", step_name="delay",
                                   step_type="wait", status="completed", duration_ms=15000)
        report = self.review("optimize").json()["report"]
        self.assertEqual(report["metrics"]["sample_count"], 1)
        self.assertEqual(report["metrics"]["p95_step_ms"], 1200)
        self.assertIn("发布版本", report["summary"])
        self.assertEqual(self.db.get_workflow_metrics_summary(self.wf.id)["sample_count"], 5)
