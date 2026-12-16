"""Static rehearsal and AI tool scope regressions."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.ai_abstractor import abstract_workflow_with_ai
from app.core.ai_architect import generate_tables_with_ai, run_architect
from app.core.ai_bridge import AIBridge
from app.core.ai_tools import ArchitectToolkit
from app.core.rehearsal import preview_workflow
from app.database import db
from app.models import WorkflowCreate, WorkflowStep


class StaticRehearsalTests(unittest.TestCase):
    def test_explicit_editor_preview_is_local_and_reports_the_saved_version(self):
        from main import app

        client = TestClient(app)
        saved = db.create_workflow(WorkflowCreate(name="local", steps=[WorkflowStep(type="pool_push")]))
        with (
            patch("app.api.workflows.run_architect") as model,
            patch("app.api.workflows.runner.start_workflow_async") as start,
            patch.object(db, "push_pool_items") as write,
        ):
            for prompt in ("预演当前流程", "试跑当前流程", "请帮我静态预演一下 当前工作流。"):
                response = client.post("/api/workflows/architect", json={
                    "prompt": prompt,
                    "existing_workflow_id": saved.id,
                    "existing_script_code": "ctx.log('unsaved')\n" * 1200,
                    "editor": {"types": ["log_message"]},
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result["source"], "local")
                self.assertIn("已保存版本", result["reply"])
                self.assertIn("未运行", result["reply"])
                self.assertEqual(result["preview"]["workflow_id"], saved.id)
                self.assertEqual(result["preview"]["effects"], {"table_write": 1})
                self.assertIsNone(result["workflow"])
                self.assertEqual(result["tool_trace"], [])
            model.assert_not_called()
            start.assert_not_called()
            write.assert_not_called()

    def test_unbound_preview_gives_local_instructions_and_mixed_prompts_stay_distinct(self):
        from main import app

        client = TestClient(app)
        with patch("app.api.workflows.run_architect", return_value={"reply": "mixed"}) as model:
            for workflow_id in ("", "missing"):
                response = client.post("/api/workflows/architect", json={
                    "prompt": "预演当前流程", "home": True, "existing_workflow_id": workflow_id,
                })
                result = response.json()
                self.assertEqual(result["source"], "local")
                self.assertIsNone(result["preview"])
                self.assertIn("流程编辑器", result["reply"])
            model.assert_not_called()
            response = client.post("/api/workflows/architect", json={"prompt": "预演当前流程并给出优化建议"})
            self.assertEqual(response.json()["reply"], "mixed")
            model.assert_called_once()
            response = client.post("/api/workflows/architect", json={
                "prompt": "完善流程", "existing_script_code": "x" * 12001,
            })
            self.assertEqual(response.status_code, 422)

    def test_branches_table_consumption_and_disabled_subtrees(self):
        workflow = WorkflowCreate(name="preview", steps=[
            WorkflowStep(type="loop", params={"loop_mode": "data_pool", "pool_name": "private"}, children=[
                WorkflowStep(type="condition_if", children=[
                    WorkflowStep(type="pool_find"),
                    WorkflowStep(type="pool_update"),
                    WorkflowStep(type="human_approval"),
                ], else_children=[
                    WorkflowStep(type="mouse_click"),
                    WorkflowStep(type="http_request", params={"body": "private"}),
                ]),
            ]),
            WorkflowStep(type="step_group", enabled=False, children=[WorkflowStep(type="ai_agent")]),
        ])
        before = workflow.model_dump()
        report = preview_workflow(workflow)
        self.assertEqual(workflow.model_dump(), before)
        self.assertEqual(report["step_count"], 7)
        self.assertEqual(report["skipped_count"], 1)
        self.assertEqual(report["effects"], {
            "table_consume": 1, "table_write": 1, "table_read": 1,
            "human": 1, "desktop": 2, "network": 1,
        })
        self.assertNotIn("private", json.dumps(report))

    def test_limit_defaults_and_dynamic_values_do_not_expand_loops(self):
        workflow = WorkflowCreate(name="preview", steps=[
            WorkflowStep(type="loop", params={"max_items": 400}),
            WorkflowStep(type="loop", params={"times": 0}),
            WorkflowStep(type="loop", params={"loop_mode": "while", "max_iterations": 12}),
            WorkflowStep(type="loop", params={"loop_mode": "for_each", "max_items": 0}),
            WorkflowStep(type="loop", params={"loop_mode": "data_pool", "max_items": "{{limit}}"}),
            WorkflowStep(type="loop_list"),
            WorkflowStep(type="loop_list", params={"max_items": 9999}),
        ])
        report = preview_workflow(workflow, max_items=-10)
        self.assertEqual([item["runtime_limit"] for item in report["loops"]], [3, 0, 12, 500, None, 30, 500])
        self.assertEqual([item["preview_limit"] for item in report["loops"]], [1, 0, 1, 1, None, 1, 1])
        self.assertFalse(report["truncated"])

    def test_report_is_bounded_and_identifies_uninspected_code(self):
        script = WorkflowCreate(name="script", mode="script", script_code="raise RuntimeError('private')")
        report = preview_workflow(script)
        self.assertEqual(report["effects"], {"script": 1})
        self.assertNotIn("private", json.dumps(report))
        workflow = WorkflowCreate(name="large", steps=[
            WorkflowStep(type="call_workflow", params={"workflow_id": "private"}),
            WorkflowStep(type="unknown_plugin"),
            WorkflowStep(type="ai_agent"),
            *[WorkflowStep(type="loop", id="x" * 500) for _ in range(501)],
        ])
        report = preview_workflow(workflow)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["step_count"], 500)
        self.assertEqual(len(report["loops"]), 20)
        self.assertLess(len(json.dumps(report)), 12000)
        for effect in ("ai", "human", "browser", "desktop", "table_write", "unknown", "subworkflow"):
            self.assertIn(effect, report["effects"])

    def test_dry_run_does_not_invoke_other_services_or_trust_model_claims(self):
        bridge = AIBridge()
        workflow = WorkflowCreate(name="demo", steps=[WorkflowStep(type="pool_pop")])
        response = {
            "content": "流程已成功运行",
            "tool_calls": [
                {"id": "1", "name": "run_workflow_dry_run", "raw_arguments": "{}", "arguments": {"workflow_id": "wf"}},
                {"id": "2", "name": "start_recording", "raw_arguments": "{}", "arguments": {}},
                {"id": "3", "name": "add_table_rows", "raw_arguments": "{}", "arguments": {}},
            ],
        }
        with (
            patch.object(bridge, "chat_with_tools", return_value=response) as model,
            patch("app.core.ai_tools.db") as store,
            patch.object(ArchitectToolkit, "_tool_start_recording") as recorder,
            patch.object(ArchitectToolkit, "_tool_add_table_rows") as write,
            patch("app.core.runner.runner.start_workflow_async") as start,
        ):
            store.get_workflow.return_value = workflow
            result = run_architect("预演", ask_bridge=bridge)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(len(store.mock_calls), 1)
            recorder.assert_not_called()
            write.assert_not_called()
            start.assert_not_called()
        self.assertEqual(result["reply"], result["preview"]["summary"])
        self.assertIn("未运行", result["reply"])
        self.assertNotIn("成功运行", result["reply"])
        self.assertEqual([item["ok"] for item in result["tool_trace"]], [True, False, False])

    def test_failed_preview_cannot_be_reported_as_a_run_or_enable_mutation(self):
        def loop(_messages, _tools, execute, **_kwargs):
            self.assertFalse(execute("run_workflow_dry_run", {"max_items": "oops"})["ok"])
            self.assertFalse(execute("run_workflow_dry_run", {"workflow_id": "missing"})["ok"])
            self.assertFalse(execute("start_recording", {})["ok"])
            return {"content": "任务已执行"}

        with patch("app.core.ai_tools.db.get_workflow", return_value=None):
            result = run_architect("预演", tool_loop_fn=loop)
        self.assertIn("未运行", result["reply"])
        self.assertIn("ID", result["reply"])
        self.assertFalse(result["preview"]["ok"])

    def test_capabilities_are_enforced_even_for_undeclared_provider_calls(self):
        def assert_scope(disallowed):
            def loop(_messages, tools, execute, **_kwargs):
                names = {tool["function"]["name"] for tool in tools}
                for name in disallowed:
                    self.assertNotIn(name, names)
                    self.assertFalse(execute(name, {})["ok"])
                return {"content": "ok"}
            return loop

        blocked = {"start_recording", "stop_recording", "plan_schedule"}
        with patch("app.core.ai_tools.db") as store:
            generate_tables_with_ai("表", tool_loop_fn=assert_scope(
                blocked | {"create_subworkflow", "compile_workflow_script", "run_workflow_dry_run"}
            ))
            abstract_workflow_with_ai([WorkflowStep(type="log_message")], tool_loop_fn=assert_scope(
                blocked | {"run_workflow_dry_run"}
            ))
            run_architect("只读", allow_mutations=False, tool_loop_fn=assert_scope(
                blocked | {"create_table", "add_table_rows", "create_subworkflow", "link_tables"}
            ))
            self.assertFalse(store.mock_calls)
