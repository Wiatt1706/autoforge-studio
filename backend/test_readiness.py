"""Replay with a virtual clock, synthetic frames and no real input or network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, Mock, patch

import cv2
import numpy as np

from app.core.code_sync import python_to_steps, steps_to_python
from app.core.readiness import poll_until, wait_for_patch, wait_for_screen
from app.core.runner import StopRequestedError, WorkflowRunner
from app.core.script_sdk import ExecutionContext
from app.core.vision_engine import VisionEngine, read_template
from app.core.web_engine import WebAccessRestricted, WebSession
from app.core.window_engine import UIAEngine
from app.models import WorkflowSettings, WorkflowStep


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.enterContext(patch("time.perf_counter", lambda: self.now))
        self.enterContext(patch("app.core.step_executor.is_remote_desktop_foreground", return_value=False))
        self.enterContext(patch("app.core.step_executor.get_cursor_pos", return_value=(0, 0)))
        self.ctx = ExecutionContext("test", {}, {}, Mock(), Mock(), Mock(), WebSession(), Mock(), Mock(), Mock())
        self.ctx.sleep = Mock(side_effect=self.sleep)
        self.runner = WorkflowRunner()
        self.settings = WorkflowSettings(default_delay_ms=0)
        self.log = Mock()

    def sleep(self, seconds):
        self.now += seconds

    def execute(self, *steps):
        self.runner._run_steps_list(list(steps), self.ctx, self.settings, None, self.log)

    def smart(self, target=None, **options):
        wait = WorkflowStep(type="wait", params={"ms": 30000, "smart_wait": True,
                                                "min_ms": 0, "max_wait_ms": 500, **options})
        return self.runner._execute_step_core(wait, self.ctx, self.settings, None, 0, next_step=target)

    def grid(self, **params):
        return WorkflowStep(type="loop_list", params={
            "source_mode": "grid_step", "start_x": 100, "start_y": 100,
            "step_x": 80, "step_y": 0, "count": 3, "dedupe": False,
            "max_items": 8, "auto_scroll": False, "after_click_wait_ms": 0, **params,
        })

    def test_poll_is_bounded_and_interruptible(self):
        probe = Mock(return_value=False)
        self.assertIsNone(poll_until(self.ctx, 0.13, probe))
        self.assertAlmostEqual(self.now, 0.13)
        self.assertEqual(probe.call_count, 2)
        self.ctx._stop_checker.side_effect = StopRequestedError()
        with self.assertRaises(StopRequestedError):
            poll_until(self.ctx, 1, probe)
        self.assertEqual(probe.call_count, 2)

    @patch("app.core.step_executor.find_window")
    def test_closed_window_and_templated_title(self, find):
        self.ctx.vars["dialog"] = "加载中"
        find.side_effect = [{"title": "加载中"}, None]
        target = WorkflowStep(type="window_wait", params={"state": "close", "title_pattern": "{{dialog}}"})
        self.assertEqual(self.smart(target)["reason"], "window_closed")
        self.assertLess(self.now, 0.1)
        self.assertEqual(find.call_args.kwargs["title_pattern"], "加载中")

    @patch("app.core.step_executor.find_window", return_value=None)
    def test_timeout_cannot_be_extended_by_recorded_pause(self, _find):
        with self.assertRaises(TimeoutError):
            self.smart(WorkflowStep(type="window_activate", params={"title_pattern": "missing"}))
        self.assertAlmostEqual(self.now, 0.5)
        self.assertFalse(any(c.args[1] == "success" for c in self.log.call_args_list))

    def test_marker_has_priority_over_a_builtin_lookup(self):
        self.ctx.vision.scan_ocr.side_effect = [[], [{"text": "订单已完成"}]]
        target = WorkflowStep(type="uia_click")
        region = {"left": 10, "top": 20, "width": 80, "height": 20}
        self.assertEqual(self.smart(target, ready_text="已完成", ready_region=region)["reason"], "text_visible")
        self.ctx.vision.scan_ocr.assert_called_with(region=region)
        self.assertEqual(self.now, 0.2)
        self.assertEqual(self.smart(target)["reason"], "next_step_wait")
        self.assertEqual(self.now, 0.2)

    @patch("app.core.step_executor.find_window")
    def test_matching_text_must_be_in_requested_foreground_window(self, find):
        region = dict(left=200, top=60, width=400, height=100)
        vm = dict(rect=dict(left=250, top=10, width=700, height=600), foreground=True)
        find.side_effect = [None, dict(vm, foreground=False), vm, vm]
        self.ctx.vision.scan_ocr.side_effect = [[{"text": "未处理完成"}], [{"text": "处理完成"}]]
        result = self.smart(ready_window_title="虚拟机", ready_text="处理完成", ready_exact=True,
                            ready_region=region, max_wait_ms=3000)
        self.assertEqual(result["reason"], "text_visible")
        self.assertEqual(find.call_count, 4)
        self.ctx.vision.scan_ocr.assert_called_with(region=dict(left=250, top=60, width=350, height=100))

    def test_marker_timeout_prevents_following_input(self):
        self.ctx.vision.scan_ocr.return_value = [{"text": "加载中"}]
        wait = WorkflowStep(type="wait", params={"smart_wait": True, "ready_text": "已完成", "max_wait_ms": 500})
        with self.assertRaises(TimeoutError):
            self.execute(wait, WorkflowStep(type="key_press"))
        self.ctx._input_engine.key_press.assert_not_called()

    @patch("app.core.readiness.mss.mss")
    def test_blank_and_unrelated_static_frames_do_not_satisfy_a_patch(self, mss):
        capture = mss.return_value.__enter__.return_value
        capture.grab.return_value = np.full((56, 72, 4), 220, dtype=np.uint8)
        path = Path(self.enterContext(TemporaryDirectory())) / "录制.png"
        template = np.zeros((40, 56, 3), dtype=np.uint8)
        cv2.imencode(".png", template)[1].tofile(str(path))
        with self.assertRaises(TimeoutError):
            wait_for_patch(self.ctx, path, lambda: (300, 100), 0.5)
        template[10:30, 10:30] = 255
        cv2.imencode(".png", template)[1].tofile(str(path))
        cached = read_template(path)
        self.assertIs(cached, read_template(path))
        self.assertEqual(int(cached.max()), 255)
        target = WorkflowStep(type="mouse_click", params={"x": 300, "y": 100, "ready_patch": str(path)})
        with self.assertRaises(TimeoutError):
            self.execute(target)
        self.ctx._input_engine.click.assert_not_called()
        capture.grab.return_value[8:48, 8:64, :3] = template
        self.execute(target)
        self.ctx._input_engine.click.assert_called_once()

    @patch("app.core.readiness.mss.mss")
    def test_screen_requires_nonblank_stable_frames(self, mss):
        capture = mss.return_value.__enter__.return_value
        capture.monitors = [{}]
        frame = np.zeros((144, 240, 4), dtype=np.uint8)
        capture.grab.return_value = frame
        with self.assertRaises(TimeoutError):
            wait_for_screen(self.ctx, 0.7, 0, False)
        frame[:, :120] = 255
        wait_for_screen(self.ctx, 3.0, 1.6, False)
        self.assertGreaterEqual(self.now, 1.6)
        self.assertLess(self.now, 1.8)

    def test_grid_visits_each_slot_once_and_respects_zero_delay(self):
        self.execute(self.grid())
        self.assertEqual(self.ctx._input_engine.click.call_args_list,
                         [call(100, 100), call(180, 100), call(260, 100)])
        self.assertNotIn(call(0.6), self.ctx.sleep.call_args_list)

    def test_desktop_loop_control_counts_current_item_and_restores_outer_scope(self):
        self.ctx.vars.update(card_index=12, loop_index=11)
        for action, expected in (("continue", 3), ("break", 1)):
            with self.subTest(action=action):
                grid = self.grid()
                grid.children = [
                    WorkflowStep(type="loop_control", params={"action": action}),
                    WorkflowStep(type="key_press", params={"key": "enter"}),
                ]
                result = self.runner._execute_step_core(grid, self.ctx, self.settings, None, 0)
                self.assertEqual(result, dict(processed=expected, skipped_duplicates=0,
                                              failed_items=0, filtered_out=0, source_mode="grid_step"))
                self.assertEqual(self.ctx.vars, dict(card_index=12, loop_index=11))
                self.assertFalse(self.ctx._card_stack)
                self.ctx._input_engine.key_press.assert_not_called()

    def test_list_readiness_survives_code_export_and_import(self):
        grid = self.grid(after_click_mode="smart", ready_text="第{{card_index}}项", max_wait_ms=3500,
                         initial_wait_sec=1.5, scroll_wait_ms=600, max_items=0)
        ok, parsed, error, _ = python_to_steps(steps_to_python([grid]), [])
        self.assertTrue(ok, error)
        for key in grid.params:
            self.assertEqual(parsed[0].params[key], grid.params[key], key)

    @patch("app.core.vision_engine.capture_screen")
    def test_unchanged_card_pixels_reuse_ocr_and_changed_rows_refresh(self, capture):
        band = np.zeros((80, 420, 3), dtype=np.uint8)
        capture.return_value = band, 0, 0
        vision = VisionEngine(input_engine=Mock())
        with patch.object(vision, "_recognize", side_effect=[[{"text": "订单 A"}], [{"text": "订单 B"}]]) as ocr:
            for _ in range(10):
                self.assertEqual(vision.card_fingerprint(220, 190)[0], "订单 A")
            band[1, 1] = 255
            self.assertEqual(vision.card_fingerprint(220, 190)[0], "订单 B")
            self.assertEqual(ocr.call_count, 2)

    def test_uia_list_waits_when_returning_from_detail_and_avoids_double_wait(self):
        row = dict(cx=100, cy=100, rect={}, text="甲", fingerprint="甲")
        other = dict(row, cy=200, text="乙", fingerprint="乙")
        self.ctx.uia.find_list_items.side_effect = [[], [row], [], [row, other]]
        loop = WorkflowStep(type="loop_list", params=dict(
            source_mode="uia_items", max_items=2, after_click_mode="smart", auto_scroll=False,
        ), children=[WorkflowStep(type="wait", params={"ms": 10, "smart_wait": False})])
        self.execute(loop)
        self.assertEqual(self.ctx._input_engine.click.call_args_list, [call(100, 100), call(100, 200)])
        self.assertEqual(self.ctx.uia.find_list_items.call_count, 4)
        self.assertEqual(self.ctx.sleep.call_args_list.count(call(0.01)), 2)
        self.assertLess(self.now, 0.6)

    def test_missing_text_variable_does_not_fall_back_to_automatic_wait(self):
        with self.assertRaisesRegex(ValueError, "就绪文字"):
            self.smart(WorkflowStep(type="uia_click"), ready_text="{{missing}}")

    def test_action_limit_is_shared_across_retries_and_iterations(self):
        self.settings.web_action_limit = 2
        self.ctx.http = Mock()
        self.ctx.http.request.side_effect = [TimeoutError(), {"status": 200, "data": {}}]
        attempt = WorkflowStep(type="http_request", retry_count=3, on_error="continue")
        with self.assertRaisesRegex(WebAccessRestricted, "上限"):
            self.execute(WorkflowStep(type="loop", params={"times": 4}, children=[attempt],
                                      retry_count=2, on_error="continue"), WorkflowStep(type="key_press"))
        self.assertEqual(self.ctx.http.request.call_count, 2)
        self.ctx._input_engine.key_press.assert_not_called()

    def test_child_inherits_stricter_web_settings(self):
        parent = WorkflowSettings(web_action_limit=3, web_action_interval_ms=1000, web_stop_text="暂停服务")
        child = WorkflowSettings(web_action_limit=5, web_action_interval_ms=500, web_stop_text="需要验证")
        effective = child.with_parent_web_limits(parent)
        self.assertEqual(effective.web_action_interval_ms, 1000)
        self.assertEqual(effective.web_action_limit, 3)
        self.assertEqual(effective.web_stop_text.splitlines(), ["暂停服务", "需要验证"])
        self.assertEqual(parent.with_parent_web_limits(WorkflowSettings()).web_action_limit, 3)
        self.assertEqual(WorkflowSettings().with_parent_web_limits(child).web_action_limit, 5)

    def test_stop_text_on_successful_page_blocks_later_steps_and_retries(self):
        self.settings.web_stop_text = "  需要验证  \n\n访问受限"
        page = self.ctx.web._page = Mock()
        page.is_closed.return_value = False
        page.goto.return_value.status = 200
        page.evaluate.side_effect = lambda *args: 2 if page.goto.called else -1
        goto = WorkflowStep(type="web_goto", params={"url": "example.test"}, retry_count=2)
        with self.assertRaisesRegex(WebAccessRestricted, "第 3 条"):
            self.execute(WorkflowStep(type="loop", params={"times": 2}, children=[goto],
                                      on_error="continue"), WorkflowStep(type="key_press"))
        self.assertEqual(page.evaluate.call_args.args[-1], ["需要验证", "", "访问受限"])
        page.goto.assert_called_once()
        self.ctx._input_engine.key_press.assert_not_called()

    def test_stop_text_checked_before_acting_on_late_tab(self):
        web = self.ctx.web
        old = web._page = Mock()
        old.is_closed.return_value = False
        old.evaluate.return_value = -1
        web.wait_for_action_slot(0, self.ctx.sleep, stop_text="请完成验证")
        popup = Mock()
        popup.is_closed.return_value = False
        popup.evaluate.return_value = 0
        web._page_events.append(popup)
        with self.assertRaisesRegex(WebAccessRestricted, "停止提示词"):
            web.press_key("Enter")
        popup.keyboard.press.assert_not_called()

    def test_http_refusal_skips_retries(self):
        self.ctx.http = Mock()
        self.ctx.http.request.return_value = {"status": 403, "data": {}}
        with self.assertRaisesRegex(WebAccessRestricted, "403"):
            self.execute(WorkflowStep(type="http_request", on_error="continue", retry_count=2))
        self.ctx.http.request.assert_called_once()

    def test_web_action_interval_counts_elapsed_time_across_loop_iterations(self):
        self.settings.web_action_interval_ms = 1000
        self.ctx.http = Mock()
        starts = []

        def request(**kwargs):
            starts.append(self.now)
            self.sleep(0.4 if len(starts) == 1 else 1.5)
            return {"status": 200, "data": {}}

        self.ctx.http.request.side_effect = request
        with patch("app.core.web_engine.time.monotonic", lambda: self.now):
            self.execute(WorkflowStep(type="loop", params={"times": 3},
                                      children=[WorkflowStep(type="http_request")]))
        self.assertEqual(starts, [0, 1, 2.5])
        self.ctx.sleep.assert_called_once_with(0.6)

    def test_failed_grid_items_count_toward_cap_and_skip_children(self):
        grid = self.grid(after_click_mode="smart", ready_text="详情", max_wait_ms=500, max_items=2)
        grid.children = [WorkflowStep(type="key_press")]
        self.ctx.vision.scan_ocr.return_value = []
        result = self.runner._execute_step_core(grid, self.ctx, self.settings, None, 0)
        self.assertEqual(result["failed_items"], 2)
        self.assertEqual(self.ctx._input_engine.click.call_count, 2)
        self.ctx._input_engine.key_press.assert_not_called()
        self.assertIsNone(self.ctx.current_card)

    @patch("app.core.vision_engine.VisionEngine.capture_region_thumb")
    def test_delayed_scroll_observes_movement_then_two_quiet_samples(self, thumb):
        first = np.zeros((64, 96), dtype=np.uint8)
        second = np.full_like(first, 80)
        thumb.side_effect = [first, first, first, second, second, second]
        self.execute(self.grid(auto_scroll=True, count=1, max_items=2))
        self.assertEqual(thumb.call_count, 6)
        self.ctx._input_engine.scroll.assert_called_once()
        self.assertEqual(self.ctx._input_engine.click.call_count, 2)

    @patch("app.core.vision_engine.VisionEngine.capture_region_thumb")
    def test_continuous_scroll_does_not_click_moving_list(self, thumb):
        thumb.side_effect = [np.full((64, 96), val, dtype=np.uint8) for val in range(0, 255, 20)]
        with self.assertRaises(TimeoutError):
            self.execute(self.grid(auto_scroll=True, count=1, max_items=2, scroll_wait_ms=300))
        self.ctx._input_engine.click.assert_called_once()

    def test_restriction_received_while_focusing_blocks_input(self):
        web = self.ctx.web
        page = web._page = Mock(url="https://example.test")
        page.is_closed.return_value = False
        loc = Mock()
        response = Mock(status=429, url="https://example.test/api")
        response.request.frame = page.main_frame
        response.request.resource_type = "xhr"
        loc.click.side_effect = lambda **kw: web._observe_response(response)
        web.human_level = "off"
        with patch.object(web, "_resolve_target", return_value=(loc, "", 1, "#name")):
            with self.assertRaises(WebAccessRestricted):
                web.input_text("#name", "value", press_enter=True)
        loc.fill.assert_not_called()
        page.keyboard.press.assert_not_called()

    def test_list_marker_binds_current_item_and_skips_disabled_children(self):
        grid = self.grid(after_click_mode="smart", ready_text="第{{card_index}}项", max_items=2)
        grid.children = [WorkflowStep(type="wait", enabled=False), WorkflowStep(type="key_press")]
        self.ctx.vision.scan_ocr.side_effect = [[{"text": "第1项"}], [{"text": "第1项"}], [{"text": "第2项"}]]
        self.execute(grid)
        self.assertEqual(self.ctx.vision.scan_ocr.call_count, 3)
        self.assertEqual(self.ctx._input_engine.key_press.call_count, 2)

    def test_uia_waits_for_requested_index_to_be_enabled(self):
        auto = Mock()
        rect = Mock(left=0, top=0, right=10, bottom=10)
        disabled = Mock(IsEnabled=False, IsOffscreen=False, BoundingRectangle=rect)
        enabled = Mock(IsEnabled=True, IsOffscreen=False, BoundingRectangle=rect)
        other = Mock(IsEnabled=True, IsOffscreen=False, BoundingRectangle=rect)
        auto.GetRootControl.return_value.GetChildren.side_effect = [[disabled, other], [enabled, other]]
        with patch("time.sleep", side_effect=self.sleep):
            result = UIAEngine()._find_control_in_thread(auto, actionable=True)
        self.assertIs(result, enabled)
        self.assertGreater(self.now, 0)

    def test_restriction_stops_nested_loops_despite_retry_and_continue(self):
        page = self.ctx.web._page = Mock()
        page.is_closed.return_value = False
        page.goto.return_value.status = 429
        goto = WorkflowStep(type="web_goto", params={"url": "example.test"}, on_error="continue", retry_count=3)
        loop = WorkflowStep(type="loop", params={"times": 4}, children=[goto], retry_count=2, on_error="continue")
        with self.assertRaisesRegex(WebAccessRestricted, "429"):
            self.execute(loop, WorkflowStep(type="key_press"))
        page.goto.assert_called_once()
        self.ctx._input_engine.key_press.assert_not_called()

    def test_only_active_main_frame_and_same_origin_api_block(self):
        web = self.ctx.web
        web._page = Mock(url="https://example.test/list")
        response = Mock(status=403, url="https://example.test/api")
        response.request.resource_type = "document"
        web._observe_response(response)  # different tab
        response.request.frame = web._page.main_frame
        response.request.resource_type = "image"
        web._observe_response(response)
        response.request.resource_type = "fetch"
        response.url = "https://other.test/api"
        web._observe_response(response)
        web.check_access()
        response.url = "https://example.test/api"
        web._observe_response(response)
        with self.assertRaisesRegex(WebAccessRestricted, "403"):
            web._ensure_page()
