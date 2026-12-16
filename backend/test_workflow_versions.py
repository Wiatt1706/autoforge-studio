"""Published workflows in isolated SQLite. The runner admits jobs but never starts a worker."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import runs, workflows
from app.core.runner import WorkflowRunner
from app.database import Database
from app.models import ScheduleCreate, WorkflowCreate, WorkflowStep, WorkflowUpdate


def call(workflow_id):
    return WorkflowStep(type="call_workflow", params={"workflow_id": workflow_id})


class WorkflowVersionTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.database.DB_PATH", root / "test.db"))
        self.enterContext(patch("app.database.SECRET_KEY_PATH", root / "key"))
        self.db = Database()
        self.addCleanup(self.db.close_pooled_connections)
        for module in ("app.api.versions", "app.api.workflows", "app.api.runs", "app.core.runner"):
            self.enterContext(patch(module + ".db", self.db))
        self.runner = WorkflowRunner()
        for module in ("app.api.versions", "app.api.runs", "app.api.workflows"):
            self.enterContext(patch(module + ".runner", self.runner))
        self.enterContext(patch("app.core.runner.broadcaster"))
        runtime = self.enterContext(patch("app.core.runner.threading", wraps=threading))
        runtime.Thread = self.worker = Mock()
        app = FastAPI()
        app.include_router(workflows.router)
        app.include_router(runs.router)
        self.client = self.enterContext(TestClient(app))
        self.child = self.db.create_workflow(WorkflowCreate(
            name="child", steps=[WorkflowStep(type="log_message", params={"message": "private-child"})]))
        self.wf = self.db.create_workflow(WorkflowCreate(
            name="root", hotkey="ctrl+1", variables={"source": "private-variable", "region": "default"},
            script_code="print('private-code')",
            steps=[WorkflowStep(type="if", id="branch", children=[
                WorkflowStep(type="log_message", id="keep", params={"message": "private-message"}),
                WorkflowStep(type="log_message", id="drop"),
            ], else_children=[call(self.child.id)])]))
        self.url = f"/api/workflows/{self.wf.id}/versions"

    def listing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        return response.json()

    def publish(self, note=""):
        data = self.listing()
        self.assertEqual(data["publish_error"], "")
        response = self.client.post(self.url, json={"expected_revision": data["draft_revision"], "note": note})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def diff(self, version):
        response = self.client.get(f"{self.url}/{version['id']}/diff")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        return response.json()

    def test_legacy_steps_get_stable_ids_without_rewriting_rows(self):
        legacy = json.dumps([{"type": "if", "children": [{"type": "log_message"}],
                              "else_children": [{"type": "log_message"}, {"type": "log_message", "id": "old"}]}])
        with self.db._tx() as conn:
            conn.execute("UPDATE workflows SET steps_json = ? WHERE id = ?", (legacy, self.wf.id))
        first = self.db.get_workflow(self.wf.id).steps
        branch, = first
        self.assertEqual(branch.else_children[1].id, "old")
        self.assertEqual(len({s.id for s in (branch, *branch.children, *branch.else_children)}), 4)
        version = self.publish()
        self.assertEqual(self.db.get_workflow(self.wf.id).steps, first)
        self.assertEqual(self.db.get_workflow_bundle(self.wf.id, version["id"])[self.wf.id].steps, first)
        self.assertEqual(self.diff(version)["total_changes"], 0)
        with self.db._tx() as conn:
            row = conn.execute("SELECT steps_json FROM workflows WHERE id = ?", (self.wf.id,)).fetchone()
        self.assertEqual(row["steps_json"], legacy)

    def test_nested_update_persists_generated_ids_even_when_omitted_from_input(self):
        edit = WorkflowUpdate(steps=[WorkflowStep(type="if", children=[WorkflowStep(type="log_message")],
                                                 else_children=[call(self.child.id)])])
        updated = self.db.update_workflow(self.wf.id, edit)
        self.assertEqual(updated.steps, edit.steps)
        self.assertEqual(self.db.get_workflow(self.wf.id).steps, edit.steps)
        version = self.publish()
        self.db.update_workflow(self.wf.id, WorkflowUpdate(steps=updated.steps))
        self.assertEqual(self.publish(), version)

    def test_encrypted_snapshot_excludes_installation_bindings_and_activity(self):
        version = self.publish("   first release  ")
        self.assertEqual((version["step_count"], version["dependency_count"], version["note"]), (4, 1, "first release"))
        with self.db._tx() as conn:
            row = conn.execute("SELECT * FROM workflow_versions WHERE id = ?", (version["id"],)).fetchone()
        self.assertNotIn("private-", str(dict(row)))
        payload = json.loads(self.db._cipher.decrypt(row["snapshot_enc"]))
        self.assertEqual(set(payload["definitions"]), {self.wf.id, self.child.id})
        for definition in payload["definitions"].values():
            self.assertTrue({"hotkey", "webhook_token", "last_run_at", "last_run_status"}.isdisjoint(definition))
        self.assertEqual(payload["definitions"][self.wf.id]["variables"], self.wf.variables)
        self.db.update_workflow_last_run(self.wf.id, "completed")
        self.db.update_workflow(self.wf.id, WorkflowUpdate(hotkey="ctrl+2"))
        self.assertEqual(self.publish("ignored duplicate"), version)
        self.assertEqual(self.listing()["versions"], [version])
        self.assertNotIn("private-", str(self.listing()))

    def test_concurrent_publish_across_independent_connections_reuses_one_release(self):
        other = Database()
        self.addCleanup(other.close_pooled_connections)
        revision = self.listing()["draft_revision"]
        barrier = threading.Barrier(2, timeout=10)

        def publish(database):
            barrier.wait()
            return database.publish_workflow(self.wf.id, revision)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(publish, [self.db, other])
        self.assertEqual(first, second)
        self.assertEqual(first["version_number"], 1)
        self.assertEqual(self.listing()["versions"], [first])

    def test_root_and_child_edits_in_the_same_second_invalidate_publish_and_restore(self):
        first = self.publish()
        for workflow in (self.child, self.wf):
            with self.subTest(workflow=workflow.name):
                body = {"expected_revision": self.diff(first)["draft_revision"]}
                with patch("app.storage.workflow_repo.utc_now_iso", return_value=workflow.updated_at):
                    changed = self.db.update_workflow(workflow.id, WorkflowUpdate(name=workflow.name + "-edited"))
                self.assertEqual(changed.updated_at, workflow.updated_at)
                self.assertEqual(self.client.post(self.url, json=body).status_code, 409)
                restore = self.client.post(f"{self.url}/{first['id']}/restore", json=body)
                self.assertEqual(restore.status_code, 409)
                self.assertEqual(self.db.get_workflow(workflow.id), changed)
                self.assertFalse(self.listing()["versions"][0]["matches_draft"])
                self.assertEqual(self.diff(first)["dependencies"]["changed"], 1)
        second = self.publish()
        self.assertEqual([v["version_number"] for v in self.listing()["versions"]], [2, 1])
        self.assertNotEqual(first["id"], second["id"])

    def test_compare_reports_structure_script_and_variables_without_their_values(self):
        first = self.publish()
        branch = self.wf.steps[0].model_copy(deep=True)
        moved, _ = branch.children
        moved.params["message"] = "private-modified"
        branch.children = [WorkflowStep(type="log_message", id="new")]
        branch.else_children.append(moved)
        branch.comment = "private-comment"
        self.db.update_workflow(self.wf.id, WorkflowUpdate(
            steps=[branch], script_code="print('private-new')", variables={"key": "private-secret"}))
        diff = self.diff(first)
        self.assertEqual(diff["draft_revision"], self.listing()["draft_revision"])
        self.assertEqual(set(diff["changed_fields"]), {"script_code", "variables"})
        self.assertEqual(diff["total_changes"], 6)
        self.assertEqual({s["step_id"]: (s["kind"], s["fields"]) for s in diff["changes"]}, {
            "branch": ("changed", ["comment"]), "keep": ("moved", ["params"]),
            "new": ("added", []), "drop": ("removed", []),
        })
        self.assertNotIn("private-", str(diff))
        self.assertNotIn(self.wf.webhook_token, str(diff))

    def test_restore_only_root_preserves_live_bindings_child_and_schedule_versions(self):
        first = self.publish()
        self.db.update_workflow(self.wf.id, WorkflowUpdate(
            name="new root", hotkey="ctrl+2", steps=[call(self.child.id)], variables={}, script_code=""))
        changed = self.db.update_workflow(self.child.id, WorkflowUpdate(name="new child"))
        second = self.publish()
        schedules = [self.db.create_schedule(ScheduleCreate(
            name=name, workflow_id=self.wf.id, version_id=version_id))
            for name, version_id in (("pinned", second["id"]), ("following", ""))]
        self.db.update_workflow_last_run(self.wf.id, "completed")
        response = self.client.post(f"{self.url}/{first['id']}/restore",
                                    json={"expected_revision": self.diff(first)["draft_revision"]})
        self.assertEqual(response.status_code, 200, response.text)
        restored = self.db.get_workflow(self.wf.id)
        self.assertEqual(response.json(), restored.model_dump(mode="json"))
        self.assertEqual(restored.model_dump(include={"name", "steps", "script_code", "variables"}),
                         self.wf.model_dump(include={"name", "steps", "script_code", "variables"}))
        self.assertEqual((restored.hotkey, restored.webhook_token, restored.last_run_status),
                         ("ctrl+2", self.wf.webhook_token, "completed"))
        self.assertEqual(self.db.get_workflow(self.child.id), changed)
        self.assertEqual(self.diff(first)["dependencies"]["changed"], 1)
        self.assertEqual([v["id"] for v in self.listing()["versions"]], [second["id"], first["id"]])
        for schedule in schedules:
            self.assertEqual(self.db.get_schedule(schedule.id).version_id, schedule.version_id)

    def test_reject_invalid_drafts_without_creating_snapshots_or_executing_python(self):
        cases = {
            "empty": {},
            "disabled": {"steps": [WorkflowStep(type="log_message", enabled=False)]},
            "missing": {"steps": [call("missing")]},
            "dynamic": {"steps": [call("{{child_id}}")]},
            "cycle": {"steps": [call(self.wf.id)]},
            "duplicate": {"steps": [WorkflowStep(type="if", id="a", children=[
                WorkflowStep(type="log_message", id="a")])]},
            "syntax": {"script_code": "if broken"},
            "dynamic python": {"script_code": "ctx.call_workflow(child_id)"},
            "dynamic python step": {"steps": [WorkflowStep(
                type="python_script", params={"code": "ctx.call_workflow(workflow_id=get_id())"})]},
        }
        for case, fields in cases.items():
            with self.subTest(case=case):
                self.db.update_workflow(self.wf.id, WorkflowUpdate(**{"steps": [], "script_code": "", **fields}))
                data = self.listing()
                self.assertTrue(data["publish_error"])
                response = self.client.post(self.url, json={"expected_revision": data["draft_revision"]})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(self.listing()["versions"], [])
        self.worker.assert_not_called()

    def test_static_python_calls_capture_reachable_workflows_once_without_running_code(self):
        middle = self.db.create_workflow(WorkflowCreate(
            name="middle", mode="script",
            script_code=f"ctx.call_workflow(workflow_id='{self.child.id}')\n" * 2))
        self.db.update_workflow(self.wf.id, WorkflowUpdate(steps=[
            WorkflowStep(type="python_script", params={
                "code": f"raise AssertionError('do not execute')\nctx.call_workflow('{middle.id}')"}),
            WorkflowStep(type="if", enabled=False, children=[call("missing")]),
        ]))
        version = self.publish()
        self.assertEqual(version["dependency_count"], 2)
        self.db.delete_workflow(self.child.id)
        bundle = self.db.get_workflow_bundle(self.wf.id, version["id"])
        self.assertEqual(set(bundle), {self.wf.id, self.child.id, middle.id})
        self.assertEqual(bundle[middle.id].script_code, middle.script_code)
        self.assertEqual(bundle[self.child.id].steps, self.child.steps)
        self.worker.assert_not_called()

    def test_wrong_owner_and_corrupt_snapshots_cannot_run_compare_or_restore(self):
        first = self.publish()
        initial = self.listing()["draft_revision"]
        child_revision = self.db.list_workflow_versions(self.child.id)["draft_revision"]
        foreign = self.db.publish_workflow(self.child.id, child_revision)
        with self.db._tx() as conn:
            encrypted = conn.execute("SELECT snapshot_enc FROM workflow_versions WHERE id = ?",
                                     (first["id"],)).fetchone()[0]
        payload = json.loads(self.db._cipher.decrypt(encrypted))
        changed = deepcopy(payload)
        changed["definitions"][self.wf.id]["name"] = "modified"
        for case, vid, ciphertext, status in (
            ("foreign", foreign["id"], encrypted, 422),
            ("unreadable", first["id"], "broken", 409),
            ("wrong id", first["id"], self.db._cipher.encrypt(json.dumps({**payload, "id": foreign["id"]})), 409),
            ("altered content", first["id"], self.db._cipher.encrypt(json.dumps(changed)), 409),
        ):
            with self.subTest(case=case):
                with self.db._tx() as conn:
                    conn.execute("UPDATE workflow_versions SET snapshot_enc = ? WHERE id = ?",
                                 (ciphertext, first["id"]))
                url = f"{self.url}/{vid}"
                self.assertEqual(self.client.get(url + "/diff").status_code, status)
                self.assertEqual(self.client.post(url + "/run", json={}).status_code, status)
                response = self.client.post(url + "/restore", json={"expected_revision": initial})
                self.assertEqual(response.status_code, status)
                self.assertEqual(self.db.get_workflow(self.wf.id), self.wf)
                if status == 409:
                    # Publishing the same digest cannot silently re-use a broken release.
                    duplicate = self.client.post(self.url, json={"expected_revision": initial})
                    self.assertEqual(duplicate.status_code, 409)
        self.worker.assert_not_called()
        self.assertEqual(self.db.list_runs(), [])

    def test_manual_version_run_uses_frozen_bundle_and_redacted_mobile_monitor(self):
        version = self.publish()
        self.db.update_workflow(self.wf.id, WorkflowUpdate(
            name="renamed", steps=[], variables={"today": "live-draft"}))
        self.db.delete_workflow(self.child.id)
        url = f"{self.url}/{version['id']}/run"
        self.assertEqual(self.client.post(url, json={"then_record": True}).status_code, 422)
        with patch.object(self.db, "get_workflow", side_effect=AssertionError("read live draft")):
            response = self.client.post(url, json={"variables": {"region": "private-override"}})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertFalse(data["queued"])
        self.assertEqual(data["status"], "running")
        self.worker.return_value.start.assert_called_once()
        handle, job = self.worker.call_args.kwargs["args"]
        self.assertEqual(job.workflow.name, self.wf.name)
        self.assertEqual(job.frozen_workflows[self.child.id].steps, self.child.steps)
        self.assertEqual(handle.version_id, version["id"])
        run = self.db.get_run(data["run_id"])
        self.assertEqual(run["trigger_type"], "manual")
        self.assertEqual(run["variables"], {"source": "private-variable", "region": "private-override"})
        monitor = "/api/runs/mobile?view=monitor"
        live = self.client.get(monitor).json()
        active, = live["stats"]["active_runs"]
        self.db.update_run(data["run_id"], status="completed", result={"value": "private-result"})
        with patch.object(self.runner, "active_runs_info", return_value=[]):
            history = self.client.get(monitor).json()
        recent, = history["recent_runs"]
        for row in (data, run, active, recent):
            self.assertEqual((row["version_id"], row["version_number"]), (version["id"], 1))
        for public in (data, live, history):
            self.assertNotIn("private-", str(public))
            self.assertNotIn("variables", str(public))
            self.assertNotIn(self.wf.webhook_token, str(public))

    def sample(self, version, status, duration=0, **fields):
        rid = self.db.create_run(self.wf.id, "private-name", "schedule:test", 1, {"text": "private-variable"},
                                 version_id=version["id"], version_number=version["version_number"])
        self.db.update_run(rid, status=status, duration_ms=duration, started_at="2026-01-01 08:00:00",
                           error_message="private-error", **fields)
        return rid

    def test_comparison_is_per_release_includes_failures_and_excludes_queue_cancellations(self):
        first = self.publish()
        self.db.update_workflow(self.wf.id, WorkflowUpdate(name="second"))
        second = self.publish()
        self.sample(first, "completed", 100, run_ai_tokens=9)
        self.sample(first, "completed", 300, run_ai_tokens=0)
        self.sample(second, "completed", 400, run_ai_tokens=60, takeover_count=2)
        rid = self.sample(second, "failed", 600, run_ai_tokens=40)
        self.sample(second, "stopped", 200)
        self.sample(second, "stopped", dispatched=0, takeover_count=None)
        self.sample(second, "running")
        self.sample(second, "queued", dispatched=0)
        with self.db._tx() as conn:
            conn.execute("INSERT INTO run_row_outcomes VALUES (?, 3, 2, 1, 4)", (rid,))
        # Multiple step records must not multiply run outcomes, time or token counts.
        for wid in (self.wf.id, self.child.id):
            self.db.record_step_metric(run_id=rid, workflow_id=wid, step_id="keep", step_name="private-step",
                                       step_type="ai_agent", status="completed", duration_ms=123, ai_tokens=10000)

        url = f"{self.url}/{second['id']}/performance"
        with patch.object(self.db._cipher, "decrypt", side_effect=AssertionError("unnecessary snapshot read")):
            response = self.client.get(url, params={"baseline_id": first["id"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertNotIn("private-", response.text)
        data = response.json()
        self.assertEqual(data["limit"], 50)
        self.assertEqual(data["selected"], {
            "version_id": second["id"], "version_number": 2,
            "sampled": 4, "executed": 3, "not_dispatched": 1, "unknown": 0,
            "completed": 1, "failed": 1, "stopped": 1, "completion_rate": 33.3,
            "p50_ms": 400, "p95_ms": 600, "timed_runs": 3,
            "ai_tokens": 100, "token_runs": 2, "takeover_count": 2, "takeover_runs": 3,
            "rows": {"auto_confirmed": 3, "pending": 2, "manual_confirmed": 1, "reopened": 4},
        })
        self.assertEqual(data["baseline"]["completion_rate"], 100)
        self.assertEqual(data["baseline"]["token_runs"], 2)
        self.assertEqual(data["baseline"]["ai_tokens"], 9)
        self.assertEqual(data["baseline"]["p50_ms"], 100)
        self.db.prune_old_metrics(max_rows=100)
        self.db.delete_run(rid)
        remaining = self.client.get(url).json()["selected"]
        self.assertEqual(remaining["executed"], 2)
        self.assertEqual(sum(remaining["rows"].values()), 0)

    def test_empty_and_legacy_samples_preserve_unknown_and_use_stable_tie_order(self):
        version = self.publish()
        url = f"{self.url}/{version['id']}/performance"
        empty = self.client.get(url).json()
        self.assertIsNone(empty["baseline"])
        for key in ("p50_ms", "p95_ms", "completion_rate"):
            self.assertIsNone(empty["selected"][key])
        legacy = dict(dispatched=None, takeover_count=None)
        self.sample(version, "completed", 100, **legacy)
        self.sample(version, "stopped", **legacy)
        self.sample(version, "failed", 750, **legacy)
        self.sample(version, "failed", dispatched=1)  # an interrupted worker, no final time
        limited = self.client.get(url, params={"limit": 3}).json()["selected"]
        self.assertEqual((limited["executed"], limited["failed"], limited["unknown"]), (2, 2, 1))
        self.assertEqual(limited["timed_runs"], 1)
        self.assertEqual(limited["p50_ms"], 750)
        self.assertEqual(limited["token_runs"], 0)
        self.assertEqual(limited["takeover_runs"], 1)
        self.assertEqual(limited["completion_rate"], 0)

    def test_performance_bounds_ownership_and_release_list_revision(self):
        version = self.publish()
        self.assertEqual(self.listing()["edit_revision"], self.wf.edit_revision)
        other = self.db.publish_workflow(self.child.id, self.db.list_workflow_versions(self.child.id)["draft_revision"])
        url = f"{self.url}/{version['id']}/performance"
        for params in ({"limit": 0}, {"limit": 201}, {"baseline_id": other["id"]}, {"baseline_id": version["id"]}):
            self.assertEqual(self.client.get(url, params=params).status_code, 422)
        self.assertEqual(self.client.get(f"{self.url}/{other['id']}/performance").status_code, 422)

    def test_recent_samples_use_ordered_indexes_after_reopening_old_db(self):
        from app.storage.metrics_repo import _FINISHED_VERSION, _VERSION_SAMPLE

        with self.db._tx() as conn:
            conn.execute("DROP INDEX idx_step_metrics_recent")
            conn.execute("CREATE INDEX idx_step_metrics_wf ON step_metrics(workflow_id, created_at)")
        self.db._init_db()
        with self.db._tx() as conn:
            for sql, args, index in (
                (_VERSION_SAMPLE, ("w", "v", 50), "idx_runs_version_finished"),
                (f"SELECT r.id FROM runs r WHERE {_FINISHED_VERSION}", ("w", "v"), "idx_runs_version_finished"),
                ("SELECT step_id FROM step_metrics WHERE workflow_id = ? ORDER BY id DESC LIMIT ?", ("w", 500),
                 "idx_step_metrics_recent"),
            ):
                details = " ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))
                self.assertIn(index, details)
                self.assertNotIn("TEMP B-TREE", details)

    def test_step_metric_refresh_checks_ownership_without_parsing_workflow(self):
        with patch.object(self.db, "_row_to_workflow", side_effect=AssertionError("unnecessary draft read")):
            response = self.client.get(f"/api/workflows/{self.wf.id}/metrics")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["sample_count"], 0)
            self.assertEqual(self.client.get("/api/workflows/absent/metrics").status_code, 404)
