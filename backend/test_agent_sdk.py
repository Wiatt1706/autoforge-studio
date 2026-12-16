"""AI node round trips and SDK wiring without live input, screenshots or network."""
import json
import unittest
from contextlib import ExitStack
from itertools import product
from unittest.mock import Mock, create_autospec, patch

from app.core.ai_bridge import AIBridge
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.input_engine import InputEngine
from app.core.run_context import AgentStepError, StopRequestedError
from app.core.runner import ActiveRunHandle, WorkflowRunner
from app.core.script_sdk import ExecutionContext
from app.models import WorkflowSettings, WorkflowStep


def make_context(run_id="test", stop_checker=None, reserve_web_action=None):
    with patch("app.core.ai_bridge.db"):
        bridge = AIBridge("http://localhost", "test", "text", "vision")
    engine = create_autospec(InputEngine, instance=True)
    return ExecutionContext(
        run_id, {}, {}, engine, Mock(), Mock(), Mock(), bridge, Mock(), stop_checker or Mock(),
        workflow_id="workflow", workflow_name="测试流程", reserve_web_action=reserve_web_action,
    )


class AgentSdkTests(unittest.TestCase):
    def test_visual_python_sdk_round_trip(self):
        ctx = make_context()
        for pool, cache in product((False, True), repeat=2):
            params = dict(
                goal="查找 {{name}}", success_criteria="显示结果", scope="web",
                max_steps=7, stagnation_limit=5, model="test", window_title="测试窗口",
                allow_human_fallback=False, allow_pool_access=pool, use_skill_cache=cache,
                fail_if_unsuccessful=False, save_to="result",
            )
            with self.subTest(pool=pool, cache=cache):
                source = steps_to_python([WorkflowStep(type="ai_agent", name="测试", params=params)])
                ok, parsed, error, _ = python_to_steps(source)
                self.assertTrue(ok, error)
                self.assertEqual(parsed[0].params, params)
                with patch("app.core.ai_agent.run_bounded_agent", return_value={"success": False}) as run:
                    exec(source, {"ctx": ctx})
                self.assertEqual(ctx.vars["result"], {"success": False})
                self.assertIs(run.call_args.kwargs["allow_pool_access"], pool)
                self.assertIs(run.call_args.kwargs["use_skill_cache"], cache)

    def test_legacy_defaults_and_dynamic_options(self):
        ctx = make_context()
        _, steps, _, _ = python_to_steps("ctx.ai.agent('测试')")
        with patch("app.core.ai_agent.run_bounded_agent", return_value={"success": False}) as run:
            self.assertFalse(ctx.ai.agent("测试")["success"])
            for name in ("allow_pool_access", "use_skill_cache"):
                self.assertIs(steps[0].params[name], True)
                self.assertIs(run.call_args.kwargs[name], True)
            with self.assertRaises(AgentStepError):
                exec(steps_to_python(steps), {"ctx": ctx})
        _, dynamic, _, _ = python_to_steps("ctx.ai.agent('测试', **options)")
        self.assertEqual(dynamic[0].type, "python_script")
        self.assertIn("**options", dynamic[0].params["code"])

    def test_disabled_agent_retains_permissions_on_standalone_import(self):
        step = WorkflowStep(type="ai_agent", enabled=False, params={
            "goal": "测试", "save_to": "reply", "allow_pool_access": False, "use_skill_cache": False,
        })
        ok, steps, error, _ = python_to_steps(steps_to_python([step]))
        self.assertTrue(ok, error)
        self.assertEqual(len(steps), 1)
        self.assertFalse(steps[0].enabled)
        self.assertEqual(steps[0].type, "ai_agent")
        self.assertEqual(steps[0].params["save_to"], "reply")
        self.assertFalse(steps[0].params["allow_pool_access"])
        self.assertFalse(steps[0].params["use_skill_cache"])

    def test_desktop_agent_uses_bridge_and_input_facades(self):
        ctx = make_context()
        capture = dict(orig_width=800, orig_height=600, offset_x=6, offset_y=8, scale=.5,
                       data_url="data:image/jpeg;base64,AA==")

        def tool(name, **args):
            call = {"function": {"name": name, "arguments": json.dumps(args)}}
            return {"choices": [{"message": {"tool_calls": [call]}}]}

        responses = [
            tool("desktop_click", x=10, y=20, button="left", clicks=1),
            tool("desktop_type", text="你好", press_enter=False),
            tool("desktop_hotkey", keys="ctrl+a"),
            tool("finish", success=True, summary="完成"),
        ]
        with patch("app.core.ai_agent.capture_to_base64_jpeg", return_value=capture), \
                patch.object(AIBridge, "_post_chat", side_effect=responses) as post:
            result = ctx.ai.agent("测试", scope="desktop", max_steps=4, use_skill_cache=False,
                                  allow_pool_access=False, allow_human_fallback=False)
        self.assertTrue(result["success"])
        first_payload = post.call_args_list[0].args[0]
        self.assertEqual(first_payload["model"], "vision")
        names = {t["function"]["name"] for t in first_payload["tools"]}
        self.assertFalse(names.intersection({"pool_push", "pool_find", "ask_human"}))
        ctx._input_engine.click.assert_called_once_with(26, 48, button="left", clicks=1, jitter_px=0)
        self.assertEqual(ctx._input_engine.smart_input.call_args.kwargs["text"], "你好")
        ctx._input_engine.hotkey.assert_called_once_with("ctrl+a")


