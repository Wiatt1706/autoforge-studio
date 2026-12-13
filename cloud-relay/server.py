"""
AutoForge Cloud Relay Hub — Multi-User Remote Device Pairing & Zero-Config 4G/5G Bridge
========================================================================================
Allows distributed AutoForge Desktop users (behind home/office NAT) and Mobile Apps
to communicate securely with ZERO router configuration or manual tunnels.

Architecture:
1. Each user's PC Desktop Agent connects OUTBOUND to:
     ws(s)://<relay-host>/ws/device/{device_id}?name=...&secret=...
2. Mobile App (or Mobile Web) scans QR and talks to:
     https://<relay-host>/d/{device_id}/api/...
     https://<relay-host>/d/{device_id}/media/...
     wss://<relay-host>/d/{device_id}/ws/events?pin=...
3. Every HTTP request is multiplexed over the PC's outbound WebSocket to localhost:18765,
   preserving X-Forwarded-For so the PC's local 6-digit PIN security stays enforced end-to-end!
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

RELAY_SECRET = os.environ.get("AUTOFORGE_RELAY_SECRET", "").strip()
PROXY_TIMEOUT_SEC = float(os.environ.get("AUTOFORGE_PROXY_TIMEOUT", "35"))

app = FastAPI(title="AutoForge Cloud Relay Hub", version="2.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class MobileFeed:
    """Keep a slow cellular client out of the PC's HTTP reply loop."""
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)

    def enqueue(self, frame: str, kind: str):
        # Logs are best effort. Reserve room for assistance and state changes.
        if kind == "run_log" and (self.queue.qsize() >= 24 or len(frame) > 8192):
            return
        if self.queue.full() or len(frame) > 65536:
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait('{"type":"sync_required"}')
            if len(frame) > 65536:
                return
        self.queue.put_nowait(frame)

    async def send_loop(self):
        while True:
            frame = await self.queue.get()
            await asyncio.wait_for(self.ws.send_text(frame), timeout=5)

    async def receive_loop(self):
        while True:
            if await self.ws.receive_text() == "ping":
                self.enqueue('{"type":"pong"}', "pong")

    async def serve(self):
        tasks = [asyncio.create_task(self.send_loop()), asyncio.create_task(self.receive_loop())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.close()

    async def close(self):
        try:
            await asyncio.wait_for(self.ws.close(code=1012), timeout=2)
        except (RuntimeError, OSError, asyncio.TimeoutError, WebSocketDisconnect):
            pass


@dataclass
class ConnectedDevice:
    device_id: str
    device_name: str
    ws: WebSocket
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    mobile_clients: set[MobileFeed] = field(default_factory=set)


DEVICES: dict[str, ConnectedDevice] = {}


def turn_config(device_id: str) -> dict:
    """Only registered PCs receive temporary media credentials. Never send the shared secret."""
    secret = os.getenv("RUNFOLD_TURN_SECRET", "").strip()
    urls = [s.strip() for s in os.getenv("RUNFOLD_TURN_URLS", "").split(",")
            if s.strip().startswith(("turn:", "turns:"))]
    if not (RELAY_SECRET and secret and urls):
        return {}
    expires = int(time.time()) + 900
    user = f"{expires}:{hashlib.sha256(device_id.encode()).hexdigest()[:16]}"
    digest = hmac.new(secret.encode(), user.encode(), hashlib.sha1).digest()
    return {"expires": expires, "urls": urls, "username": user,
            "credential": base64.b64encode(digest).decode("ascii")}


@app.get("/health")
def relay_health():
    return {
        "status": "ok",
        "service": "AutoForge Cloud Relay Hub",
        "version": "2.1.0",
        "online_devices": len(DEVICES),
    }


@app.get("/api/devices/{device_id}/status")
def device_status(device_id: str):
    dev = DEVICES.get(device_id)
    if not dev:
        return {"device_id": device_id, "online": False}
    return {
        "device_id": dev.device_id,
        "device_name": dev.device_name,
        "online": True,
        "uptime_sec": int(time.time() - dev.connected_at),
        "mobile_subscribers": len(dev.mobile_clients),
    }


@app.websocket("/ws/device/{device_id}")
async def ws_device_tunnel(websocket: WebSocket, device_id: str):
    supplied = websocket.headers.get("x-runfold-relay-key") or websocket.query_params.get("secret") or ""
    if RELAY_SECRET and not hmac.compare_digest(supplied.encode(), RELAY_SECRET.encode()):
        await websocket.close(code=4403, reason="Invalid relay secret")
        return

    device_name = websocket.query_params.get("name") or device_id
    await websocket.accept()

    old = DEVICES.get(device_id)
    if old:
        try:
            await old.ws.close(code=4000, reason="Replaced by newer session")
        except Exception:
            pass

    dev = ConnectedDevice(device_id=device_id, device_name=device_name, ws=websocket)
    DEVICES[device_id] = dev

    try:
        await websocket.send_text(json.dumps({"type": "registered", "device_id": device_id, "turn": turn_config(device_id)}))
        while True:
            raw = await websocket.receive_text()
            dev.last_seen = time.time()
            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "ts": time.time(), "turn": turn_config(device_id)}))
            elif mtype == "http_res":
                req_id = msg.get("req_id")
                fut = dev.pending.pop(req_id, None)
                if fut and not fut.done():
                    fut.set_result(msg)
            elif mtype == "event":
                # Broadcast PC real-time telemetry / approval alerts to subscribed mobile apps!
                payload = msg.get("payload")
                if dev.mobile_clients and isinstance(payload, dict):
                    payload_text = json.dumps(payload, ensure_ascii=False)
                    for feed in dev.mobile_clients:
                        feed.enqueue(payload_text, payload.get("type", ""))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if DEVICES.get(device_id) is dev:
            DEVICES.pop(device_id, None)
        for fut in dev.pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError("PC device disconnected"))
        dev.pending.clear()
        # A socket tied to the old registration cannot receive events from
        # the replacement PC. Make clients reconnect and authenticate again.
        await asyncio.gather(*(feed.close() for feed in list(dev.mobile_clients)), return_exceptions=True)


