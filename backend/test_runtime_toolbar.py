import io
import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

from app.core import overlay_tools as tools, overlay_ui as ui
from app.core.overlay_tools import RuntimeHUDProcess
from app.core.runner import ActiveRunHandle, WorkflowRunner
from app.core.script_sdk import ExecutionContext
from app.models import WorkflowSettings, WorkflowStep


class PickerTests(unittest.TestCase):
    def test_crop_ignores_tiny_drags_and_maps_reverse_drag_to_virtual_screen(self):
        from app.core.overlays.pickers import bind_crop_drag, crop_result

        canvas, image, complete = Mock(), Mock(), Mock()
        origin, drag = (-800, 10), {}
        bind_crop_drag(canvas, image, origin, drag, (1, 2, 3), complete, badge_top=58)
        callbacks = dict(call.args for call in canvas.bind.call_args_list)
        for x, y in [(49, 69), (10, 20)]:
            complete.assert_not_called()
            callbacks["<ButtonPress-1>"](Mock(x=50, y=70))
            callbacks["<ButtonRelease-1>"](Mock(x=x, y=y))
        complete.assert_called_once_with()
        image.crop.return_value.size = (40, 50)
        result = crop_result(image, origin, drag, "")
        image.crop.assert_called_once_with((10, 20, 50, 70))
        self.assertEqual(result["region"], {"left": -790, "top": 30, "width": 40, "height": 50})

    def setUp(self):
        self.enterContext(patch.object(tools, "_prepare_window_for_pick", return_value=([17], 28, "窗口")))
        self.restore = self.enterContext(patch.object(tools, "_restore_after_pick"))
        self.launch = self.enterContext(patch.object(tools.subprocess, "Popen"))
        self.proc = self.launch.return_value
        self.proc.pid = 777
        self.proc.returncode = 0

    def test_picker_protocol(self):
        for fn, args, timeout in (
            (tools.run_pick_point_subprocess, ["pick_point"], 120),
            (tools.run_pick_control_subprocess, ["pick_control", "28", "窗口"], 120),
            (tools.run_pick_list_subprocess, ["pick_list", "28", "窗口"], 180),
            (tools.run_crop_region_subprocess, ["crop_region", "模板"], 120),
        ):
            with self.subTest(mode=args[0]):
                self.proc.communicate.return_value = ('log\n{"ok": true}\n\n', '')
                self.assertEqual(fn(save_name="模板") if args[0] == "crop_region" else fn(), {"ok": True})
                self.assertEqual(self.launch.call_args.args[0], tools._overlay_cmd(*args))
                self.proc.communicate.assert_called_with(timeout=timeout)
                self.restore.assert_called_with([17])
                self.assertNotIn(777, tools.get_active_overlay_pids())

    def test_cancel_and_failure_restore_the_studio(self):
        self.proc.communicate.return_value = ("", "")
        self.assertEqual(tools.run_pick_point_subprocess(), {"cancelled": True})
        self.proc.communicate.side_effect = tools.subprocess.TimeoutExpired("picker", 1)
        with self.assertRaises(tools.subprocess.TimeoutExpired):
            tools.run_pick_control_subprocess(timeout=1)
        self.assertNotIn(777, tools.get_active_overlay_pids())
        self.launch.side_effect = OSError()
        with self.assertRaises(OSError):
            tools.run_pick_list_subprocess()
        self.assertEqual(self.restore.call_count, 3)

    def test_picker_cli_creates_canvas_and_uses_virtual_screen_coordinates(self):
        from app.core.overlays import pickers

        screen = Mock()
        screen.getpixel.return_value = (1, 2, 255)
        self.enterContext(patch.object(pickers, "capture_virtual_screen", return_value=(screen, -800, 10, 1600, 900)))
        self.enterContext(patch.object(pickers, "ensure_dpi_aware"))
        self.enterContext(patch("tkinter.Tk"))
        self.enterContext(patch("tkinter.Canvas"))
        self.enterContext(patch("PIL.ImageEnhance.Brightness"))
        photo = self.enterContext(patch("PIL.ImageTk.PhotoImage"))
        self.enterContext(patch("app.core.window_engine.get_window_at_point", return_value=None))
        uia = self.enterContext(patch("app.core.window_engine.UIAEngine")).return_value
        uia.control_from_point.return_value = {}
        uia.snapshot_control_tree.return_value = [dict(parent=-1, index=0)]
        output = self.enterContext(patch("builtins.print"))

        def select(root, canvas, cancel, on_key=None):
            self.assertIs(canvas.background_image, photo.return_value)
            if mode in ("pick_point", "pick_control"):
                callbacks = dict(c.args for c in canvas.bind.call_args_list)
                callbacks["<Button-1>"](Mock(x=120, y=35))
            else:
                cancel()

        self.enterContext(patch.object(pickers, "_run_selection", side_effect=select))
        for mode in ("pick_point", "pick_control", "pick_list", "crop_region"):
            with self.subTest(mode=mode):
                tools.run_overlay_cli([mode, "28", "窗口"])
                result = json.loads(output.call_args.args[0])
                if mode in ("pick_point", "pick_control"):
                    self.assertEqual((result["x"], result["y"]), (-680, 45))
                    self.assertEqual(result.get("hex"), "#0102FF" if mode == "pick_point" else None)
                else:
                    self.assertEqual(result, {"cancelled": True})
        self.assertEqual(photo.call_count, 4)


