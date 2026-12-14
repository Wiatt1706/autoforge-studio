"""
AutoForge / Runfold Cloud Relay Hub — Multi-User Remote Bridge & Binary Stream Proxy
====================================================================================
Allows distributed Runfold Desktop users (behind home/office NAT) and Mobile Apps
to communicate securely with ZERO router configuration or manual tunnels.

Architecture (v2.2.0):
1. Each PC Desktop Agent connects OUTBOUND control WS to:
     ws(s)://<relay-host>/ws/device/{device_id}?name=...
2. Mobile App (or Mobile Web) talks to:
     https://<relay-host>/d/{device_id}/api/...
     wss://<relay-host>/d/{device_id}/ws/events?pin=...
     wss://<relay-host>/d/{device_id}/api/remote/stream   (dedicated binary stream!)
3. Binary desktop stream opens a dedicated outbound PC WS at:
     ws(s)://<relay-host>/ws/stream/{device_id}/{stream_id}
   avoiding Base64 (+33% overhead), JSON wrapping, HTTP polling, and head-of-line blocking!
4. Free-tier sustainability:
   - Pushes STUN servers to ALL devices so 75%-85% of connections use zero-cost WebRTC P2P.
   - Meters per-device monthly relay bytes; when RUNFOLD_RELAY_FREE_QUOTA_MB is exceeded,
     never disconnects the user — smoothly transitions to RUNFOLD_RELAY_FLOOR_KBPS soft floor.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

RELAY_SECRET = os.environ.get("AUTOFORGE_RELAY_SECRET", "").strip()
PROXY_TIMEOUT_SEC = float(os.environ.get("AUTOFORGE_PROXY_TIMEOUT", "35"))
STREAM_HANDSHAKE_TIMEOUT_SEC = float(os.environ.get("RUNFOLD_STREAM_TIMEOUT", "8"))
MAX_STREAMS_PER_DEVICE = int(os.environ.get("RUNFOLD_MAX_STREAMS_PER_DEVICE", "2"))

app = FastAPI(title="AutoForge Cloud Relay Hub", version="2.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _current_month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def _free_quota_bytes() -> int:
    try:
        mb = float(os.environ.get("RUNFOLD_RELAY_FREE_QUOTA_MB", "0") or "0")
    except ValueError:
        return 0
    return max(0, int(mb * 1024 * 1024))


def _floor_bytes_per_sec() -> int:
    try:
        kbps = float(os.environ.get("RUNFOLD_RELAY_FLOOR_KBPS", "360") or "360")
    except ValueError:
        kbps = 360.0
    return max(16_000, int(kbps * 1000 / 8))


def _unlimited_devices() -> set[str]:
    raw = os.environ.get("RUNFOLD_UNLIMITED_DEVICES", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


@dataclass
class DeviceUsage:
    month: str = field(default_factory=_current_month)
    relay_bytes_in: int = 0
    relay_bytes_out: int = 0
    stream_sessions: int = 0

    def reset_if_new_month(self) -> None:
        now = _current_month()
        if self.month != now:
            self.month = now
            self.relay_bytes_in = 0
            self.relay_bytes_out = 0
            self.stream_sessions = 0

    @property
    def total_bytes(self) -> int:
        return self.relay_bytes_in + self.relay_bytes_out


USAGE: dict[str, DeviceUsage] = {}


def get_usage(device_id: str) -> DeviceUsage:
    rec = USAGE.get(device_id)
    if rec is None:
        rec = DeviceUsage()
        USAGE[device_id] = rec
    rec.reset_if_new_month()
    return rec


def record_relay_bytes(device_id: str, bytes_in: int = 0, bytes_out: int = 0) -> DeviceUsage:
    rec = get_usage(device_id)
    rec.relay_bytes_in += max(0, bytes_in)
    rec.relay_bytes_out += max(0, bytes_out)
    return rec


def quota_status(device_id: str) -> dict[str, Any]:
    rec = get_usage(device_id)
    limit = _free_quota_bytes()
    unlimited = device_id in _unlimited_devices()
    floor = bool(limit > 0 and not unlimited and rec.total_bytes >= limit)
    return {
        "month": rec.month,
        "used_bytes": rec.total_bytes,
        "limit_bytes": 0 if unlimited else limit,
        "floor": floor,
        "floor_kbps": int(_floor_bytes_per_sec() * 8 / 1000) if floor else 0,
    }


def stun_config() -> list[str]:
    """Public/self-hosted STUN servers pushed to ALL devices for zero-cost P2P."""
    raw = os.getenv("RUNFOLD_STUN_URLS", "").strip() or os.getenv("RUNFOLD_STUN_URL", "").strip()
    return [s.strip() for s in raw.split(",") if s.strip().startswith("stun:")][:8]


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
class PendingStream:
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    pc_ws: Optional[WebSocket] = None
    done: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class ConnectedDevice:
    device_id: str
    device_name: str
    ws: WebSocket
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    mobile_clients: set[MobileFeed] = field(default_factory=set)
    pending_streams: dict[str, PendingStream] = field(default_factory=dict)
    active_streams: int = 0


DEVICES: dict[str, ConnectedDevice] = {}


def turn_config(device_id: str) -> dict:
    """Only registered PCs receive temporary media credentials. Never send the shared secret.

    When a free device hits its monthly relay quota, omit paid TURN credentials so
    P2P via STUN is still attempted first, while the binary stream smoothly drops
    to the soft floor without disconnecting the user.
    """
    if quota_status(device_id)["floor"]:
        return {}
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
        "version": "2.2.0",
        "online_devices": len(DEVICES),
        "active_streams": sum(d.active_streams for d in DEVICES.values()),
    }


@app.get("/metrics")
def relay_metrics():
    total_in = sum(u.relay_bytes_in for u in USAGE.values())
    total_out = sum(u.relay_bytes_out for u in USAGE.values())
    return {
        "month": _current_month(),
        "online_devices": len(DEVICES),
        "active_streams": sum(d.active_streams for d in DEVICES.values()),
        "tracked_devices": len(USAGE),
        "relay_bytes_in": total_in,
        "relay_bytes_out": total_out,
        "relay_bytes_total": total_in + total_out,
        "free_quota_bytes": _free_quota_bytes(),
    }


@app.get("/api/devices/{device_id}/status")
def device_status(device_id: str):
    dev = DEVICES.get(device_id)
    if not dev:
        return {"device_id": device_id, "online": False, "quota": quota_status(device_id)}
    return {
        "device_id": dev.device_id,
        "device_name": dev.device_name,
        "online": True,
        "uptime_sec": int(time.time() - dev.connected_at),
        "mobile_subscribers": len(dev.mobile_clients),
        "active_streams": dev.active_streams,
        "quota": quota_status(device_id),
    }


@app.get("/api/devices/{device_id}/metrics")
def device_metrics(device_id: str):
    rec = get_usage(device_id)
    return {
        "device_id": device_id,
        "online": device_id in DEVICES,
        "month": rec.month,
        "relay_bytes_in": rec.relay_bytes_in,
        "relay_bytes_out": rec.relay_bytes_out,
        "relay_bytes_total": rec.total_bytes,
        "stream_sessions": rec.stream_sessions,
        "quota": quota_status(device_id),
    }


def _check_relay_secret(websocket: WebSocket) -> bool:
    if not RELAY_SECRET:
        return True
    supplied = websocket.headers.get("x-runfold-relay-key") or websocket.query_params.get("secret") or ""
    return hmac.compare_digest(supplied.encode(), RELAY_SECRET.encode())


@app.websocket("/ws/device/{device_id}")
async def ws_device_tunnel(websocket: WebSocket, device_id: str):
    if not _check_relay_secret(websocket):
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
        await websocket.send_text(json.dumps({
            "type": "registered",
            "device_id": device_id,
            "stream_proxy": True,
            "stun": stun_config(),
            "turn": turn_config(device_id),
            "quota": quota_status(device_id),
        }))
        while True:
            raw = await websocket.receive_text()
            dev.last_seen = time.time()
            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "ping":
                await websocket.send_text(json.dumps({
                    "type": "pong",
                    "ts": time.time(),
                    "stun": stun_config(),
                    "turn": turn_config(device_id),
                    "quota": quota_status(device_id),
                }))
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
        for pending_stream in list(dev.pending_streams.values()):
            pending_stream.done.set()
            pending_stream.ready.set()
        dev.pending_streams.clear()
        # A socket tied to the old registration cannot receive events from
        # the replacement PC. Make clients reconnect and authenticate again.
        await asyncio.gather(*(feed.close() for feed in list(dev.mobile_clients)), return_exceptions=True)


@app.websocket("/ws/stream/{device_id}/{stream_id}")
async def ws_pc_stream_bridge(websocket: WebSocket, device_id: str, stream_id: str):
    """Dedicated PC outbound binary WebSocket paired with a mobile desktop stream."""
    if not _check_relay_secret(websocket):
        await websocket.close(code=4403, reason="Invalid relay secret")
        return
    dev = DEVICES.get(device_id)
    pending = dev.pending_streams.get(stream_id) if dev else None
    if not dev or not pending or pending.pc_ws is not None:
        await websocket.close(code=4404, reason="Stream expired")
        return
    await websocket.accept()
    pending.pc_ws = websocket
    pending.ready.set()
    try:
        await pending.done.wait()
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


async def _pump_ws(
    src: WebSocket,
    dst: WebSocket,
    device_id: str,
    *,
    outbound_to_mobile: bool,
) -> None:
    """Zero-copy raw binary/text forwarding with byte metering & free-tier soft floor pacing."""
    next_send_at = 0.0
    while True:
        msg = await src.receive()
        mtype = msg.get("type")
        if mtype == "websocket.disconnect":
            return
        if mtype != "websocket.receive":
            continue
        raw_bytes = msg.get("bytes")
        raw_text = msg.get("text")
        if raw_bytes is not None:
            size = len(raw_bytes)
            if outbound_to_mobile:
                record_relay_bytes(device_id, bytes_out=size)
                # Free-tier soft floor: gently pace bursty video packets rather than disconnecting!
                if quota_status(device_id)["floor"] and size > 1024:
                    now = time.monotonic()
                    if next_send_at > now:
                        await asyncio.sleep(min(0.35, next_send_at - now))
                    bps = _floor_bytes_per_sec()
                    next_send_at = time.monotonic() + (size / bps)
            else:
                record_relay_bytes(device_id, bytes_in=size)
            await dst.send_bytes(raw_bytes)
        elif raw_text is not None:
            size = len(raw_text.encode("utf-8"))
            if outbound_to_mobile:
                record_relay_bytes(device_id, bytes_out=size)
            else:
                record_relay_bytes(device_id, bytes_in=size)
            await dst.send_text(raw_text)


@app.websocket("/d/{device_id}/api/remote/stream")
async def ws_mobile_remote_stream(websocket: WebSocket, device_id: str):
    """Full-duplex binary stream bridge: Mobile <-> Relay <-> PC (zero Base64, zero HOL blocking)."""
    dev = DEVICES.get(device_id)
    if not dev:
        await websocket.close(code=4404, reason="Device offline")
        return
    if dev.active_streams >= MAX_STREAMS_PER_DEVICE:
        await websocket.close(code=4429, reason="Too many active streams")
        return

    stream_id = secrets.token_hex(16)
    pending = PendingStream()
    dev.pending_streams[stream_id] = pending
    try:
        await dev.ws.send_text(json.dumps({"type": "open_stream", "stream_id": stream_id}))
        await asyncio.wait_for(pending.ready.wait(), timeout=STREAM_HANDSHAKE_TIMEOUT_SEC)
    except Exception:
        dev.pending_streams.pop(stream_id, None)
        pending.done.set()
        await websocket.close(code=4502, reason="PC stream bridge unavailable")
        return

    pc_ws = pending.pc_ws
    if pc_ws is None or DEVICES.get(device_id) is not dev:
        dev.pending_streams.pop(stream_id, None)
        pending.done.set()
        await websocket.close(code=4502, reason="PC stream disconnected")
        return

    await websocket.accept()
    dev.active_streams += 1
    get_usage(device_id).stream_sessions += 1
    t_pc_to_mob = asyncio.create_task(_pump_ws(pc_ws, websocket, device_id, outbound_to_mobile=True))
    t_mob_to_pc = asyncio.create_task(_pump_ws(websocket, pc_ws, device_id, outbound_to_mobile=False))
    try:
        await asyncio.wait([t_pc_to_mob, t_mob_to_pc], return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (t_pc_to_mob, t_mob_to_pc):
            task.cancel()
        await asyncio.gather(t_pc_to_mob, t_mob_to_pc, return_exceptions=True)
        dev.active_streams = max(0, dev.active_streams - 1)
        dev.pending_streams.pop(stream_id, None)
        pending.done.set()
        try:
            await websocket.close()
        except Exception:
            pass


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
    if target_path.startswith(("/api/remote/frame", "/api/remote/files/", "/api/remote/clipboard/download")):
        record_relay_bytes(device_id, bytes_in=len(body), bytes_out=len(res_bytes))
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
