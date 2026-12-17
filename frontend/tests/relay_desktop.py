"""Loopback mobile/relay/PC regression. No actual screen, input or external relay."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import re
import runpy
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import Mock, patch

from av import VideoFrame
from fastapi import Depends, FastAPI, Response
import numpy as np
from playwright.sync_api import sync_playwright
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def serve(stack, app):
    sock = stack.enter_context(socket.socket())
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()
    stack.callback(worker.join, 5)
    stack.callback(setattr, server, "should_exit", True)
    for _ in range(250):
        if server.started:
            return sock.getsockname()[1]
        time.sleep(.02)
    raise TimeoutError("loopback server did not start")


def check():
    with ExitStack() as stack:
        data = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ, {
            "AUTOFORGE_DATA_DIR": data, "AUTOFORGE_RELAY_SECRET": "test-only",
            "RUNFOLD_USAGE_FILE": "", "RUNFOLD_DEVICES_FILE": "", "RUNFOLD_LICENSE_FILE": "",
            "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
        }))
        from app.api import remote
        stack.callback(remote.db.close_pooled_connections)
        from app.api.chat import chat_response, poll_chat
        from app.core.relay_client import CloudRelayClient
        from app.frontend import mount_frontend
        from app.models import GlobalConfig

        # Keep the real challenge, stream encryption, WebSocket and signed close.
        # Replace the OS session with a static framebuffer and inert input.
        def claim(req, key, pin, servers):
            session = Mock(key=key, nonce=req.nonce, loop=asyncio.get_running_loop(), pool=None,
                           idle=False, closed=asyncio.Event(), done=asyncio.Event())
            session.pointer.held = False
            session.track.profile = "balanced"
            session.screen.read.return_value = VideoFrame.from_ndarray(
                np.full((180, 320, 3), 96, dtype=np.uint8), format="bgr24")
            session.sample.side_effect = lambda: {"tick": session.stream.sent, "x": .5, "y": .5}

            def end():
                session.closed.set()
                remote.access.remove_session(session)
                session.done.set()

            session.end.side_effect = end
            remote.access.add_session(req.nonce, session)
            return session

        stack.enter_context(patch.object(remote, "claim", side_effect=claim))
        stack.enter_context(patch.object(remote, "ice_servers", return_value=[]))
        pc = FastAPI()
        old_pc = False

        @pc.post("/api/remote/challenge", dependencies=[Depends(remote.pin_required)])
        def challenge(req: remote.ChallengeReq):
            reply = remote.challenge(req)
            if old_pc:
                reply.pop("stream_start")
            return reply

        @pc.middleware("http")
        async def loopback_only(request, call_next):
            # Browser request interception would skip Chromium's real CORS preflight.
            response = await call_next(request)
            response.headers["Content-Security-Policy"] = "connect-src http://127.0.0.1:* ws://127.0.0.1:*"
            return response

        # Keep the actual relay polling API and hold the fake model's last
        # token until the browser has painted the first part of the reply.
        release_reply = threading.Event()
        stack.callback(release_reply.set)
        prompts = []

        def reply(stream):
            stream.emit("delta", text="**收到任务**")
            assert release_reply.wait(12)
            return {"reply": "**收到任务**\n\n模拟完成"}

        @pc.post("/api/workflows/architect", dependencies=[Depends(remote.pin_required)])
        async def chat(data: dict):
            assert data["stream"] and data["relay_stream"]
            prompts.append(data["prompt"])
            return await chat_response(reply, True, True)

        pc.post("/api/workflows/architect/poll", dependencies=[Depends(remote.pin_required)])(poll_chat)
        pc.get("/api/health")(lambda: {"status": "ok", "engine": "Runfold"})
        pc.include_router(remote.router)
        pc.get("/api/runs/mobile")(lambda: {"stats": {"active_runs": [], "pending_approvals": 0}, "approvals": []})
        mount_frontend(pc, ROOT / "frontend" / (sys.argv[1] if len(sys.argv) > 1 else "dist"), frozen=True)
        port = serve(stack, pc)

        hub = runpy.run_path(str(ROOT / "cloud-relay/server.py"))["app"]
        attempts = []
        block_start = True
        old_go = True
        missing_alias = False

        @hub.middleware("http")
        async def legacy_hub(request, call_next):
            # Old Go deployments route even HTTP OPTIONS on /stream to the
            # WebSocket handler. Also simulate one failed alias preflight.
            path = request.url.path
            if path.endswith(("/remote/stream", "/remote/stream/start")):
                attempts.append((request.method, path))
                if block_start or old_go and path.endswith("/stream"):
                    return Response(status_code=400)
                if missing_alias and path.endswith("/start") and request.method == "POST":
                    return Response(status_code=404, headers={"Access-Control-Allow-Origin": "*"})
            return await call_next(request)

        relay_port = serve(stack, hub)
        cfg = GlobalConfig(device_id="pc_test", device_name="PC", mobile_pin="135790",
                           cloud_relay_url=f"ws://127.0.0.1:{relay_port}/ws/device", cloud_relay_secret="test-only")
        stack.enter_context(patch.object(remote.db, "get_global_config", return_value=cfg))
        stack.enter_context(patch("app.core.relay_client.SERVER_PORT", port))
        relay = CloudRelayClient()
        relay.start()
        stack.callback(relay._thread.join, 5)
        stack.callback(relay.stop)
        for _ in range(250):
            if relay.status()["connected"]:
                break
            time.sleep(.02)
        assert relay.status()["connected"]
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        stack.callback(browser.close)
        errors = []

        def open_phone():
            page = browser.new_page(viewport={"width": 390, "height": 844}, locale="zh-CN",
                                    has_touch=True, service_workers="block")
            page.route_web_socket("**/ws/events*", lambda ws: ws.send('{"type":"hello"}'))
            page.add_init_script("window.Capacitor = {platform:'android'}")
            page.set_default_timeout(9000)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(f"http://127.0.0.1:{port}/mobile")
            return page

        page = open_phone()
        target = f"http://127.0.0.1:{relay_port}/d/pc_test"
        page.get_by_placeholder(re.compile("粘贴.*配对链接")).fill(target + "/mobile?name=Demo")
        page.get_by_role("button", name="立即验证并连接").click()
        page.get_by_placeholder(re.compile("6 位口令")).fill(cfg.mobile_pin)
        page.get_by_role("button", name="口令直连").click()
        page.get_by_text("主动控制", exact=True).first.click()
        page.get_by_text("无法连接电脑，请检查网络和电脑端的连接地址。").wait_for()
        assert remote.access.status()["paired"] and not remote.access.pending_pairs()
        assert page.evaluate("base => localStorage.getItem('runfold_remote_binding:' + base)", target) == remote.access.binding
        assert not remote.access.busy
        start = "/d/pc_test/api/remote/stream/start"
        assert attempts == [("OPTIONS", start)], attempts

        def verify_stream(socket_expected):
            page.locator(".rf-remote-picture canvas:visible").wait_for()
            stream = remote.access.session.stream
            for _ in range(100):
                if stream.ack:
                    break
                page.wait_for_timeout(30)
            assert stream.ack and stream.socket == socket_expected
            assert stream.received if socket_expected else stream.poll
            page.get_by_role("button", name="更多", exact=True).click()
            page.get_by_role("button", name="断开连接", exact=True).click()
            page.get_by_role("dialog", name="远程桌面").wait_for(state="hidden")
            assert not remote.access.busy and not errors, errors

        block_start = False
        page.get_by_role("button", name="重新连接", exact=True).click()
        verify_stream(True)
        assert attempts[1:] == [("OPTIONS", start), ("POST", start)], attempts

        # An old PC cannot work around an old hub. Explain how to update,
        # then prove it still negotiates directly through a corrected hub.
        attempts.clear()
        old_pc = True
        original = start.removesuffix("/start")
        page.get_by_text("主动控制", exact=True).first.click()
        page.get_by_text("中继无法建立桌面连接", exact=False).wait_for()
        assert attempts == [("OPTIONS", original)], attempts
        old_go = False
        page.get_by_role("button", name="重新连接", exact=True).click()
        verify_stream(True)
        assert attempts[1:] == [("OPTIONS", original), ("POST", original)], attempts

        # A stricter proxy exposes the original route only and blocks WS.
        attempts.clear()
        old_pc = False
        missing_alias = True
        page.route_web_socket("**/api/remote/stream", lambda ws: ws.close())
        page.get_by_text("主动控制", exact=True).first.click()
        verify_stream(False)
        assert [p for method, p in attempts if method == "POST"] == [start, original], attempts
        page.get_by_role("button", name="AI 遥控").click()
        page.get_by_label("任务指令").fill("查看任务")
        page.get_by_role("button", name="发送", exact=True).click()
        page.locator(".rf-live-answer strong", has_text="收到任务").wait_for()
        assert not page.get_by_text("模拟完成").count()
        release_reply.set()
        page.get_by_text("模拟完成", exact=True).wait_for()
        assert prompts == ["查看任务"] and not errors, errors

        # An existing API-only login can ask for control without a second scan.
        page = open_phone()
        page.get_by_placeholder(re.compile("粘贴.*配对链接")).fill(target + "/mobile?pin=" + cfg.mobile_pin)
        page.get_by_role("button", name="立即验证并连接").click()
        page.get_by_text("主动控制", exact=True).first.click()
        page.get_by_role("button", name="请求电脑授权").click()
        page.get_by_placeholder(re.compile("6 位口令")).wait_for()
        assert remote.access.pending_pairs() and not remote.access.busy
        with page.expect_response(lambda r: r.url.endswith("/cancel") and r.request.method == "POST") as withdrawal:
            page.get_by_role("button", name="取消连接").click()
        assert withdrawal.value.ok and not remote.access.pending_pairs()
        assert not page.locator(".pair-confirm").count() and not errors, errors
        print("Pairing, legacy relays, encrypted WS/HTTP desktop and incremental chat passed")


if __name__ == "__main__":
    check()
