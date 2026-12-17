"""Real Uvicorn + Chromium E2E test for Jarvis surfaces (/?spotlight=1, /?hud=1, /ws/voice, /api/mcp)."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright
import uvicorn
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(base_url: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2.0) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            time.sleep(0.15)
    raise RuntimeError(f"Server did not become healthy in {timeout}s: {last_err}")


async def _exercise_voice_ws(ws_url: str) -> None:
    async with websockets.connect(ws_url) as ws:
        ready_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
        ready = json.loads(ready_raw)
        assert ready["type"] == "ready", ready
        assert ready["vad_backend"] in ("runfold_native", "python_vad"), ready
        await ws.send(json.dumps({"type": "config", "mode": "pragmatic"}))
        ctx_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
        ctx = json.loads(ctx_raw)
        assert ctx["type"] == "context_updated" and ctx["mode"] == "pragmatic", ctx
        await ws.send(json.dumps({"type": "interrupt"}))
        ctrl_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
        ctrl = json.loads(ctrl_raw)
        assert ctrl["type"] == "control" and ctrl["action"] == "stop", ctrl


def check() -> None:
    with tempfile.TemporaryDirectory(prefix="runfold-jarvis-e2e-") as data_dir:
        prev_data = os.environ.get("AUTOFORGE_DATA_DIR")
        os.environ["AUTOFORGE_DATA_DIR"] = data_dir
        from main import app
        from app.database import db

        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        try:
            health = _wait_ready(base_url)
            assert health.get("status") == "ok", health
            assert "sensory_motor" in health, health

            # 1. Verify live HTTP MCP JSON-RPC endpoint
            req = urllib.request.Request(
                f"{base_url}/api/mcp",
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                mcp_body = json.loads(resp.read().decode("utf-8"))
            tools = mcp_body.get("result", {}).get("tools", [])
            assert len(tools) >= 11, tools

            # 2. Verify live WebSocket /ws/voice handshake & interrupt control
            asyncio.run(_exercise_voice_ws(f"ws://127.0.0.1:{port}/ws/voice"))

            # 3. Verify built frontend/dist surfaces in real Chromium
            errors: list[str] = []
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                try:
                    # Desktop Spotlight Capsule (/?spotlight=1)
                    page = browser.new_page(locale="zh-CN", viewport={"width": 680, "height": 540})
                    page.on("pageerror", lambda exc: errors.append(f"spotlight pageerror: {exc}"))
                    page.set_default_timeout(8000)
                    page.goto(f"{base_url}/?spotlight=1")
                    prompt_box = page.get_by_placeholder("说一句话或输入指令：例如「打开桌面微信」「总结今日运行」…")
                    prompt_box.wait_for()
                    page.get_by_role("combobox", name="Live 模式").wait_for()
                    page.get_by_role("button", name="实时", exact=True).wait_for()

                    # Submit a real L1/L0 intent through /api/workflows/architect against Uvicorn
                    prompt_box.fill("紧急停止全部任务")
                    page.get_by_role("button", name="发送", exact=True).click()
                    page.get_by_text("正在运行的任务", exact=False).wait_for()

                    # Check narrow 390px responsiveness on Spotlight
                    page.set_viewport_size({"width": 390, "height": 600})
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")

                    # Web Runtime HUD (/?hud=1) + live /ws/events badge
                    hud_page = browser.new_page(locale="zh-CN", viewport={"width": 440, "height": 280})
                    hud_page.on("pageerror", lambda exc: errors.append(f"hud pageerror: {exc}"))
                    hud_page.set_default_timeout(8000)
                    hud_page.goto(f"{base_url}/?hud=1")
                    hud_page.get_by_text("Runfold 运行监控 HUD", exact=True).wait_for()
                    hud_page.get_by_text("当前没有正在执行的流程", exact=True).wait_for()
                    # Wait briefly for /ws/events open -> green dot (bg-emerald-400)
                    hud_page.locator("header span.bg-emerald-400").wait_for()
                    assert hud_page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
                finally:
                    browser.close()
            assert not errors, errors
            print("JARVIS_SURFACES_E2E_OK", health.get("sensory_motor", {}).get("backend"))
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)
            try:
                db.close_pooled_connections()
            except Exception:
                pass
            if prev_data is None:
                os.environ.pop("AUTOFORGE_DATA_DIR", None)
            else:
                os.environ["AUTOFORGE_DATA_DIR"] = prev_data


if __name__ == "__main__":
    check()
