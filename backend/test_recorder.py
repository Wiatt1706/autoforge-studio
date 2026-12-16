"""Recorder contract tests. No desktop hooks, input injection or screenshots."""
import unittest
from unittest.mock import Mock, patch

from app.core.recorder import ActionRecorder, keyboard, mouse, stitch_recording
from app.models import WorkflowStep


class RecorderTests(unittest.TestCase):
    def setUp(self):
        for name in ("mouse.Listener", "keyboard.Listener", "get_window_at_point",
                     "_read_focused_editable_uia", "ActionRecorder._schedule_post_click_focus_probe"):
            self.enterContext(patch("app.core.recorder." + name, return_value=None if "Listener" not in name else Mock()))
        self.enterContext(patch("app.core.hotkey_manager.hotkey_manager"))
        self.r = ActionRecorder()
        self.r.start(record_delays=False, capture_thumbnails=False, auto_window_activate=False)
        self.addCleanup(self.r.stop, discard=True)

    def test_pause_and_stop_preserve_tail(self):
        r = self.r
        for _ in range(20):
            r._hook_key_press(keyboard.Key.tab)
        r._hook_key_press(keyboard.Key.ctrl)
        self.assertEqual(r.pause()["step_count"], 20)
        self.assertTrue(r.pause()["was_paused"])
        r._hook_key_press(keyboard.Key.delete)
        r.resume()
        r._hook_key_press(keyboard.Key.enter)
        steps = r.stop()["steps"]
        self.assertEqual(len(steps), 21)
        self.assertEqual(steps[-1]["params"]["key"], "enter")

    def test_pool_binding_inside_nested_branches(self):
        self.r.insert_steps([{"type": "loop", "params": {"loop_mode": "data_pool",
                              "pool_name": "orders", "item_var": "order"}}], enter_branch="loop")
        self.r.insert_steps([{"type": "condition_if"}], enter_branch="else")
        self.assertEqual(self.r.active_pool_bindings(), {"orders": "order"})
        self.r.insert_steps([{"type": "loop_list"}], enter_branch="loop")
        self.assertEqual(self.r.active_pool_bindings(), {"orders": "loops.0.order"})

    def test_scope_and_wheel(self):
        r = self.r
        r._hook_scroll(1, 2, 0, 1)
        r.insert_steps([{"type": "loop"}], enter_branch="loop")
        r.insert_steps([{"type": "condition_if"}], enter_branch="else")
        for dx, dy in [(0, 1), (0, 2), (0, -1), (1, 0)]:
            r._hook_scroll(1, 2, dx, dy)
        r._hook_scroll(3, 4, 1, 0)
        r.set_scope(action="switch_branch")
        r._hook_key_press(keyboard.Key.tab)
        steps = r.stop()["steps"]
        self.assertEqual(steps[0]["params"]["clicks"], 1)
        cond = steps[1]["children"][0]
        self.assertEqual(cond["children"][0]["type"], "key_press")
        self.assertEqual([(s["params"]["clicks"], s["params"]["horizontal"])
                          for s in cond["else_children"]], [(3, False), (-1, False), (1, True), (1, True)])

    def test_explicit_wait_survives_undo_and_stop(self):
        r = self.r
        r.insert_steps([{"type": "wait", "params": {"ms": 500}}, {"type": "key_press"}])
        r.undo_last_step()
        r.insert_steps([{"type": "wait", "params": {"ms": 1500}}])
        self.assertEqual([s["params"]["ms"] for s in r.stop()["steps"]], [500, 1500])

    def test_gap_excludes_hold_and_uses_press_position(self):
        r = self.r
        r.insert_steps([{"type": "wait"}])
        r._record_delays = True
        r._last_event_time = 10
        r._handle_click(12, 100, 200, mouse.Button.left, True)
        r._handle_click(13, 103, 201, mouse.Button.left, False)
        _, gap, click = r.status()["steps"]
        self.assertEqual(gap["params"], {"ms": 2000, "smart_wait": False})
        self.assertEqual(click["params"]["hold_ms"], 1000)
        self.assertEqual(click["params"]["x"], 100)
        self.assertEqual(r.undo_last_step()["step_count"], 1)

    def test_atomic_insert_and_preview(self):
        r = self.r
        with self.assertRaises(ValueError):
            r.insert_steps([{"type": "wait"}, {}], live_vars_update={"bad": "sample"})
        self.assertEqual(r.status()["live_vars"], {})

        def fail(st):
            self.assertTrue(st["paused"])
            r._hook_key_press(keyboard.Key.enter)
            raise ValueError("preview failed")

        with self.assertRaises(ValueError):
            r.insert_with_preview([{"type": "text_input"}], fail)
        self.assertFalse(r.status()["paused"])
        r.pause()
        r.insert_with_preview([{"type": "wait"}], lambda _: None)
        self.assertTrue(r.status()["paused"])
        self.assertEqual(r.status()["step_count"], 1)
        self.assertNotIn("steps", r.status(compact=True))

    def test_shift_tab_and_inline_typing(self):
        r = self.r
        r._handle_key_press(10, keyboard.Key.shift)
        r._handle_key_press(11, keyboard.Key.tab)
        r._handle_key_release(12, keyboard.Key.shift)
        r._record_delays = True
        r._delay_mode = "inline"
        r._handle_key_press(14, keyboard.KeyCode.from_char("a"))
        hotkey, text = r.stop()["steps"]
        self.assertEqual(hotkey["params"]["keys"], "shift+tab")
        self.assertEqual(text["delay_before_ms"], 3000)

    def test_stale_mobile_feedback_cannot_enter_next_recording(self):
        r = self.r
        old_id = r.status()["session_id"]
        r.stop()
        r.start()
        with self.assertRaises(RuntimeError):
            r.insert_steps([{"type": "human_approval"}], expected_session=old_id)
        self.assertEqual(r.status()["step_count"], 0)

    def test_listener_start_failure_rolls_back(self):
        r = self.r
        r.stop()
        with patch.object(keyboard, "Listener") as listener:
            listener.return_value.start.side_effect = RuntimeError("listener failed")
            with self.assertRaises(RuntimeError):
                r.start()
            self.assertFalse(r.is_recording)
            self.assertIsNone(r._worker_thread)

    def test_failed_save_keeps_recording_for_retry(self):
        r = self.r
        results = []

        def finish(payload):
            results.append(payload["steps"])
            if len(results) == 1:
                raise IOError("disk unavailable")

        r.set_callbacks(on_finish=finish)
        r._hook_key_press(keyboard.Key.tab)
        with self.assertRaises(IOError):
            r.stop()
        self.assertTrue(r.status()["save_failed"])
        with self.assertRaises(RuntimeError):
            r.start()
        r.stop()
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(results[1]), 1)
        self.assertFalse(r.status()["recording"])

    def test_nested_anchor(self):
        anchor = WorkflowStep(type="wait")
        loop = WorkflowStep(type="loop", children=[WorkflowStep(type="condition_if", else_children=[anchor])])
        added = WorkflowStep(type="text_input")
        result = stitch_recording([loop], [added], anchor.id)
        self.assertEqual(result[0].children[0].else_children, [anchor, added])
        self.assertEqual(loop.children[0].else_children, [anchor])

    def test_relative_drag_scroll_and_browser_click_check_ready(self):
        r = self.r
        r._use_relative_coords = True
        r._capture_thumbnails = True
        win_chrome = {
            "hwnd": 101,
            "title": "Douyin - Google Chrome",
            "process": "chrome.exe",
            "class_name": "Chrome_WidgetWin_1",
            "rect": {"left": 100, "top": 50, "width": 1200, "height": 800},
        }
        with patch("app.core.recorder.get_window_at_point", return_value=win_chrome), \
             patch("app.core.recorder._capture_click_visuals", return_value=("thumb.png", "patch.png")):
            r._handle_click(10.0, 220, 150, mouse.Button.left, True)
            r._handle_click(10.1, 222, 151, mouse.Button.left, False)
            r._handle_click(11.0, 300, 200, mouse.Button.left, True)
            r._handle_click(11.2, 420, 260, mouse.Button.left, False)
            r._handle_scroll(12.0, 500, 300, 0, -2)

        click_step, drag_step, scroll_step = r.stop()["steps"]
        self.assertIs(click_step["params"]["check_ready"], False)
        self.assertEqual(click_step["params"]["ready_patch"], "patch.png")
        self.assertTrue(drag_step["params"]["relative_to_window"])
        self.assertEqual((drag_step["params"]["rel_x1"], drag_step["params"]["rel_y2"]), (200, 210))
        self.assertTrue(scroll_step["params"]["relative_to_window"])
        self.assertEqual((scroll_step["params"]["rel_x"], scroll_step["params"]["rel_y"]), (400, 250))


