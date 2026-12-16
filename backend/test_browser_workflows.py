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

    def test_resolve_target_prefers_visible_candidate_over_hidden_primary(self):
        import time as _time
        w = WebSession(stealth_level="off")
        hidden_loc = Mock()
        hidden_loc.count.return_value = 1
        hidden_loc.evaluate_all.return_value = -1  # all matches hidden

        visible_node = Mock()
        visible_loc = Mock()
        visible_loc.count.return_value = 2
        visible_loc.evaluate_all.return_value = 1
        visible_loc.nth.return_value = visible_node

        page = Mock()
        page.frames = []
        page.main_frame = Mock()
        page.locator.side_effect = lambda q: hidden_loc if q == "#hidden-btn" else visible_loc

        target, _scope, cnt, used = w._resolve_target(
            page, ["#hidden-btn", ".visible-btn"], deadline=_time.monotonic() + 0.5
        )
        self.assertIs(target, visible_node)
        self.assertEqual(cnt, 2)
        self.assertEqual(used, ".visible-btn")

    def test_goto_connection_closed_gives_actionable_diagnosis(self):
        w = WebSession(stealth_level="off")
        w._context = Mock()
        w._page = Mock(url="about:blank")
        w._page.is_closed.return_value = False
        w._page.goto.side_effect = RuntimeError("Page.goto: net::ERR_CONNECTION_CLOSED at https://www.douyin.com/")
        with self.assertRaises(RuntimeError) as ctx:
            w.goto("https://www.douyin.com/")
        self.assertIn("网页连接被关闭或重置", str(ctx.exception))

    def test_settle_after_action_waits_on_same_tab_url_or_xhr(self):
        w = WebSession(stealth_level="off")
        w._context = Mock(pages=[Mock()])
        page = Mock()
        page.url = "https://example.com/search?q=1"
        with patch.object(w, "wait_for_settled") as settle:
            w._settle_after_action(page, "https://example.com/", 1, 0, 0, 3000)
            settle.assert_called_once()

    def test_click_nth_supports_xpath_inner_and_verified_click(self):
        w = WebSession(stealth_level="off", human_level="off")
        w._context = Mock(pages=[Mock()])
        page = Mock(url="https://example.com/list")
        page.is_closed.return_value = False
        w._page = page

        inner_node = Mock()
        inner_loc = Mock()
        inner_loc.count.return_value = 1
        inner_loc.evaluate_all.return_value = 0
        inner_loc.nth.return_value = inner_node

        item_loc = Mock()
        item_loc.locator.return_value = inner_loc
        all_loc = Mock()
        all_loc.nth.return_value = item_loc
        page.locator.return_value = all_loc

        with patch.object(w, "_click_verified_locator", return_value="click") as cv:
            res = w.click_nth(".card", 0, inner="//button[1]")
            item_loc.locator.assert_called_once_with("xpath=//button[1]")
            cv.assert_called_once()
            self.assertTrue(res["inner"])

    def test_extract_within_current_card_uses_parent_uid(self):
        w = WebSession(stealth_level="off", human_level="off")
        page = Mock(url="https://cn.bing.com/search?q=test")
        page.is_closed.return_value = False
        page.frames = []
        page.main_frame = Mock()
        w._page = page

        uid_card = Mock()
        uid_card.count.return_value = 1
        uid_card.first = uid_card
        child_loc = Mock()
        child_loc.count.return_value = 1
        child_loc.evaluate_all.return_value = 0
        child_node = Mock()
        child_node.inner_text.return_value = "结果标题"
        child_loc.nth.return_value = child_node
        uid_card.locator.return_value = child_loc
        page.locator.return_value = uid_card

        val = w.extract("h2 a", parent_selector="li.b_algo", parent_index=2, parent_uid="af1_2")
        page.locator.assert_called_with('[data-af-uid="af1_2"]')
        uid_card.locator.assert_called_with("h2 a")
        self.assertEqual(val, "结果标题")

    def test_all_blueprints_are_valid_diagnostic_ready_and_compilable(self):
        import ast
        from app.api.blueprints import STANDARD_BLUEPRINTS, install_all_blueprints

        installed = install_all_blueprints()
        self.assertGreaterEqual(installed["count"], len(STANDARD_BLUEPRINTS))
        for item in installed["installed"]:
            wf_dict = item["workflow"]
            wf = WorkflowCreate(
                name=wf_dict["name"],
                description=wf_dict["description"],
                category=wf_dict["category"],
                tags=wf_dict["tags"],
                mode=wf_dict["mode"],
                steps=[WorkflowStep(**s) for s in wf_dict["steps"]],
                script_code=wf_dict["script_code"],
                variables=wf_dict["variables"],
                settings=wf_dict["settings"],
            )
            diag = diagnostics.diagnose_workflow(wf, wf_dict["id"])
            if wf.name.startswith("案例08"):
                unexpected = [i for i in diag["issues"] if i["severity"] == "error" and i["code"] != "FILE_SEARCH_MISSING"]
                self.assertEqual(unexpected, [], f"{wf.name}: {unexpected}")
            else:
                self.assertEqual(diag["summary"]["errors"], 0, f"{wf.name}: {diag['issues']}")
            if wf.mode == "steps":
                py_code = steps_to_python(wf.steps)
                ast.parse(py_code)
            else:
                ast.parse(wf.script_code)
