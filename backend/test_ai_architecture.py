"""Unit tests for upgraded AIBridge tool calling, AI Architect, AI Tools, and bounded runtime ai_agent."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.ai_agent import run_bounded_agent
from app.core.ai_architect import run_architect
from app.core.ai_bridge import AIBridge
from app.core.ai_tools import ArchitectToolkit
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.step_executor import StepExecutor
from app.models import WorkflowSettings, WorkflowStep


class AIArchitectureTests(unittest.TestCase):
    @patch("app.core.ai_bridge.httpx.Client")
    def test_usage_is_counted_once_across_model_calls_and_missing_usage_is_unknown(self, client):
        response = client.return_value.__enter__.return_value.post.return_value
        response.status_code = 200
        bridge = AIBridge(base_url="http://localhost/v1")
        self.assertEqual(bridge.reported_tokens, 0)
        for usage, total in (({"total_tokens": 42, "prompt_tokens": 20, "completion_tokens": 22}, 42),
                             ({"prompt_tokens": 5, "completion_tokens": 0}, 47),
                             ({}, None), ({"total_tokens": 17}, None)):
            response.json.return_value = {"choices": [{"message": {"content": "ok"}}], "usage": usage}
            self.assertEqual(bridge.ask("test"), "ok")
            self.assertEqual(bridge.reported_tokens, total)
        bridge = AIBridge(base_url="http://localhost/anthropic")
        response.json.return_value = {"content": [{"type": "text", "text": "ok"}],
                                      "usage": {"input_tokens": 3, "output_tokens": 7, "cache_read_input_tokens": 5}}
        self.assertEqual(bridge.ask("test"), "ok")
        self.assertEqual(bridge.reported_tokens, 15)
        response.status_code = 503
        with self.assertRaises(RuntimeError):
            bridge.ask("test")
        self.assertIsNone(bridge.reported_tokens)

    def test_untrusted_result_fields_are_not_agent_telemetry(self):
        from app.engine.telemetry import record_step_telemetry

        with patch("app.engine.telemetry.db") as db:
            record_step_telemetry(SimpleNamespace(run_id="test"), "wf", WorkflowStep(type="http_request"),
                                  status="completed", duration_ms=10,
                                  result={"tokens_used": "xyz", "cache_hit": True, "steps_used": 1000})
            metric = db.record_step_metric.call_args.kwargs
            self.assertEqual((metric["ai_tokens"], metric["cache_hit"], metric["ai_steps"]), (0, False, 0))

    def test_aibridge_run_tool_loop_multi_round_and_limit(self):
        bridge = AIBridge(base_url="http://127.0.0.1:11434/v1", api_key="", model="test-model")
        responses = [
            {
                "choices": [{
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "",
                        "tool_calls": [{
                            "id": "c1",
                            "type": "function",
                            "function": {"name": "ping", "arguments": '{"n": 1}'},
                        }],
                    },
                }]
            },
            {
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": "all done"},
                }]
            },
        ]
        with patch.object(bridge, "_post_chat", side_effect=responses):
            res = bridge.run_tool_loop(
                [{"role": "user", "content": "hi"}],
                tools=[{"type": "function", "function": {"name": "ping", "parameters": {"type": "object", "properties": {}}}}],
                tool_executor=lambda name, args: {"pong": args.get("n")},
                max_rounds=4,
            )
        self.assertEqual(res["content"], "all done")
        self.assertFalse(res["hit_limit"])
        self.assertEqual(len(res["tool_trace"]), 1)
        self.assertEqual(res["tool_trace"][0]["result"], {"pong": 1})

    def test_architect_toolkit_creates_table_compiles_workflow_and_plans_schedule(self):
        kit = ArchitectToolkit(allow_mutations=True)
        t_res = kit.execute("create_table", {
            "name": "测试_二手车目标表",
            "description": "车型与话术",
            "mode": "cycle",
            "fields": [
                {"name": "车型", "field_key": "car_model", "field_type": "text"},
                {"name": "话术", "field_key": "script", "field_type": "text"},
            ],
            "initial_rows": [{"car_model": "二手思域", "script": "你好，看下车况"}],
        })
        self.assertTrue(t_res["ok"])
        self.assertEqual(t_res["table"]["row_count"], 1)

        tables = kit.execute("list_tables", {})
        self.assertTrue(any(tb["name"] == "测试_二手车目标表" for tb in tables["tables"]))

        sdk_code = "\n".join([
            "ctx.web.connect(mode='cdp', cdp_url='http://127.0.0.1:9222', channel='chrome', headless=False)",
            "ctx.web.goto('https://www.douyin.com', wait_until='domcontentloaded')",
            "for row in ctx.iter_pool('测试_二手车目标表', max_items=10):",
            "    ctx.vars['dm_text'] = ctx.ai.ask('润色话术：{{row.script}}', expect_json=False)",
            "    ctx.vars['agent_result'] = ctx.ai.agent('搜索 {{row.car_model}} 今日用户并私信', success_criteria='私信发送成功', scope='web', max_steps=15, allow_human_fallback=True)",
            "    ctx.pool.push('测试_线索台账', {'car_model': '{{row.car_model}}'})",
        ])
        comp = kit.execute("compile_workflow_script", {
            "name": "抖音二手车自动化",
            "description": "自动搜索发私信",
            "python_code": sdk_code,
        })
        self.assertTrue(comp["ok"], comp)
        self.assertIn("loop", comp["step_types"])
        self.assertIsNotNone(kit.compiled_workflow)
        child_types = [c.type for c in kit.compiled_workflow["steps"][2].children]
        self.assertEqual(child_types, ["ai_ask", "ai_agent", "pool_push"])

        sch = kit.execute("plan_schedule", {
            "name": "每日上午九点执行",
            "trigger_type": "cron",
            "cron_expr": "0 9 * * *",
            "enabled": False,
        })
        self.assertTrue(sch["ok"])
        self.assertEqual(len(kit.planned_schedules), 1)

    def test_run_architect_orchestration(self):
        def fake_loop(messages, tools, executor, **kwargs):
            r1 = executor("list_tables", {})
            r2 = executor("create_table", {
                "name": "架构师测试车型表",
                "mode": "cycle",
                "fields": [{"name": "车型", "field_key": "car_model", "field_type": "text"}],
                "initial_rows": [{"car_model": "二手雅阁"}],
            })
            r3 = executor("compile_workflow_script", {
                "name": "架构师测试流程",
                "python_code": "ctx.web.connect()\nctx.vars['res'] = ctx.ai.agent('搜索车型', scope='web', max_steps=6)",
            })
            r4 = executor("plan_schedule", {
                "name": "每日巡检",
                "trigger_type": "cron",
                "cron_expr": "30 9 * * *",
            })
            return {
                "content": "已为您创建数据表、工作流与定时任务。",
                "tool_trace": [
                    {"round": 1, "tool": "list_tables", "result": r1},
                    {"round": 2, "tool": "create_table", "result": r2},
                    {"round": 3, "tool": "compile_workflow_script", "result": r3},
                    {"round": 4, "tool": "plan_schedule", "result": r4},
                ],
            }

        out = run_architect("帮我建二手车表和每天9点半的抖音工作流", tool_loop_fn=fake_loop)
        self.assertIn("架构师测试流程", out["workflow"]["name"])
        self.assertEqual(len(out["artifacts"]["created_tables"]), 1)
        self.assertEqual(len(out["artifacts"]["planned_schedules"]), 1)
        self.assertEqual(len(out["tool_trace"]), 4)

    def test_bounded_agent_web_loop_and_human_fallback(self):
        fake_page = MagicMock()
        fake_web = MagicMock()
        fake_web._page = fake_page
        fake_web._ensure_page.return_value = fake_page
        fake_approval = MagicMock()
        fake_approval.request.return_value = {"approved": True, "text": "done"}
        fake_ai = MagicMock()

        # Round 1: click search box; Round 2: ask human (login QR); Round 3: finish
        fake_ai.chat_with_tools.side_effect = [
            {"content": "", "tool_calls": [{"id": "t1", "name": "web_click", "arguments": {"element_id": 1}}]},
            {"content": "", "tool_calls": [{"id": "t2", "name": "ask_human", "arguments": {"title": "请扫码", "prompt": "登录抖音"}}]},
            {"content": "", "tool_calls": [{"id": "t3", "name": "finish", "arguments": {"success": True, "summary": "私信已发送", "data": {"target_user": "user_01"}}}]},
        ]

        ctx = SimpleNamespace(
            web=fake_web,
            ai=fake_ai,
            approval=fake_approval,
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )

        observations = [
            {"url": "https://www.douyin.com", "title": "抖音", "elements": [{"id": 1, "tag": "input"}], "signature": "s1", "data_url": "data:image/jpeg;base64,AA=="},
            {"url": "https://www.douyin.com/login", "title": "登录", "elements": [], "signature": "s2", "data_url": "data:image/jpeg;base64,BB=="},
            {"url": "https://www.douyin.com/user/1", "title": "主页", "elements": [{"id": 2, "tag": "button", "text": "私信"}], "signature": "s3", "data_url": "data:image/jpeg;base64,CC=="},
        ]
        fake_page.url = observations[0]["url"]
        fake_page.evaluate.return_value = True
        with patch("app.core.ai_agent.observe_web_som", side_effect=observations):
            res = run_bounded_agent(
                ctx,
                goal="搜索思域并发送私信",
                success_criteria="发送成功",
                scope="web",
                max_steps=6,
                allow_human_fallback=True,
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["steps_used"], 3)
        self.assertEqual(res["data"]["target_user"], "user_01")
        fake_web.click.assert_called_once_with('[data-af-som="1"]', timeout_ms=6000)
        fake_approval.request.assert_called_once()

    def test_bounded_agent_stagnation_guard(self):
        fake_page = MagicMock()
        fake_web = MagicMock()
        fake_web._page = fake_page
        fake_web._ensure_page.return_value = fake_page
        fake_ai = MagicMock()
        fake_ai.chat_with_tools.return_value = {
            "content": "",
            "tool_calls": [{"id": "t", "name": "web_click", "arguments": {"element_id": 9}}],
        }
        ctx = SimpleNamespace(
            web=fake_web, ai=fake_ai, approval=MagicMock(),
            mouse=MagicMock(), input=MagicMock(), keyboard=MagicMock(),
            sleep=lambda s: None, _stop_checker=lambda: None,
        )
        same_obs = {"url": "https://example.com", "title": "Same", "elements": [], "signature": "stuck", "data_url": ""}
        with patch("app.core.ai_agent.observe_web_som", return_value=same_obs):
            res = run_bounded_agent(ctx, goal="点按钮", scope="web", max_steps=10, stagnation_limit=2)

        self.assertFalse(res["success"])
        self.assertIn("防死循环熔断", res["summary"])
        self.assertEqual(res["steps_used"], 4)

    def test_ai_agent_code_sync_round_trip_and_executor(self):
        step = WorkflowStep(
            type="ai_agent",
            name="AI 自主发私信",
            params={
                "goal": "搜索{{car}}并发送私信",
                "success_criteria": "发送成功",
                "scope": "web",
                "max_steps": 15,
                "allow_human_fallback": True,
                "fail_if_unsuccessful": True,
                "save_to": "dm_res",
            },
        )
        py = steps_to_python([step])
        self.assertIn("ctx.ai.agent(", py)
        ok, parsed, err, _ = python_to_steps(py, [step])
        self.assertTrue(ok, err)
        self.assertEqual(parsed[0].type, "ai_agent")
        self.assertEqual(parsed[0].params["max_steps"], 15)
        self.assertEqual(parsed[0].params["save_to"], "dm_res")

        class _DummyExecutor(StepExecutor):
            def _run_steps_list(self, *args, **kwargs):
                return None

        executor = _DummyExecutor()
        fake_ctx = SimpleNamespace(vars={"car": "思域"}, secrets={})
        with patch("app.core.ai_agent.run_bounded_agent", return_value={"success": True, "summary": "ok", "steps_used": 2}) as mock_agent:
            out = executor._execute_step_core(
                step,
                fake_ctx,
                WorkflowSettings(),
                handle=None,
                depth=0,
                emit_log=lambda *a, **kw: None,
            )
        self.assertTrue(out["success"])
        self.assertEqual(fake_ctx.vars["dm_res"]["summary"], "ok")
        self.assertEqual(mock_agent.call_args.kwargs["goal"], "搜索思域并发送私信")

    def test_architect_endpoint_handles_missing_key_and_success(self):
        from main import app
        client = TestClient(app)
        with patch("app.api.workflows.run_architect", return_value={
            "reply": "ok",
            "workflow": None,
            "artifacts": {"created_tables": [], "updated_tables": [], "created_schedules": [], "planned_schedules": []},
            "tool_trace": [],
        }):
            resp = client.post("/api/workflows/architect", json={"prompt": "帮我设计一个任务"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["reply"], "ok")

    def test_aibridge_anthropic_and_tool_choice_fallback(self):
        # 1. OpenAI tool_choice="required" 400 fallback -> "auto" + text-JSON fallback
        oai = AIBridge(base_url="http://127.0.0.1:11434/v1", api_key="", model="local")
        with patch.object(
            oai,
            "_post_chat",
            side_effect=[
                RuntimeError("AI 接口请求失败 (400): tool_choice required unsupported"),
                {"choices": [{"finish_reason": "stop", "message": {"content": '{"tool": "ping", "arguments": {"x": 2}}'}}]},
            ],
        ) as mock_post:
            res = oai.chat_with_tools(
                [{"role": "user", "content": "ping"}],
                tools=[{"type": "function", "function": {"name": "ping", "parameters": {"type": "object", "properties": {}}}}],
                tool_choice="required",
            )
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(res["tool_calls"][0]["name"], "ping")
        self.assertEqual(res["tool_calls"][0]["arguments"], {"x": 2})

        # 2. Anthropic Messages API adapter
        anth = AIBridge(base_url="https://api.anthropic.com/v1", api_key="sk-ant-test", model="claude-sonnet-4-20250514")
        self.assertTrue(anth._is_anthropic())
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "stop_reason": "tool_use",
            "content": [
                {"type": "text", "text": "Checking"},
                {"type": "tool_use", "id": "tu_1", "name": "ping", "input": {"k": "v"}},
            ],
        }
        with patch("httpx.Client") as mock_client:
            mock_client.return_value.__enter__.return_value.post.return_value = fake_resp
            ares = anth.chat_with_tools(
                [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
                tools=[{"type": "function", "function": {"name": "ping", "parameters": {"type": "object", "properties": {}}}}],
            )
        self.assertEqual(ares["tool_calls"][0]["name"], "ping")
        self.assertEqual(ares["tool_calls"][0]["arguments"], {"k": "v"})

    def test_bounded_agent_tabs_pools_and_hud(self):
        from app.database import db
        from app.models import DataFieldCreate, DataPoolCreate

        db.create_pool(DataPoolCreate(
            name="测试_agent线索表",
            mode="consume_once",
            fields=[DataFieldCreate(name="用户", field_key="uid", field_type="text")],
            initial_items=[{"uid": "user_old"}],
        ))

        fake_page = MagicMock()
        fake_web = MagicMock()
        fake_web._page = fake_page
        fake_web._ensure_page.return_value = fake_page
        fake_web.list_tabs.return_value = [{"index": 0, "title": "搜索", "url": "https://a", "active": True}]
        fake_web.switch_tab.return_value = {"url": "https://b", "title": "详情"}
        fake_ai = MagicMock()
        fake_ai.chat_with_tools.side_effect = [
            {"content": "", "tool_calls": [{"id": "1", "name": "pool_find", "arguments": {"table_name": "测试_agent线索表", "field_key": "uid", "value": "user_new"}}]},
            {"content": "", "tool_calls": [{"id": "2", "name": "web_list_tabs", "arguments": {}}]},
            {"content": "", "tool_calls": [{"id": "3", "name": "pool_push", "arguments": {"table_name": "测试_agent线索表", "row": {"uid": "user_new"}}}]},
            {"content": "", "tool_calls": [{"id": "4", "name": "set_var", "arguments": {"key": "sent_user", "value": "user_new"}}]},
            {"content": "", "tool_calls": [{"id": "5", "name": "finish", "arguments": {"success": True, "summary": "已查重并入库"}}]},
        ]
        hud_updates: list[str] = []
        ctx = SimpleNamespace(
            vars={},
            web=fake_web,
            ai=fake_ai,
            approval=MagicMock(),
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )
        obs = {"url": "https://www.douyin.com", "title": "抖音", "elements": [], "signature": "sig", "data_url": ""}
        with patch("app.core.ai_agent.observe_web_som", side_effect=[
            {**obs, "signature": "s1"},
            {**obs, "signature": "s2"},
            {**obs, "signature": "s3"},
            {**obs, "signature": "s4"},
            {**obs, "signature": "s5"},
        ]):
            res = run_bounded_agent(ctx, goal="查重并记录", scope="web", max_steps=8, hud_fn=hud_updates.append)

        self.assertTrue(res["success"])
        self.assertEqual(ctx.vars["sent_user"], "user_new")
        self.assertTrue(any("pool_push" in h for h in hud_updates))
        self.assertTrue(db.find_pool_rows("测试_agent线索表", field_ident="uid", value="user_new"))

    def test_toolkit_link_tables_and_pools_ai_generate_endpoint(self):
        from main import app

        kit = ArchitectToolkit(allow_mutations=True)
        kit.execute("create_table", {
            "name": "关联源表_线索",
            "mode": "consume_once",
            "fields": [{"name": "用户", "field_key": "uid", "field_type": "text"}],
        })
        kit.execute("create_table", {
            "name": "关联目标表_车型",
            "mode": "cycle",
            "fields": [{"name": "车型", "field_key": "car_model", "field_type": "text"}],
        })
        link_res = kit.execute("link_tables", {
            "src_table": "关联源表_线索",
            "field_name": "所属车型",
            "field_key": "car_ref",
            "target_table": "关联目标表_车型",
        })
        self.assertTrue(link_res["ok"], link_res)

        client = TestClient(app)
        with patch("app.api.pools.generate_tables_with_ai", return_value={
            "reply": "已建表",
            "primary_id": "pool_1",
            "artifacts": {"created_tables": [{"id": "pool_1", "name": "T", "mode": "cycle", "row_count": 1, "fields": ["a"]}], "updated_tables": [], "created_schedules": [], "planned_schedules": []},
        }):
            resp = client.post("/api/pools/ai-generate", json={"prompt": "建一个车型表"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["primary_id"], "pool_1")

    def test_subworkflow_creation_and_unified_endpoint_fastpaths(self):
        from main import app

        def fake_loop(messages, tools, executor, **kwargs):
            sub = executor("create_subworkflow", {
                "name": "子流程_抖音发私信",
                "description": "可复用的发私信子流程",
                "python_code": "ctx.vars['res'] = ctx.ai.agent('进入主页发私信', scope='web', max_steps=10)",
                "inputs": [{"key": "car_model", "type": "string", "required": True}],
                "outputs": [{"key": "res", "desc": "发送结果"}],
            })
            self.assertTrue(sub["ok"], sub)
            wf_id = sub["workflow_id"]
            comp = executor("compile_workflow_script", {
                "name": "主流程",
                "apply_mode": "append_current",
                "python_code": f"ctx.vars['sub'] = ctx.call_workflow({wf_id!r}, {{'car_model': '思域'}})",
            })
            self.assertTrue(comp["ok"], comp)
            return {"content": "已生成子流程并追加调用步骤。", "tool_trace": []}

        out = run_architect(
            "帮我生成一个发私信子流程并在当前流程后调用",
            existing_workflow_id="wf_parent_1",
            existing_workflow_name="主流程",
            existing_script_code="ctx.web.connect()",
            tool_loop_fn=fake_loop,
        )
        self.assertEqual(len(out["artifacts"]["created_workflows"]), 1)
        self.assertEqual(out["workflow"]["apply_mode"], "append_current")
        self.assertEqual(out["workflow"]["steps"][0]["type"], "call_workflow")

        client = TestClient(app)
        # Local home fast-path works with single unified endpoint without model config
        r_home = client.post("/api/workflows/architect", json={"prompt": "你好", "home": True})
        self.assertEqual(r_home.status_code, 200)
        self.assertEqual(r_home.json()["source"], "local")
        self.assertTrue(r_home.json()["reply"])

        # Local editor fast-path works with single unified endpoint without model config
        r_edit = client.post("/api/workflows/architect", json={
            "prompt": "全部折叠",
            "editor": {"types": ["wait", "log_message"], "selected": 1},
        })
        self.assertEqual(r_edit.status_code, 200)
        self.assertEqual(r_edit.json()["source"], "local")
        self.assertEqual(r_edit.json()["commands"], [["collapseAll"]])