class AgentApprovalTests(unittest.TestCase):
    def setUp(self):
        self.runner = WorkflowRunner()
        self.handle = ActiveRunHandle("run", "workflow", "测试流程")
        self.handle.current_step_id = "ai"
        self.handle.current_step_name = "AI 节点"
        self.handle.step_states["ai"] = {"status": "running"}
        self.handle.human_guard = Mock()
        self.runner._active_runs["run"] = self.handle
        self.runner._desktop_run_id = "run"
        self.ctx = make_context("run", self.handle.check_stop)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("app.core.runner.runner", self.runner))
        stack.enter_context(patch("app.core.runner.broadcaster"))
        stack.enter_context(patch.object(self.runner, "_dispatch_next_locked"))
        self.request = stack.enter_context(patch("app.core.script_sdk.approval_manager.request_approval", autospec=True))

    def test_takeover_ticket_is_valid_only_while_waiting(self):
        release = Mock()
        release.side_effect = lambda: self.runner.release_remote(release)

        def respond(**params):
            self.assertEqual(params["step_id"], "ai")
            self.assertEqual(self.handle.paused_reason, "approval")
            self.assertEqual(self.handle.step_states["ai"]["status"], "waiting_approval")
            self.assertFalse(self.runner.resume_run("run"))
            params["on_created"]({"id": "ticket", "title": params["title"]})
            with self.assertRaises(RuntimeError):
                self.runner.claim_remote("run", "other", release, direct=False)
            self.runner.claim_remote("run", "ticket", release, direct=False)
            self.assertTrue(params["takeover_active"]())
            if isinstance(outcome, Exception):
                raise outcome
            return {"approved": outcome}

        self.request.side_effect = respond
        for outcome in (True, False, TimeoutError(), StopRequestedError()):
            with self.subTest(outcome=outcome):
                release.reset_mock()
                if isinstance(outcome, Exception):
                    with self.assertRaises(type(outcome)):
                        self.ctx.approval.request("请求接管", approval_type="remote_takeover")
                else:
                    response = self.ctx.approval.request("请求接管", approval_type="remote_takeover")
                    self.assertIs(response["approved"], outcome)
                self.assertEqual(self.handle.paused_reason, "")
                self.assertEqual(self.handle.step_states["ai"], {"status": "running"})
                self.assertIsNone(self.handle.approval_takeover)
                release.assert_called_once()
                self.assertFalse(self.runner.is_remote_connected_for("run"))
                with self.assertRaises(RuntimeError):
                    self.runner.claim_remote("run", "ticket", release, direct=False)

    def test_inactive_runs_and_ordinary_sdk_prompts_do_not_grant_takeover(self):
        make_context("other").approval.request("请求接管", approval_type="remote_takeover")
        self.assertIsNone(self.request.call_args.kwargs["on_created"])
        self.ctx.approval.request("确认", approval_type="confirm")
        self.assertIsNone(self.request.call_args.kwargs["on_created"])
        self.assertIsNone(self.request.call_args.kwargs["takeover_active"])

    def test_script_agent_preserves_web_budget_and_step_scope(self):
        reserve = Mock()
        ctx = make_context("run", reserve_web_action=reserve)
        with patch("app.core.ai_agent.run_bounded_agent", return_value={"success": True}) as run:
            ctx.ai.agent("查询页面", scope="web")
        self.assertEqual(run.call_args.kwargs["cache_namespace"], "sdk:workflow:ai")
        self.assertIs(run.call_args.kwargs["reserve_web_action"], reserve)

    def test_visual_step_respects_takeover_option_after_code_sync(self):
        self.request.return_value = {"approved": True, "text": "OK"}
        for allow in (False, True):
            step = WorkflowStep(type="human_approval", name="审批", params={
                "allow_takeover": allow, "save_to": "response", "capture_mode": "none",
            })
            _, parsed, _, _ = python_to_steps(steps_to_python([step]))
            self.runner._execute_step_core(parsed[0], self.ctx, WorkflowSettings(), self.handle, 0)
            self.assertIs(bool(self.request.call_args.kwargs["on_created"]), allow)
            self.assertEqual(self.ctx.vars["response"], "OK")