class ToolbarTests(unittest.TestCase):
    def test_step_drawer(self):
        self.check_drawers(switch_panels=False)

    def test_switching_drawers_cancels_pending_phone_request_without_resuming(self):
        self.check_drawers(switch_panels=True)

    def test_english_recorder_labels(self):
        self.check_drawers(switch_panels=False, english=True)

    def check_drawers(self, switch_panels, english=False):
        import gc
        import tkinter as tk
        from app.core import overlay_ui as ui
        from app.core.overlays import phone

        # Tcl objects must be collected on this thread before later tests start
        # worker threads that can trigger cyclic GC (Tcl_AsyncDelete crash).
        gc.disable()
        self.addCleanup(gc.enable)
        self.addCleanup(gc.collect)

        buttons, requests, dialogs = {}, [], []
        original = ui.CanvasPillButton
        make_root = tk.Tk
        make_dialog = tk.Toplevel
        def hidden(factory, *args, **kwargs):
            widget = factory(*args, **kwargs)
            widget.withdraw()
            if factory is make_root:
                def _cleanup_root(w=widget):
                    try:
                        if w.winfo_exists():
                            w.destroy()
                    except Exception:
                        pass
                self.addCleanup(_cleanup_root)
            if factory is make_dialog:
                dialogs.append(widget)
            return widget

        def button(*args, **kwargs):
            obj = original(*args, **kwargs)
            buttons[obj._state_cfg["text"]] = obj
            return obj

        def post(path, payload=None, **kwargs):
            requests.append(path)
            return dict(paused=True, was_paused=True, recent_steps=[{"name": "点击", "type": "mouse_click"}],
                        scope_stack=[{"branch": "loop"}])

        def check(root):
            expected_labels = (
                {"Steps", "Pause", "Variables", "Extract", "Loop", "Condition", "Phone"}
                if english
                else {"步骤", "暂停", "变量", "提取", "循环", "条件", "手机协助"}
            )
            self.assertTrue(expected_labels <= buttons.keys())
            if switch_panels:
                for label in ("提取", "循环", "条件", "变量", "手机协助"):
                    buttons[label].command()
                    root.update()
                    self.assertEqual(sum(d.winfo_exists() for d in dialogs), 1)
                # The mocked phone reply is queued on Tk. Switch before it arrives.
                buttons["发手机并等待回填"].command()
            buttons["Steps" if english else "步骤"].command()
            root.update()
            self.assertIn("跳过本轮", buttons)
            self.assertIn("提取结果", buttons)
            buttons["1 秒"].command()
            root.update()

        self.enterContext(patch.object(ui, "ENGLISH", english))
        self.enterContext(patch.object(ui, "_apply_google_light_glass"))
        self.enterContext(patch.object(ui, "ensure_dpi_aware"))
        self.enterContext(patch.object(ui, "CanvasPillButton", side_effect=button))
        self.enterContext(patch.object(phone, "CanvasPillButton", side_effect=button))
        self.enterContext(patch.object(ui._LocalHttp, "post_json", side_effect=post))
        self.enterContext(patch.object(ui._LocalHttp, "get_json", return_value={
            "recording": True, "paused": True, "scope_stack": [{"branch": "loop"}],
        }))
        self.enterContext(patch.object(tk.Tk, "mainloop", check))
        self.enterContext(patch.object(tk, "Tk", side_effect=lambda: hidden(make_root)))
        self.enterContext(patch.object(tk, "Toplevel", side_effect=lambda *args: hidden(make_dialog, *args)))
        self.enterContext(patch("threading.Thread.start", lambda thread: thread.run()))
        ui.main_recorder_pill_light("http://localhost")
        expected = ["pause"]
        if switch_panels:
            expected += ["live-approval", "cancel-live-approval"]
        self.assertEqual(requests, ["/api/tools/recorder/" + action for action in [*expected, "insert-step"]])
