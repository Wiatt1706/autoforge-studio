import io
import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

from app.core import overlay_ui as ui
from app.core.overlay_tools import RuntimeHUDProcess
from app.core.runner import ActiveRunHandle, WorkflowRunner
from app.core.script_sdk import ExecutionContext
from app.models import WorkflowSettings, WorkflowStep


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
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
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
            show("error", "执行出错", True)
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