@app.websocket("/d/{device_id}/ws/events")
async def ws_mobile_events(websocket: WebSocket, device_id: str):
    dev = DEVICES.get(device_id)
    if not dev:
        await websocket.close(code=4404, reason="Device offline")
        return

    # Verify PIN via proxied health/stats check against PC if pin query param is enforced
    pin = websocket.query_params.get("pin") or ""
    try:
        probe = await _proxy_to_device(
            dev,
            method="GET",
            path="/api/runs/stats",
            query="",
            headers={"X-AutoForge-Pin": pin, "X-Forwarded-For": "cloud-relay"},
            body=b"",
            timeout=10.0,
        )
        if not 200 <= int(probe.get("status", 500)) < 300:
            await websocket.close(code=4401, reason="Invalid PIN")
            return
    except Exception:
        await websocket.close(code=4502, reason="PC unreachable")
        return

    await websocket.accept()
    feed = MobileFeed(websocket)
    if DEVICES.get(device_id) is not dev:
        await feed.close()
        return
    dev.mobile_clients.add(feed)
    if websocket.query_params.get("client") == "mobile":
        feed.enqueue('{"type":"hello","heartbeat":true}', "hello")
    try:
        await feed.serve()
    finally:
        dev.mobile_clients.discard(feed)


async def _proxy_to_device(
    dev: ConnectedDevice,
    method: str,
    path: str,
    query: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float = PROXY_TIMEOUT_SEC,
) -> dict[str, Any]:
    req_id = uuid.uuid4().hex[:14]
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    dev.pending[req_id] = fut
    frame = {
        "type": "http_req",
        "req_id": req_id,
        "method": method,
        "path": path,
        "query": query,
        "headers": headers,
        "body_b64": base64.b64encode(body).decode("ascii") if body else "",
    }
    try:
        await dev.ws.send_text(json.dumps(frame))
        return await asyncio.wait_for(fut, timeout=timeout)
    finally:
        dev.pending.pop(req_id, None)


_HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


@app.api_route("/d/{device_id}/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
async def proxy_device_http(device_id: str, full_path: str, request: Request):
    dev = DEVICES.get(device_id)
    if not dev:
        return JSONResponse(status_code=503, content={"detail": f"PC 设备 {device_id} 当前离线，请检查电脑端 AutoForge 是否运行"})

    body = await request.body()
    fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP}
    fwd_headers["X-Forwarded-For"] = request.client.host if request.client else "cloud-relay"
    target_path = "/" + full_path.lstrip("/")
    query = request.url.query

    try:
        res = await _proxy_to_device(dev, request.method, target_path, query, fwd_headers, body)
    except asyncio.TimeoutError:
        return JSONResponse(status_code=504, content={"detail": "PC 端响应超时"})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"中继转发失败: {e}"})

    res_bytes = base64.b64decode(res.get("body_b64") or "") if res.get("body_b64") else b""
    res_headers = {
        k: v
        for k, v in (res.get("headers") or {}).items()
        if k.lower() not in _HOP_BY_HOP and not k.lower().startswith("access-control-")
    }
    return Response(content=res_bytes, status_code=int(res.get("status", 200)), headers=res_headers)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "18800"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)
