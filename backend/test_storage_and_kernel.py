"""Unit tests for Wave 1 & Wave 2: modular storage, EventBus, StepRegistry, Telemetry, and SkillCache."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.ai_agent import run_bounded_agent
from app.core.runner import ActiveRunHandle, WorkflowRunner
from app.database import db
from app.engine.event_bus import EventBus
from app.engine.step_registry import step_registry
from app.models import DataFieldCreate, DataPoolCreate, WorkflowCreate, WorkflowSettings, WorkflowStep


class StorageAndKernelTests(unittest.TestCase):
    def test_event_bus_topic_subscriptions(self):
        bus = EventBus()
        seen = []
        bus.subscribe("step_", lambda evt, data: seen.append((evt, data["id"])))
        bus.emit("step_started", {"id": 1})
        bus.emit("pool_updated", {"id": 2})
        bus.emit("step_finished", {"id": 3})
        self.assertEqual(seen, [("step_started", 1), ("step_finished", 3)])

    def test_step_registry_registers_ai_and_pool_handlers(self):
        registered = step_registry.registered_types()
        for expected in ("ai_ask", "ai_vision", "ai_agent", "pool_pop", "pool_push", "pool_update", "pool_find"):
            self.assertIn(expected, registered)

    def test_pool_list_uses_batch_aggregation_accurately(self):
        p1 = db.create_pool(DataPoolCreate(
            name="批量统计测试表A",
            mode="consume_once",
            fields=[DataFieldCreate(name="名称", field_key="name", field_type="text")],
            initial_items=[{"name": "a1"}, {"name": "a2"}],
        ))
        db.pop_pool_item(p1["id"], run_id="r_test")
        pools = {p["id"]: p for p in db.list_pools()}
        self.assertEqual(pools[p1["id"]]["total_count"], 2)
        self.assertEqual(pools[p1["id"]]["available_count"], 1)
        self.assertEqual(pools[p1["id"]]["consumed_count"], 1)
        self.assertEqual(len(pools[p1["id"]]["fields"]), 1)

    def test_step_telemetry_and_metrics_endpoints(self):
        from main import app

        wf = db.create_workflow(WorkflowCreate(
            name="量化测试流程",
            steps=[
                WorkflowStep(id="s_var", name="设置变量", type="set_var", params={"key": "k", "value": "v"}),
                WorkflowStep(id="s_log", name="打印日志", type="log_message", params={"message": "{{k}}", "level": "info"}),
            ],
        ))
        run_id = db.create_run(wf.id, wf.name, "manual", 2, {})
        handle = ActiveRunHandle(run_id, wf.id, wf.name)
        ctx = SimpleNamespace(
            vars={},
            secrets={},
            web=SimpleNamespace(check_access=lambda **kw: None),
            sleep=lambda s: None,
        )
        runner = WorkflowRunner()
        runner._run_steps_list(wf.steps, ctx, WorkflowSettings(default_delay_ms=0), handle, lambda *a, **kw: None, workflow_id=wf.id)

        client = TestClient(app)
        rm = client.get(f"/api/runs/{run_id}/metrics")
        self.assertEqual(rm.status_code, 200)
        self.assertEqual(len(rm.json()["steps"]), 2)

        wm = client.get(f"/api/workflows/{wf.id}/metrics")
        self.assertEqual(wm.status_code, 200)
        body = wm.json()
        self.assertEqual(body["sample_count"], 2)
        self.assertEqual(body["overall_success_rate"], 100.0)
        self.assertEqual(len(body["steps"]), 2)

    def test_skill_cache_learns_parameterized_actions_and_replays_zero_tokens(self):
        fake_page = MagicMock()
        fake_page.url = "https://www.douyin.com/search"
        fake_page.evaluate.return_value = True
        fake_web = MagicMock()
        fake_web._page = fake_page
        fake_web._ensure_page.return_value = fake_page
        fake_ai = MagicMock()
        fake_ai.chat_with_tools.side_effect = [
            {
                "content": "",
                "usage": {"total_tokens": 350},
                "tool_calls": [{"id": "t1", "name": "web_input", "arguments": {"element_id": 1, "text": "二手思域", "press_enter": True}}],
            },
            {
                "content": "",
                "usage": {"total_tokens": 250},
                "tool_calls": [{"id": "t2", "name": "web_click", "arguments": {"element_id": 2}}],
            },
            {
                "content": "",
                "usage": {"total_tokens": 120},
                "tool_calls": [{"id": "t3", "name": "finish", "arguments": {"success": True, "summary": "已筛选"}}],
            },
        ]

        ctx1 = SimpleNamespace(
            vars={"row": {"car_model": "二手思域"}},
            web=fake_web,
            ai=fake_ai,
            approval=MagicMock(),
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )
        raw_goal = "搜索 {{row.car_model}} 并点筛选"
        obs1 = {
            "url": "https://www.douyin.com/search",
            "title": "抖音搜索",
            "elements": [
                {"id": 1, "tag": "input", "type": "search", "selector_hint": "input[placeholder=\"搜索\"]"},
                {"id": 2, "tag": "button", "text": "筛选", "selector_hint": "button:has-text(\"筛选\")"},
            ],
            "signature": "s1",
            "data_url": "data:image/jpeg;base64,AA==",
        }
        frames = [obs1, {**obs1, "signature": "s2"}, {**obs1, "signature": "s3", "title": "筛选结果"}]
        with patch("app.core.ai_agent.observe_web_som", side_effect=frames):
            r1 = run_bounded_agent(
                ctx1,
                goal="搜索 二手思域 并点筛选",
                raw_goal=raw_goal,
                scope="web",
                max_steps=6,
                use_skill_cache=True,
            )
        self.assertTrue(r1["success"])
        self.assertFalse(r1["cache_hit"])
        self.assertEqual(r1["tokens_used"], 720)

        # Second iteration with a DIFFERENT car_model should replay cached selectors with ZERO AI calls!
        fake_web.reset_mock()
        fake_ai.reset_mock()
        ctx2 = SimpleNamespace(
            vars={"row": {"car_model": "二手雅阁"}},
            web=fake_web,
            ai=fake_ai,
            approval=MagicMock(),
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )
        with patch("app.core.ai_agent.observe_web_som", side_effect=frames) as observe:
            r2 = run_bounded_agent(
                ctx2,
                goal="搜索 二手雅阁 并点筛选",
                raw_goal=raw_goal,
                scope="web",
                max_steps=6,
                use_skill_cache=True,
            )
        self.assertTrue(all(not c.kwargs["include_screenshot"] for c in observe.call_args_list))
        self.assertTrue(r2["success"])
        self.assertTrue(r2["cache_hit"])
        self.assertEqual(r2["tokens_used"], 0)
        fake_ai.chat_with_tools.assert_not_called()
        fake_web.input_text.assert_called_once()
        self.assertEqual(fake_web.input_text.call_args.args[1], "二手雅阁")
        fake_web.click.assert_called_once_with('[data-af-som="2"]', timeout_ms=6000)


class RehearsalAndVoiceTests(unittest.TestCase):
    def test_clean_recorded_steps_merges_waits_and_dedupes_window_activate(self):
        from app.core.ai_abstractor import clean_recorded_steps

        raw = [
            WorkflowStep(id="w1", name="微等待", type="wait", params={"ms": 60}),
            WorkflowStep(id="a1", name="激活窗口", type="window_activate", params={"title_pattern": "抖音"}),
            WorkflowStep(id="a2", name="重复激活", type="window_activate", params={"title_pattern": "抖音"}),
            WorkflowStep(id="w2", name="等200ms", type="wait", params={"ms": 200}),
            WorkflowStep(id="w3", name="等350ms", type="wait", params={"ms": 350}),
            WorkflowStep(id="w4", name="智能等", type="wait", params={"ms": 500, "smart_wait": True}),
            WorkflowStep(
                id="grp",
                name="组合",
                type="loop",
                params={"loop_mode": "times", "times": 1},
                children=[
                    WorkflowStep(id="cw1", name="微等", type="wait", params={"ms": 50}),
                    WorkflowStep(id="cw2", name="等300ms", type="wait", params={"ms": 300}),
                ],
            ),
        ]
        cleaned = clean_recorded_steps(raw)
        self.assertEqual([s.id for s in cleaned], ["a1", "w2", "w4", "grp"])
        self.assertEqual(cleaned[1].params["ms"], 550)
        self.assertEqual([s.id for s in cleaned[3].children], ["cw2"])

    def test_abstract_workflow_and_endpoint_compile_with_mock_tool_loop(self):
        from main import app
        from app.core.ai_abstractor import abstract_workflow_with_ai

        raw = [
            WorkflowStep(id="w0", name="微等待", type="wait", params={"ms": 40}),
            WorkflowStep(id="log1", name="记日志", type="log_message", params={"message": "思域"}),
        ]

        def fake_tool_loop(_messages, _tools, exec_fn, **_kw):
            r_tbl = exec_fn("create_table", {
                "name": "演练线索表",
                "mode": "consume_once",
                "fields": [{"name": "关键词", "field_key": "kw", "field_type": "text"}],
                "rows": [{"kw": "思域"}],
            })
            self.assertTrue(r_tbl["ok"])
            r_cmp = exec_fn("compile_workflow_script", {
                "name": "演练抽象流程",
                "apply_mode": "replace_current",
                "python_code": (
                    "for row in ctx.iter_pool('演练线索表', max_items=10):\n"
                    "    ctx.log('{{row.kw}}')\n"
                ),
            })
            self.assertTrue(r_cmp["ok"])
            return {"content": "已提取关键字入表并参数化", "tool_calls": []}

        res = abstract_workflow_with_ai(raw, workflow_name="录制脚本", tool_loop_fn=fake_tool_loop)
        self.assertEqual(res["original_count"], 2)
        self.assertEqual(res["cleaned_count"], 1)
        self.assertIsNotNone(res["workflow"])
        self.assertEqual(res["workflow"]["apply_mode"], "replace_current")
        self.assertEqual(len(res["artifacts"]["created_tables"]), 1)

        with patch("app.api.workflows.abstract_workflow_with_ai", return_value=res):
            client = TestClient(app)
            resp = client.post("/api/workflows/abstract", json={
                "workflow_name": "录制脚本",
                "steps": [s.model_dump() for s in raw],
                "hint": "参数化关键词",
            })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["cleaned_count"], 1)

    def test_architect_toolkit_rehearsal_dry_run_clamping_and_reports(self):
        from app.core.ai_tools import ArchitectToolkit

        wf = db.create_workflow(WorkflowCreate(
            name="批量外呼演练",
            steps=[
                WorkflowStep(
                    id="lp1",
                    name="大循环",
                    type="loop_list",
                    params={"pool_id": "p_x", "max_items": 500},
                    children=[
                        WorkflowStep(id="lp2", name="内循环", type="loop", params={"loop_mode": "times", "times": 20}),
                    ],
                )
            ],
        ))
        run_id = db.create_run(wf.id, wf.name, "manual", 1, {})
        db.add_run_log(run_id, "info", "测试运行日志", step_id="lp1", step_name="大循环")
        db.record_step_metric(
            run_id=run_id,
            workflow_id=wf.id,
            step_id="lp1",
            step_name="大循环",
            step_type="loop_list",
            status="success",
            duration_ms=120,
        )

        kit_ro = ArchitectToolkit(allow_mutations=False)
        self.assertFalse(kit_ro.execute("start_recording", {})["ok"])

        kit = ArchitectToolkit(allow_mutations=True)
        with patch("app.core.runner.runner.start_workflow_async") as start:
            self.assertTrue(kit_ro.execute("run_workflow_dry_run", {"workflow_id": wf.id})["ok"])
            dry_res = kit.execute("run_workflow_dry_run", {"workflow_id": wf.id, "max_items": 99})
            start.assert_not_called()
        self.assertTrue(dry_res["ok"])
        self.assertEqual(dry_res["clamped_max_items"], 3)
        self.assertEqual(dry_res["mode"], "static_preview")
        self.assertFalse(dry_res["executed"])
        self.assertIsNone(dry_res["run_id"])
        self.assertEqual([item["preview_limit"] for item in dry_res["loops"]], [3, 3])
        self.assertEqual([item["runtime_limit"] for item in dry_res["loops"]], [500, 20])
        # Saved DB workflow must remain untouched at 500
        self.assertEqual(db.get_workflow(wf.id).steps[0].params["max_items"], 500)

        rep = kit.execute("get_run_report", {"run_id": run_id})
        self.assertTrue(rep["ok"])
        self.assertEqual(len(rep["step_metrics"]), 1)
        self.assertEqual(rep["recent_logs"][0]["msg"], "测试运行日志")

        ana = kit.execute("analyze_workflow_metrics", {"workflow_id": wf.id})
        self.assertTrue(ana["ok"])
        self.assertEqual(ana["sample_count"], 1)

        class FakeRecorder:
            def __init__(self):
                self.is_recording = False

            def start(self, **kw):
                self.is_recording = True
                return {"recording": True, **kw}

            def stop(self):
                self.is_recording = False
                return {"steps": [{"id": "rs1", "name": "输入", "type": "type_text", "params": {"text": "hi"}}]}

        fake_rec = FakeRecorder()
        # An explicit recording request receives a separate toolkit from a rehearsal.
        kit = ArchitectToolkit(allow_mutations=True)
        fake_tb = SimpleNamespace(open_recorder_pill=lambda *a, **kw: None, close_recorder_pill=lambda: None)
        with (
            patch("app.core.recorder.recorder", fake_rec),
            patch("app.core.overlay_tools.toolbox_manager", fake_tb),
            patch("app.core.window_engine.list_windows", return_value=[{"hwnd": 1, "title": "Chrome"}]),
        ):
            r_start = kit.execute("start_recording", {"target_workflow_id": wf.id})
            self.assertTrue(r_start["ok"])
            r_stop = kit.execute("stop_recording", {})
            self.assertTrue(r_stop["ok"])
            self.assertEqual(r_stop["step_count"], 1)

    def test_voice_transcription_bridge_and_endpoint(self):
        from main import app
        from app.core.ai_bridge import AIBridge, MissingModelConfig

        bridge = AIBridge(
            base_url="https://api.example.com/v1",
            api_key="sk-test",
            model="gpt-4o",
        )
        fake_resp = SimpleNamespace(status_code=200, json=lambda: {"text": "每天九点自动在抖音搜二手思域"}, text="ok")
        fake_http = MagicMock()
        fake_http.__enter__.return_value = fake_http
        fake_http.post.return_value = fake_resp
        with patch("app.core.ai_bridge.httpx.Client", return_value=fake_http):
            txt = bridge.transcribe_audio(b"RIFF....", filename="voice.webm")
        self.assertEqual(txt, "每天九点自动在抖音搜二手思域")
        self.assertTrue(fake_http.post.call_args.args[0].endswith("/audio/transcriptions"))

        client = TestClient(app)
        with patch("app.api.workflows.AIBridge.transcribe_audio", return_value="打开抖音并检索车型"):
            resp = client.post("/api/workflows/transcribe", files={"file": ("voice.webm", b"abc", "audio/webm")})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["text"], "打开抖音并检索车型")

        with patch("app.api.workflows.AIBridge.transcribe_audio", side_effect=MissingModelConfig("missing")):
            resp409 = client.post("/api/workflows/transcribe", files={"file": ("voice.webm", b"abc", "audio/webm")})
        self.assertEqual(resp409.status_code, 409)


class Wave4AndHardeningTests(unittest.TestCase):
    def test_tools_api_split_routers_and_facade_exports(self):
        from fastapi.testclient import TestClient
        from main import app
        from app.api import tools

        for attr in ("recorder_status", "pick_screen_point", "mobile_info", "env_check", "tunnel_manager", "relay_client"):
            self.assertTrue(hasattr(tools, attr), f"Missing facade export: {attr}")

        client = TestClient(app)
        with (
            patch("app.api.inspector.list_windows", return_value=[]),
            patch("app.core.env_check.check_system_environment", return_value={"ok": True}),
            patch("app.core.env_check.get_autostart_enabled", return_value=False),
        ):
            for path in (
                "/api/tools/recorder/status",
                "/api/tools/widget-state",
                "/api/tools/windows",
                "/api/tools/relay/status",
                "/api/tools/tunnel/status",
                "/api/tools/env-check",
                "/api/tools/autostart",
            ):
                resp = client.get(path)
                self.assertEqual(resp.status_code, 200, f"{path} failed: {resp.text}")

    def test_architect_toolkit_readonly_blocks_all_mutations(self):
        from app.core.ai_tools import ArchitectToolkit

        kit = ArchitectToolkit(allow_mutations=False)
        before_pools = len(db.list_pools())
        before_wfs = len(db.list_workflows())

        for tool_name, payload in (
            ("create_table", {"name": "禁止建表", "mode": "consume_once", "fields": [{"name": "a", "field_key": "a", "field_type": "text"}]}),
            ("append_table_rows", {"pool_name_or_id": "missing", "rows": [{"a": "1"}]}),
            ("create_subworkflow", {"name": "禁止子流程", "python_code": "ctx.log('x')"}),
            ("create_schedule", {"name": "禁止定时", "workflow_id": "wf_x", "trigger_type": "interval", "interval_seconds": 60}),
            ("start_recording", {}),
            ("stop_recording", {}),
            ("run_workflow_dry_run", {"workflow_id": "wf_x"}),
        ):
            res = kit.execute(tool_name, payload)
            self.assertFalse(res.get("ok"), f"{tool_name} should fail in readonly mode")

        self.assertEqual(len(db.list_pools()), before_pools)
        self.assertEqual(len(db.list_workflows()), before_wfs)

    def test_sqlite_pool_concurrent_metric_writes_and_reads(self):
        import concurrent.futures

        wf = db.create_workflow(WorkflowCreate(
            name="并发压力测试",
            steps=[WorkflowStep(id="s1", name="日志", type="log_message", params={"message": "ok"})],
        ))
        run_id = db.create_run(wf.id, wf.name, "manual", 1, {})

        def worker(idx: int):
            db.record_step_metric(
                run_id=run_id,
                workflow_id=wf.id,
                step_id=f"s_{idx % 3}",
                step_name="步骤",
                step_type="log_message",
                status="success",
                duration_ms=10 + idx,
            )
            _ = db.list_workflows()
            _ = db.list_pools()
            return idx

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(worker, range(24)))
        self.assertEqual(len(results), 24)
        summary = db.get_workflow_metrics_summary(wf.id)
        self.assertEqual(summary["sample_count"], 24)


class Wave6OptimizationTests(unittest.TestCase):
    def test_audio_devices_and_multimodal_transcribe_fallback(self):
        from main import app
        from app.core.ai_bridge import AIBridge

        client = TestClient(app)
        dev_resp = client.get("/api/tools/audio/devices")
        self.assertEqual(dev_resp.status_code, 200)
        self.assertIn("devices", dev_resp.json())

        bridge = AIBridge(base_url="https://api.example.com/v1", api_key="sk-test", model="gemini-2.5-flash")
        whisper_404 = SimpleNamespace(status_code=404, text="not implemented", json=lambda: {})
        chat_200 = SimpleNamespace(
            status_code=200,
            text="ok",
            json=lambda: {"choices": [{"message": {"content": "打开抖音并私信最新车主"}}]},
        )
        fake_http = MagicMock()
        fake_http.__enter__.return_value = fake_http
        fake_http.post.side_effect = [whisper_404, chat_200]
        with patch("app.core.ai_bridge.httpx.Client", return_value=fake_http):
            txt = bridge.transcribe_audio(b"WEBM....", filename="voice.webm", mime_type="audio/webm")
        self.assertEqual(txt, "打开抖音并私信最新车主")
        self.assertTrue(fake_http.post.call_args_list[1].args[0].endswith("/chat/completions"))

    def test_skill_cache_scroll_key_embedded_template_and_crud(self):
        from main import app

        fake_page = MagicMock()
        fake_page.url = "https://www.douyin.com/search"
        fake_page.evaluate.return_value = True
        fake_web = MagicMock()
        fake_web._page = fake_page
        fake_web._ensure_page.return_value = fake_page
        fake_ai = MagicMock()
        fake_ai.chat_with_tools.side_effect = [
            {"content": "", "usage": {"total_tokens": 180}, "tool_calls": [{"id": "a1", "name": "web_input", "arguments": {"element_id": 1, "text": "最新 二手思域", "press_enter": False}}]},
            {"content": "", "usage": {"total_tokens": 90}, "tool_calls": [{"id": "a2", "name": "web_press_key", "arguments": {"key": "Enter"}}]},
            {"content": "", "usage": {"total_tokens": 90}, "tool_calls": [{"id": "a3", "name": "web_scroll", "arguments": {"direction": "down", "amount": 600}}]},
            {"content": "", "usage": {"total_tokens": 60}, "tool_calls": [{"id": "a4", "name": "finish", "arguments": {"success": True, "summary": "done"}}]},
        ]
        raw_goal = "检索 最新 {{row.car_model}} 车源并翻页"
        obs1 = {
            "url": "https://www.douyin.com/search",
            "title": "Douyin",
            "elements": [{"id": 1, "tag": "input", "selector_hint": "input.search", "type": "search"}],
            "signature": "obs1",
            "data_url": "data:image/jpeg;base64,AA==",
        }
        ctx1 = SimpleNamespace(
            vars={"row": {"car_model": "二手思域"}},
            web=fake_web,
            ai=fake_ai,
            approval=MagicMock(),
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )
        frames = [
            obs1,
            {**obs1, "signature": "obs2", "elements": [{**obs1["elements"][0], "focused": True}]},
            {**obs1, "signature": "obs3"},
            {**obs1, "signature": "obs4", "scrollY": 600},
        ]
        with patch("app.core.ai_agent.observe_web_som", side_effect=frames):
            r1 = run_bounded_agent(ctx1, goal="检索 最新 二手思域 车源并翻页", raw_goal=raw_goal, scope="web", max_steps=6, use_skill_cache=True)
        self.assertTrue(r1["success"])

        fake_web.reset_mock()
        fake_page.reset_mock()
        fake_ai.reset_mock()
        ctx2 = SimpleNamespace(
            vars={"row": {"car_model": "二手宝马"}},
            web=fake_web,
            ai=fake_ai,
            approval=MagicMock(),
            mouse=MagicMock(),
            input=MagicMock(),
            keyboard=MagicMock(),
            sleep=lambda s: None,
            _stop_checker=lambda: None,
        )
        with patch("app.core.ai_agent.observe_web_som", side_effect=frames):
            r2 = run_bounded_agent(ctx2, goal="检索 最新 二手宝马 车源并翻页", raw_goal=raw_goal, scope="web", max_steps=6, use_skill_cache=True)
        self.assertTrue(r2["cache_hit"])
        fake_ai.chat_with_tools.assert_not_called()
        self.assertEqual(fake_web.input_text.call_args.args[1], "最新 二手宝马")
        fake_page.keyboard.press.assert_called_once_with("Enter")
        fake_web.scroll.assert_called_once_with(delta_y=600)

        client = TestClient(app)
        sk_list = client.get("/api/tools/skills").json()["skills"]
        self.assertTrue(len(sk_list) >= 1)
        sk_id = sk_list[0]["id"]
        self.assertTrue(client.delete(f"/api/tools/skills/{sk_id}").json()["deleted"])

    def test_optimizer_diagnosis_rewrite_and_retention_pruning(self):
        from main import app
        from app.core.ai_optimizer import build_quantitative_diagnosis, optimize_workflow_with_metrics

        wf = db.create_workflow(WorkflowCreate(
            name="待优化流程",
            steps=[
                WorkflowStep(id="st_bad", name="脆弱点击", type="mouse_click", params={"x": 100, "y": 200}),
                WorkflowStep(id="st_wait", name="长等待", type="wait", params={"ms": 3000, "smart_wait": False}),
            ],
        ))
        for _ in range(3):
            r_id = db.create_run(wf.id, wf.name, "manual", 2, {})
            db.add_run_log(r_id, "info", "测试日志")
            db.record_step_metric(run_id=r_id, workflow_id=wf.id, step_id="st_bad", step_name="脆弱点击", step_type="mouse_click", status="failed", duration_ms=6500, retry_count=2)
            db.update_run(r_id, status="failed")

        rep = build_quantitative_diagnosis(wf.id, wf.steps)
        self.assertLess(rep["health_score"], 90)
        self.assertTrue(any(b["step_id"] == "st_bad" for b in rep["bottlenecks"]))
        self.assertTrue(any(b["step_id"] == "st_wait" for b in rep["bottlenecks"]))

        def fake_loop(_msgs, _tools, exec_fn, **_kw):
            r = exec_fn("compile_workflow_script", {"name": "优化版", "apply_mode": "replace_current", "python_code": "ctx.log('optimized')\n"})
            self.assertTrue(r["ok"])
            return {"content": "已消除固定等待并加固点击", "tool_calls": []}

        opt = optimize_workflow_with_metrics(
            workflow_id=wf.id,
            workflow_name=wf.name,
            steps=wf.steps,
            allow_ai_rewrite=True,
            tool_loop_fn=fake_loop,
        )
        self.assertIsNotNone(opt["workflow"])
        client = TestClient(app)
        resp = client.post(f"/api/workflows/{wf.id}/optimize", json={"allow_ai_rewrite": False})
        self.assertEqual(resp.status_code, 200)
        self.assertLess(resp.json()["health_score"], 90)

        # Web handlers registered cleanly in step_registry
        for wt in ("web_connect", "web_goto", "web_click", "web_input", "web_wait", "web_extract", "web_select", "web_eval_js", "web_switch_tab", "web_scroll"):
            self.assertIn(wt, step_registry.registered_types())

        # Retention pruning keeps newest finished runs and metrics cleanly
        for i in range(25):
            rid = db.create_run(wf.id, wf.name, "manual", 1, {})
            db.update_run(rid, status="completed")
        pruned_runs = db.prune_old_runs(max_runs=20)
        self.assertGreaterEqual(pruned_runs, 5)
        self.assertLessEqual(len(db.list_runs(limit=200)), 25)

    def test_lan_pin_guard_protects_remote_ai_and_recorder_routes(self):
        from fastapi.testclient import TestClient
        from main import app

        client = TestClient(app)
        orig_cfg = db.get_global_config()
        try:
            db.save_global_config(orig_cfg.model_copy(update={"mobile_pin": ""}))
            remote_hdr = {"x-forwarded-for": "203.0.113.5"}
            for method, path, kwargs in (
                ("POST", "/api/workflows/architect", {"json": {"prompt": "hi"}}),
                ("POST", "/api/workflows/abstract", {"json": {"steps": []}}),
                ("POST", "/api/workflows/transcribe", {"files": {"file": ("v.webm", b"x", "audio/webm")}}),
                ("POST", "/api/workflows/wf_none/optimize", {"json": {"allow_ai_rewrite": False}}),
                ("GET", "/api/tools/recorder/status", {}),
                ("DELETE", "/api/tools/skills/skc_missing", {}),
            ):
                res = client.request(method, path, headers=remote_hdr, **kwargs)
                self.assertEqual(res.status_code, 403, f"Expected 403 for {method} {path}: {res.text}")

            db.save_global_config(orig_cfg.model_copy(update={"mobile_pin": "998877"}))
            res_bad = client.get("/api/tools/recorder/status", headers=remote_hdr)
            self.assertEqual(res_bad.status_code, 401)
            res_ok = client.get("/api/tools/recorder/status", headers={**remote_hdr, "X-AutoForge-Pin": "998877"})
            self.assertEqual(res_ok.status_code, 200)
        finally:
            db.save_global_config(orig_cfg)
