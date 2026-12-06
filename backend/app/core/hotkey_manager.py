from __future__ import annotations
import threading
from typing import Callable, Optional
from pynput import keyboard

from app.core.runner import broadcaster, runner
from app.database import db


def _normalize_hotkey_to_pynput(combo: str) -> Optional[str]:
    if not combo or not combo.strip():
        return None
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mapped = []
    special = {
        "ctrl": "<ctrl>", "control": "<ctrl>",
        "alt": "<alt>",
        "shift": "<shift>",
        "win": "<cmd>", "cmd": "<cmd>", "meta": "<cmd>",
        "esc": "<esc>", "escape": "<esc>",
        "enter": "<enter>", "space": "<space>", "tab": "<tab>",
        "pause": "<pause>", "insert": "<insert>", "delete": "<delete>",
        **{f"f{i}": f"<f{i}>" for i in range(1, 13)},
    }
    for p in parts:
        if p in special:
            mapped.append(special[p])
        elif len(p) == 1:
            mapped.append(p)
        else:
            mapped.append(f"<{p}>")
    return "+".join(mapped)


class HotkeyManager:
    """Global Windows hotkey listener for Emergency Stop (F12 / Ctrl+Shift+Esc) & Workflow Launchers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listener: Optional[keyboard.GlobalHotKeys] = None

    def start(self) -> None:
        self.reload()

    def stop(self) -> None:
        with self._lock:
            if self._listener:
                try:
                    self._listener.stop()
                except Exception:
                    pass
                self._listener = None

    def reload(self) -> None:
        self.stop()
        mapping: dict[str, Callable[[], None]] = {}

        cfg = db.get_global_config()
        stop_combo = _normalize_hotkey_to_pynput(cfg.emergency_stop_hotkey or "f12")
        if stop_combo:
            mapping[stop_combo] = self._on_emergency_stop
        # Always bind Ctrl+Shift+Pause as backup kill-switch
        mapping["<ctrl>+<shift>+<f12>"] = self._on_emergency_stop

        for wf in db.list_workflows():
            if wf.hotkey:
                hk = _normalize_hotkey_to_pynput(wf.hotkey)
                if hk and hk not in mapping:
                    mapping[hk] = self._make_launcher(wf.id, wf.name)

        with self._lock:
            try:
                self._listener = keyboard.GlobalHotKeys(mapping)
                self._listener.daemon = True
                self._listener.start()
            except Exception as e:
                print(f"[HotkeyManager] 注册全局热键失败: {e}")

    def _on_emergency_stop(self) -> None:
        from app.core.recorder import recorder
        from app.core.overlay_tools import toolbox_manager
        stopped = runner.stop_all()
        rec_stopped = False
        if recorder.is_recording:
            recorder.stop()
            toolbox_manager.close_recorder_pill()
            rec_stopped = True
        if stopped > 0 or rec_stopped:
            broadcaster.emit("toast", {"level": "warn", "message": f"全局热键 F12 触发：已停止运行任务({stopped})与录制！"})

    def _make_launcher(self, workflow_id: str, workflow_name: str) -> Callable[[], None]:
        def _launch() -> None:
            wf = db.get_workflow(workflow_id)
            if not wf:
                return
            if runner.is_workflow_running(wf.id):
                broadcaster.emit("toast", {"level": "info", "message": f"流程「{workflow_name}」已在运行中"})
                return
            broadcaster.emit("toast", {"level": "info", "message": f"全局快捷键唤醒：「{workflow_name}」"})
            runner.start_workflow_async(wf, trigger_type=f"hotkey:{wf.hotkey}")

        return _launch


hotkey_manager = HotkeyManager()
