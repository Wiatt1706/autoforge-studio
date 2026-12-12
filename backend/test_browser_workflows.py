import unittest
from unittest.mock import Mock, patch

from app.core import diagnostics
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.web_engine import WebSession
from app.core.workflow_planner import plan_workflow
from app.models import WorkflowCreate, WorkflowStep


class BrowserFlowTests(unittest.TestCase):
    def test_fullscreen_plan_and_round_trip(self):
        ask = Mock()
        first = plan_workflow("全屏打开 https://example.com", [], ask, home=True)
        ask.assert_not_called()
        self.assertEqual(first["steps"][0].params["window_state"], "fullscreen")
        steps = [WorkflowStep(type="web_connect", params={"window_state": "maximized"}), *first["steps"]]
        ok, result, error, _ = python_to_steps(steps_to_python(steps), [])
        self.assertTrue(ok, error)
        self.assertEqual([s.params["window_state"] for s in result], ["maximized", "fullscreen"])

    def test_run_suggestion_never_executes_or_accepts_a_model_id(self):
        ask = Mock(return_value={"run_name": "日报", "id": "fake"})
        self.assertEqual(plan_workflow("请帮我运行「日报」", [], ask, home=True), {"run_name": "日报"})
        ask.assert_not_called()
        self.assertEqual(plan_workflow("把日报跑一遍", [], ask, home=True), {"run_name": "日报"})
        with self.assertRaises(ValueError):
            plan_workflow("把日报跑一遍", [], ask)

    def test_same_session_reused_and_window_changes_are_idempotent(self):
        w = WebSession(stealth_level="off")
        w._context = Mock()
        w._page = Mock(url="about:blank")
        w._page.is_closed.return_value = False
        w._active_mode = "cdp"
        w._connection_key = ("cdp", w.default_cdp_url)
        session = w._context.new_cdp_session.return_value
        session.send.return_value = {"windowId": 1, "bounds": {"windowState": "fullscreen"}}
        w.connect(window_state="fullscreen")
        session.send.assert_called_once_with("Browser.getWindowForTarget")
        session.detach.assert_called_once()
        w.goto("example.com")
        w._page.goto.assert_called_once_with("https://example.com", wait_until="domcontentloaded", timeout=30000)
        w._context.close.assert_not_called()

    def test_external_close_event_processed_before_navigation(self):
        w = WebSession()
        old = w._page = Mock()
        old.is_closed.return_value = False
        old.wait_for_timeout.side_effect = lambda _: setattr(old.is_closed, "return_value", True)
        replacement = Mock()
        replacement.is_closed.return_value = False
        w._context = Mock(pages=[replacement])
        w.goto("example.com")
        old.goto.assert_not_called()
        replacement.goto.assert_called_once()

    def test_reopen_preserves_profile_and_mode(self):
        w = WebSession()
        w._page = Mock()
        w._page.is_closed.return_value = True
        w._context = Mock(pages=[])
        w._context.new_page.side_effect = RuntimeError("closed")
        w._connection = dict(mode="persistent", profile_name="alternate", window_state="fullscreen")
        with patch.object(w, "connect") as connect:
            w._ensure_page()
            connect.assert_called_once_with(**w._connection)

    def test_no_browser_side_effects_for_invalid_url_or_headless_window(self):
        w = WebSession(default_headless=True)
        with patch.object(w, "connect") as connect:
            with self.assertRaises(ValueError):
                w.goto("https://", window_state="fullscreen")
            connect.assert_not_called()
        w._set_window_state("fullscreen")

    @patch.object(diagnostics, "db")
    def test_branch_local_page_diagnostics(self, db):
        db.get_all_vars_and_secrets.return_value = ({}, {})
        db.list_workflows.return_value = db.list_pools.return_value = []
        goto = WorkflowStep(type="web_goto", params={"url": "example.com"})
        click = WorkflowStep(type="web_click", params={"selector": "#go"})
        wait = WorkflowStep(type="web_wait", params={"selector": "#go", "state": "hidden"})
        def codes(steps):
            wf = WorkflowCreate(name="demo", steps=steps)
            return [i["code"] for i in diagnostics.diagnose_workflow(wf)["issues"]]
        self.assertNotIn("CHECK_WEB_TARGET", codes([goto, click]))
        self.assertIn("HIDDEN_WEB_TARGET", codes([goto, wait, click]))
        branch = WorkflowStep(type="condition_if", children=[goto], else_children=[click])
        self.assertIn("CHECK_WEB_TARGET", codes([branch]))