class RuntimeToolbarTests(unittest.TestCase):
    def test_pipe_coalesces_updates_and_preserves_unicode_across_code_pages(self):
        tmp = self.enterContext(TemporaryDirectory())
        proc = MagicMock(pid=777)
        self.enterContext(patch("app.config.DATA_DIR", Path(tmp)))
        self.enterContext(patch("app.core.overlay_tools.subprocess.Popen", return_value=proc))
        self.enterContext(patch("app.core.overlay_tools.register_overlay_pid"))
        self.enterContext(patch("app.core.overlay_tools.unregister_overlay_pid"))
        with patch("threading.Thread.start"):
            hud = RuntimeHUDProcess("流程", "http://localhost", "id")
        stream = proc.stdin.__enter__.return_value
        stream.flush.side_effect = hud.close
        for i in range(500):
            hud.update(str(i))
        text = "第 3 步\n虚拟机 · 入口 🍵 / 日本語"
        hud.update(text, "3/7", context="第 5 轮")
        hud._write_updates(proc)
        stream.write.assert_called_once()
        wire = stream.write.call_args.args[0]
        self.assertTrue(wire.isascii())
        self.assertEqual(json.loads(wire.decode("gbk"))["step"], text)
        messages = list(ui._hud_messages(io.BytesIO(b"bad line\n" + wire + b"__CLOSE__\n" + wire)))
        self.assertEqual(len(messages), 1)
        self.assertEqual(ui._hud_text(messages[0]["step"]), text.replace("\n", " "))

    def test_display_text_does_not_rewrite_source_or_lose_unicode(self):
        title = "等待虚拟机就绪"
        self.assertEqual(ui._hud_text(title.encode().decode("latin1")), title)
        self.assertEqual(ui._hud_text("等待".encode().decode("gb18030")), "等待")
        self.assertEqual(ui._hud_text("读\u200b取\ufeff\x00\u202e\n甲🍵 日本語 e\u0301"), "读取 甲🍵 日本語 é")
        self.assertEqual(ui._hud_text("A\ud800B"), "AB")
        raw = json.dumps({"step": title}, ensure_ascii=False)
        for codec in ("utf-8-sig", "gbk"):
            self.assertEqual(list(ui._hud_messages([raw.encode(codec)])), [{"step": title}])

    @patch("app.core.runner.db")
    @patch("app.core.runner.broadcaster")
    def test_nested_entry_context_and_wait_hint_match_toolbar(self, *_):
        handle = ActiveRunHandle("run", "wf", "流程")
        handle.hud = Mock()
        ctx = ExecutionContext("run", {}, {}, Mock(), Mock(), Mock(), Mock(), Mock(), Mock(), Mock())
        ctx.sleep = Mock()
        wait = WorkflowStep(type="web_wait", name="网页\n就绪")
        group = WorkflowStep(type="step_group", name="订单查询", children=[wait])
        choice = WorkflowStep(type="random_choice", children=[group])
        WorkflowRunner()._run_steps_list([choice], ctx, WorkflowSettings(default_delay_ms=0), handle, Mock())
        state = handle.step_progress()
        self.assertTrue(state["waiting"])
        self.assertIn("入口 1 · 订单查询", state["step_context"])
        self.assertEqual(state["current_step_name"], "网页 就绪")
        self.assertEqual(state["step_hint"], handle.hud.update.call_args.kwargs["detail"])
        self.assertEqual(wait.name, "网页\n就绪")
        self.assertFalse(handle.entry_path)

    @patch("app.core.runner.db")
    @patch("app.core.runner.broadcaster")
    def test_nested_progress_and_action_guards(self, *_):
        runner = WorkflowRunner()
        handle = ActiveRunHandle("run", "workflow", "流程")
        handle.hud = Mock()
        runner._active_runs["run"] = handle
        ctx = ExecutionContext("run", {"loops": None}, {}, Mock(), Mock(), Mock(), Mock(), Mock(), Mock(), Mock())
        loop = WorkflowStep(type="loop", name="遍历", params={"loop_mode": "times", "times": 2},
                            children=[WorkflowStep(type="log_message", name="读取结果")])
        runner._run_steps_list([loop], ctx, WorkflowSettings(default_delay_ms=0), handle, Mock())
        updates = [c for c in handle.hud.update.call_args_list if c.args[0] == "读取结果"]
        self.assertEqual(len(updates), 2)
        self.assertIn("第 2 轮", updates[-1].kwargs["context"])
        handle.refresh_hud(reason="waiting")
        self.assertTrue(runner.pause_run("run"))
        self.assertFalse(runner.skip_step_run("run"))
        self.assertTrue(runner.resume_run("run"))
        self.assertEqual(handle.hud.update.call_args.kwargs["reason"], "waiting")
        handle.paused_reason = "error"
        handle.pause_event.clear()
        self.assertFalse(runner.resume_run("run"))
        self.assertTrue(runner.retry_step_run("run"))
        self.assertFalse(runner.retry_step_run("run"))

    def test_runtime_strip_handles_long_names_error_controls_and_approval(self):
        import gc
        import tkinter as tk
        # Tcl objects must be collected on this thread before later tests start
        # worker threads that can trigger cyclic GC (Tcl_AsyncDelete crash).
        gc.disable()
        self.addCleanup(gc.enable)
        self.addCleanup(gc.collect)
        root = tk.Tk()
        root.withdraw()
        def _cleanup_root():
            try:
                if root.winfo_exists():
                    root.destroy()
            except Exception:
                pass
        self.addCleanup(_cleanup_root)
        incoming = Queue()
        buttons = {}
        original = ui.CanvasPillButton

        def button(*args, **kwargs):
            obj = original(*args, **kwargs)
            buttons[obj._state_cfg["text"]] = obj
            return obj

        def labels(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Label):
                    yield child.cget("text")
                yield from labels(child)

        def wait_for(test):
            deadline = time.monotonic() + 2
            while not test() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(test(), list(labels(root)))

        def show(reason, status, paused=False):
            msg = dict(step="正在启动虚拟机" * 40, reason=reason, paused=paused,
                       progress="3/6", context="第 3 轮", detail="未找到指定文字")
            incoming.put(json.dumps(msg, ensure_ascii=False).encode())
            wait_for(lambda: status in labels(root))

        def check():
            show("waiting", "等待就绪")
            self.assertTrue(any("第 3 轮" in t for t in labels(root)))
            self.assertTrue(any(t.startswith("正在启动") and t.endswith("…") for t in labels(root)))
            buttons["更多"].command()
            self.assertEqual(buttons["精简"].canvas.winfo_manager(), "pack")
            buttons["精简"].command()
            self.assertEqual(buttons["更多"]._state_cfg["text"], "展开")
            show("error", "执行出错", True)
            self.assertEqual(buttons["更多"]._state_cfg["text"], "收起")
            self.assertIn("未找到指定文字", labels(root))
            self.assertEqual(buttons["暂停"]._state_cfg["text"], "重试")
            self.assertEqual(buttons["跳过本步"].canvas.winfo_manager(), "pack")
            buttons["暂停"].command()
            wait_for(lambda: post.called)
            self.assertEqual(post.call_args.args[0], "/api/runs/run/retry-step")
            show("approval", "等待审批")
            self.assertFalse(buttons["跳过本步"].canvas.winfo_manager())
            self.assertEqual(buttons["暂停"]._state_cfg["text"], "主窗")
            show("manual", "已暂停", True)
            self.assertEqual(buttons["暂停"]._state_cfg["text"], "继续")

        self.enterContext(patch.object(ui, "_apply_google_light_glass", return_value=0))
        self.enterContext(patch.object(ui, "ensure_dpi_aware"))
        self.enterContext(patch.object(ui, "CanvasPillButton", side_effect=button))
        self.enterContext(patch.object(ui, "_hud_stream", return_value=iter(incoming.get, None)))
        self.enterContext(patch.object(tk, "Tk", return_value=root))
        self.enterContext(patch.object(root, "mainloop", check))
        post = self.enterContext(patch.object(ui._LocalHttp, "post_json", return_value={"ok": True}))
        try:
            ui.main_hud_light("测试流程", "http://localhost", "run")
        finally:
            incoming.put(None)
