"""Stage 1 Jarvis-ready architecture tests: silent UIA, structure-first agent, streaming lines, fast router, memory, and flywheel."""
from __future__ import annotations

import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import httpx

from app.core.ai_agent import run_bounded_agent
from app.core.ai_bridge import AIBridge
from app.core.ai_tools import ArchitectToolkit
from app.core.chat_stream import ActionLineBuffer, ChatStream
from app.core.intent_router import classify_route_heuristic, route_intent
from app.core.runner import WorkflowRunner
from app.core.sensory_motor import ContextSnapshot, PythonSensoryMotor
from app.core.window_engine import UIAEngine
from app.database import db
from app.models import DataFieldCreate, DataPoolCreate, WorkflowCreate, WorkflowStep


class _FakeCtxManager:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Stage1JarvisArchitectureTests(unittest.TestCase):
    def test_silent_uia_click_and_set_text_do_not_steal_focus(self):
        ctrl = MagicMock()
        rect = SimpleNamespace(left=10, top=20, right=110, bottom=60, width=lambda: 100, height=lambda: 40)
        ctrl.BoundingRectangle = rect
        ctrl.Name = "发送"
        ctrl.ControlTypeName = "ButtonControl"
        ctrl.AutomationId = "sendBtn"
        ctrl.ClassName = "Button"
        ctrl.IsEnabled = True
        ctrl.IsOffscreen = False
        inv = MagicMock()
        ctrl.GetInvokePattern.return_value = inv
        vp = MagicMock(IsReadOnly=False, Value="old")
        ctrl.GetValuePattern.return_value = vp

        fake_auto = MagicMock()
        fake_auto.UIAutomationInitializerInThread.return_value = _FakeCtxManager()
        engine = UIAEngine()
        with patch("app.core.window_engine.activate_window") as mock_activate, \
             patch.object(engine, "_find_control_in_thread", return_value=ctrl), \
             patch.dict("sys.modules", {"uiautomation": fake_auto}):
            info = engine.click_control(window_title="记事本", control_name="发送", silent=True)
            self.assertTrue(info["silent"])
            inv.Invoke.assert_called_once()
            mock_activate.assert_not_called()

            tinfo = engine.set_text("hello", window_title="记事本", control_name="输入框", silent=True)
            self.assertTrue(tinfo["silent"])
            vp.SetValue.assert_called_once_with("hello")
            ctrl.SetFocus.assert_not_called()
            mock_activate.assert_not_called()

            # Control without silent pattern must refuse instead of moving mouse in silent mode
            ctrl.GetInvokePattern.return_value = None
            ctrl.GetTogglePattern.return_value = None
            ctrl.GetSelectionItemPattern.return_value = None
            with self.assertRaises(RuntimeError):
                engine.click_control(window_title="记事本", control_name="发送", silent=True)

    def test_sensory_context_snapshot_and_structure_first_desktop_observe(self):
        db.create_pool(DataPoolCreate(
            name="stage1_客户线索表",
            mode="consume_once",
            fields=[DataFieldCreate(name="客户", field_key="uid", field_type="text")],
            initial_items=[{"uid": "u1"}],
        ))
        db.create_workflow(WorkflowCreate(
            name="stage1_每日线索巡检",
            description="检查客户线索表并回写",
            steps=[WorkflowStep(type="log_message", name="记录", params={"message": "hi"})],
        ))
        db.upsert_assistant_memory("default_leads_pool", "线索默认写入 stage1_客户线索表", kind="rule")

        provider = PythonSensoryMotor()
        fake_wins = [
            {"hwnd": 100, "title": "Runfold · 工作台", "process": "chrome.exe", "rect": {"width": 1200, "height": 800}, "foreground": True, "minimized": False},
            {"hwnd": 200, "title": "微信", "process": "WeChat.exe", "rect": {"width": 900, "height": 700}, "foreground": False, "minimized": False},
        ]
        with patch("app.core.sensory_motor.list_windows", return_value=fake_wins):
            snap = provider.capture_context_snapshot("看看客户线索表的巡检流程")
        text = snap.to_prompt_text()
        self.assertIn("微信", text)
        self.assertIn("stage1_每日线索巡检", text)
        self.assertIn("stage1_客户线索表", text)
        self.assertIn("default_leads_pool", text)

        # When UIA elements exist and include_screenshot=False, do not call screenshot encoder
        fake_controls = [
            {"name": "确定", "control_type": "ButtonControl", "automation_id": "ok", "class_name": "Button",
             "rect": {"left": 10, "top": 20, "right": 90, "bottom": 50, "width": 80, "height": 30}},
        ]
        with patch("app.core.sensory_motor.find_window", return_value=fake_wins[1]), \
             patch("app.core.sensory_motor.UIAEngine.snapshot_visible_controls", return_value=fake_controls), \
             patch("app.core.sensory_motor.capture_to_base64_jpeg") as mock_shot:
            obs = provider.observe_desktop(window_title="微信", include_screenshot=False)
        mock_shot.assert_not_called()
        self.assertFalse(obs["vision_attached"])
        self.assertEqual(len(obs["elements"]), 1)
        self.assertEqual(obs["elements"][0]["name"], "确定")

    def test_structure_first_agent_avoids_vision_and_escalates_on_demand(self):
        page = MagicMock(url="https://fixture.invalid/form")
        page.evaluate.return_value = True
        web = MagicMock()
        web._page = page
        web._ensure_page.return_value = page
        ai = MagicMock()
        ai.chat_with_tools.side_effect = [
            {"tool_calls": [{"id": "1", "name": "request_screenshot", "arguments": {"reason": "需要看按钮图标"}}], "usage": {"total_tokens": 10}},
            {"tool_calls": [{"id": "2", "name": "web_click", "arguments": {"element_id": 1}}], "usage": {"total_tokens": 15}},
            {"tool_calls": [{"id": "3", "name": "finish", "arguments": {"success": True, "summary": "已完成"}}], "usage": {"total_tokens": 8}},
        ]
        ctx = SimpleNamespace(
            web=web, vars={}, secrets={}, ai=ai, approval=MagicMock(),
            mouse=MagicMock(), input=MagicMock(), keyboard=MagicMock(),
            sleep=lambda s: None, _stop_checker=lambda: None,
        )
        f_struct = {"url": page.url, "title": "表单", "elements": [{"id": 1, "tag": "button", "text": "提交", "selector_hint": "#sub"}], "signature": "s1", "data_url": ""}
        f_vision = {**f_struct, "signature": "s2", "data_url": "data:image/jpeg;base64,AA=="}
        f_done = {**f_struct, "signature": "s3", "data_url": ""}
        with patch("app.core.ai_agent.observe_web_som", side_effect=[f_struct, f_vision, f_done]) as mock_obs:
            res = run_bounded_agent(
                ctx,
                goal="提交表单",
                scope="web",
                vision_mode="structure_first",
                use_skill_cache=False,
            )
        self.assertTrue(res["success"])
        self.assertEqual(res["structure_only_steps"], 2)
        self.assertEqual(res["vision_frames_used"], 1)
        self.assertEqual([c.kwargs["include_screenshot"] for c in mock_obs.call_args_list], [False, True, False])

    def test_action_line_buffer_and_streaming_agent_dispatch(self):
        buf = ActionLineBuffer()
        self.assertEqual(buf.feed('{"tool":"web_input","args":{"element_id":1,'), [])
        parsed = buf.feed('"text":"hi"}}\n{"tool":"web_click","args":{"element_id":2}}\n')
        self.assertEqual([p["name"] for p in parsed], ["web_input", "web_click"])

        # Simulate SSE stream delivering two consecutive actions in one turn, stopping cleanly on click
        sse_body = (
            b'data: {"choices":[{"index":0,"delta":{"content":"{\\"tool\\":\\"web_input\\",\\"args\\":{\\"element_id\\":1,\\"text\\":\\"test\\"}}\\n"},"finish_reason":null}]}\n\n'
            b'data: {"choices":[{"index":0,"delta":{"content":"{\\"tool\\":\\"web_click\\",\\"args\\":{\\"element_id\\":2}}\\n"},"finish_reason":"stop"}]}\n\n'
            b"data: [DONE]\n\n"
        )
        req = httpx.Request("POST", "https://model.invalid/v1/chat/completions")
        stream_resp = httpx.Response(200, request=req, headers={"content-type": "text/event-stream"}, content=sse_body)
        finish_resp = httpx.Response(200, request=req, json={"choices": [{"message": {"content": '{"tool":"finish","args":{"success":true,"summary":"streamed ok"}}'}, "finish_reason": "stop"}]})

        page = MagicMock(url="https://fixture.invalid/s")
        page.evaluate.return_value = True
        web = MagicMock()
        web._page = page
        web._ensure_page.return_value = page

        with patch("app.core.ai_bridge.db") as mock_db, \
             patch("app.core.chat_stream.httpx.Client") as mock_client_cls:
            cfg = mock_db.get_global_config.return_value
            cfg.ai_base_url = "https://model.invalid/v1"
            cfg.ai_api_key = "k"
            cfg.ai_model = cfg.ai_vision_model = cfg.ai_fast_model = "mock"

            mock_http = mock_client_cls.return_value
            mock_http.stream.side_effect = [
                type("Ctx", (), {"__enter__": lambda s: stream_resp, "__exit__": lambda *a: False})(),
                type("Ctx", (), {"__enter__": lambda s: finish_resp, "__exit__": lambda *a: False})(),
            ]
            events: list[dict] = []
            bridge = AIBridge(stream=ChatStream(events.append))
            ctx = SimpleNamespace(
                web=web, vars={}, secrets={}, ai=bridge, approval=MagicMock(),
                mouse=MagicMock(), input=MagicMock(), keyboard=MagicMock(),
                sleep=lambda s: None, _stop_checker=lambda: None,
            )
            frame1 = {
                "url": page.url, "title": "搜索", "signature": "sig1", "data_url": "",
                "elements": [{"id": 1, "tag": "input", "selector_hint": "#q"}, {"id": 2, "tag": "button", "text": "搜索", "selector_hint": "#go"}],
            }
            frame2 = {**frame1, "signature": "sig2"}
            with patch("app.core.ai_agent.observe_web_som", side_effect=[frame1, frame2]):
                res = run_bounded_agent(
                    ctx,
                    goal="搜索 test",
                    scope="web",
                    vision_mode="structure_first",
                    stream_actions=True,
                    use_skill_cache=False,
                )
        self.assertTrue(res["success"])
        self.assertEqual(res["summary"], "streamed ok")
        web.input_text.assert_called_once()
        web.click.assert_called_once()

    def test_fast_intent_router_and_memory_security(self):
        self.assertEqual(classify_route_heuristic("每天早上9点查订单并记录到多维表").lane, "build_asset")
        self.assertEqual(classify_route_heuristic("帮我打开顺丰查一下快递").lane, "immediate_action")
        self.assertEqual(classify_route_heuristic("为什么昨天那个流程报错了").lane, "converse_query")
        self.assertEqual(classify_route_heuristic("在后面追加等待2秒", has_bound_workflow=True).lane, "evolve_asset")

        bridge = AIBridge(base_url="http://127.0.0.1:11434/v1", model="main-model", fast_model="fast-model")
        fake_resp = {"choices": [{"message": {"content": json.dumps({
            "lane": "immediate_action",
            "perception_mode": "structure_first",
            "risk_tier": "ui_safe",
            "suggest_persist": False,
            "reason": "临时查询",
        })}}]}
        with patch("app.core.intent_router.AIBridge._post_chat", return_value=fake_resp):
            decision = route_intent("查一下当前页面", ContextSnapshot(), bridge=bridge)
        self.assertEqual(decision.source, "fast_llm")
        self.assertEqual(decision.lane, "immediate_action")

        kit = ArchitectToolkit(allow_mutations=True)
        bad_mem = kit.execute("save_memory", {"key": "api", "content": "my sk-secret-123"})
        self.assertFalse(bad_mem["ok"])
        ok_mem = kit.execute("save_memory", {"key": "confirm_send", "content": "发私信前必须先确认"})
        self.assertTrue(ok_mem["ok"])
        self.assertEqual(len(kit.saved_memories), 1)

    def test_execute_now_flywheel_and_ephemeral_runner_guards(self):
        kit = ArchitectToolkit(allow_mutations=True)
        bad_url = kit.execute("execute_now", {"goal": "打开本地文件", "url": "file:///C:/secret.txt"})
        self.assertFalse(bad_url["ok"])

        emitted: list[dict] = []
        kit.stream = ChatStream(emitted.append)
        fake_res = {
            "success": True,
            "summary": "已打开百度并搜索完成",
            "steps_used": 4,
            "tokens_used": 120,
            "cache_hit": False,
            "needs_review": False,
            "structure_only_steps": 3,
            "vision_frames_used": 1,
            "timings": {"observe_ms": 10.0, "model_ms": 80.0, "dispatch_ms": 20.0, "replay_ms": 0.0},
            "action_trace": [
                {"step": 1, "tool": "web_input", "args": {"element_id": 1}, "ok": True},
                {"step": 2, "tool": "web_click", "args": {"element_id": 2}, "ok": True},
                {"step": 3, "tool": "finish", "args": {"success": True}, "ok": True},
            ],
            "data": {},
        }
        with patch("app.core.ai_tools.runner.run_ephemeral_agent", return_value=fake_res):
            out = kit.execute("execute_now", {
                "goal": "打开百度搜索 Runfold",
                "url": "https://www.baidu.com",
                "suggest_name": "百度搜Runfold",
            })
        self.assertTrue(out["ok"])
        self.assertTrue(out["has_persist_suggestion"])
        self.assertIsNotNone(kit.execution_result)
        self.assertIsNotNone(kit.persist_suggestion)
        self.assertEqual(kit.persist_suggestion["name"], "百度搜Runfold")
        self.assertGreaterEqual(len(kit.persist_suggestion["steps"]), 2)

        # Verify runner desktop exclusivity guard during ephemeral runs
        r = WorkflowRunner()
        r._desktop_run_id = "run_busy"
        with self.assertRaises(RuntimeError):
            r.run_ephemeral_agent(goal="桌面操作", scope="desktop")


if __name__ == "__main__":
    unittest.main()
