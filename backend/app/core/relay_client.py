from __future__ import annotations

import asyncio
import base64
import json
import secrets
import socket
import threading
import time
from typing import Any, Optional
from urllib.parse import urlencode, urlparse

import httpx

from app.config import SERVER_PORT
from app.database import db


def ensure_device_identity() -> tuple[str, str]:
    """Ensure this PC has a persistent unique device_id & friendly device_name."""
    cfg = db.get_global_config()
    changed = False
    if not (cfg.device_id or "").strip():
        cfg.device_id = f"pc_{secrets.token_hex(4)}"
        changed = True
    if not (cfg.device_name or "").strip():
        try:
            cfg.device_name = socket.gethostname()
        except Exception:
            cfg.device_name = cfg.device_id
        changed = True
    if changed:
        db.save_global_config(cfg)
    return cfg.device_id, cfg.device_name


def _ws_to_http_base(ws_url: str) -> str:
    parsed = urlparse(ws_url.strip())
    scheme = "https" if parsed.scheme == "wss" else "http"
    return f"{scheme}://{parsed.netloc}"


class CloudRelayClient:
    """
    Maintains an outbound persistent WebSocket tunnel from this PC to a multi-user
    AutoForge Cloud Relay Hub, enabling zero-config 4G/5G Mobile App access anywhere.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._stop_ev = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._connected = False
        self._relay_ws_url = ""
        self._relay_http_base = ""
        self._device_id = ""
        self._device_name = ""
        self._last_error = ""
        self._connected_at = 0.0

    def status(self) -> dict[str, Any]:
        dev_id, dev_name = ensure_device_identity()
        cfg = db.get_global_config()
        with self._lock:
            public_base = f"{self._relay_http_base}/d/{dev_id}" if (self._connected and self._relay_http_base) else ""
            pin = (cfg.mobile_pin or "").strip()
            mobile_url = f"{public_base}/mobile" + (f"?pin={pin}" if pin else "") if public_base else ""
            return {
                "running": bool(self._thread and self._thread.is_alive() and not self._stop_ev.is_set()),
                "connected": self._connected,
                "device_id": dev_id,
                "device_name": dev_name,
                "relay_url": self._relay_ws_url or cfg.cloud_relay_url or "",
                "public_device_base": public_base,
                "mobile_url": mobile_url,
                "error": self._last_error,
                "uptime_sec": int(time.time() - self._connected_at) if self._connected and self._connected_at else 0,
            }

    def get_mobile_url(self) -> Optional[str]:
        st = self.status()
        return st["mobile_url"] if st["connected"] and st["mobile_url"] else None

    def start(self, relay_url: Optional[str] = None, secret: Optional[str] = None) -> dict[str, Any]:
        cfg = db.get_global_config()
        target_url = (relay_url if relay_url is not None else cfg.cloud_relay_url or "").strip().rstrip("/")
        if not target_url:
            raise RuntimeError("请先填写云端中继服务地址（如 wss://relay.yourdomain.com/ws/device）")
        if not target_url.startswith(("ws://", "wss://")):
            if target_url.startswith("https://"):
                target_url = "wss://" + target_url[8:]
            elif target_url.startswith("http://"):
                target_url = "ws://" + target_url[7:]
            else:
                target_url = "wss://" + target_url
        if not target_url.endswith("/ws/device"):
            target_url = target_url + "/ws/device"

        dev_id, dev_name = ensure_device_identity()
        # Auto-generate 6-digit PIN when exposing to cloud relay for security!
        changed = False
        if cfg.cloud_relay_url != target_url:
            cfg.cloud_relay_url = target_url
            changed = True
        if secret is not None and cfg.cloud_relay_secret != secret:
            cfg.cloud_relay_secret = secret
            changed = True
        if not (cfg.mobile_pin or "").strip():
            cfg.mobile_pin = f"{secrets.randbelow(900000) + 100000}"
            changed = True
        if changed:
            db.save_global_config(cfg)

        self.stop()
        with self._lock:
            self._stop_ev.clear()
            self._relay_ws_url = target_url
            self._relay_http_base = _ws_to_http_base(target_url)
            self._device_id = dev_id
            self._device_name = dev_name
            self._last_error = ""
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(target_url, dev_id, dev_name, cfg.cloud_relay_secret or ""),
                daemon=True,
                name="AutoForgeCloudRelay",
            )
            self._thread.start()

        # Wait briefly (up to 2.5s) to report immediate handshake state cleanly
        deadline = time.time() + 2.5
        while time.time() < deadline:
            if self._connected or self._last_error:
                break
            time.sleep(0.08)
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._stop_ev.set()
        loop = self._loop
        ws = self._ws
        if loop and ws:
            try:
                asyncio.run_coroutine_threadsafe(ws.close(), loop)
            except Exception:
                pass
        with self._lock:
            self._connected = False
            self._ws = None
        return self.status()

    def forward_event(self, event_type: str, payload: dict[str, Any]) -> None:
        loop = self._loop
        ws = self._ws
        if not self._connected or not loop or not ws:
            return
        frame = json.dumps({"type": "event", "payload": {"type": event_type, "data": payload}}, ensure_ascii=False, default=str)
        try:
            asyncio.run_coroutine_threadsafe(ws.send(frame), loop)
        except Exception:
            pass

    def _run_loop(self, base_ws_url: str, dev_id: str, dev_name: str, secret: str) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._connect_forever(base_ws_url, dev_id, dev_name, secret))
        finally:
            self._loop = None
            loop.close()

    async def _connect_forever(self, base_ws_url: str, dev_id: str, dev_name: str, secret: str) -> None:
        import websockets

        qs = urlencode({"name": dev_name, **({"secret": secret} if secret else {})})
        full_ws = f"{base_ws_url}/{dev_id}?{qs}"

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{SERVER_PORT}", timeout=30.0, trust_env=False) as http_client:
            while not self._stop_ev.is_set():
                try:
                    async with websockets.connect(full_ws, ping_interval=20, ping_timeout=15, max_size=16 * 1024 * 1024) as ws:
                        with self._lock:
                            self._ws = ws
                            self._connected = True
                            self._connected_at = time.time()
                            self._last_error = ""

                        async for raw in ws:
                            if self._stop_ev.is_set():
                                break
                            try:
                                msg = json.loads(raw)
                            except Exception:
                                continue
                            if msg.get("type") == "http_req":
                                asyncio.create_task(self._handle_http_req(ws, http_client, msg))
                except Exception as e:
                    with self._lock:
                        self._connected = False
                        self._ws = None
                        self._last_error = str(e)[:140]
                    if self._stop_ev.is_set():
                        break
                    await asyncio.sleep(3.0)
                finally:
                    with self._lock:
                        self._connected = False
                        self._ws = None

    async def _handle_http_req(self, ws: Any, client: httpx.AsyncClient, msg: dict[str, Any]) -> None:
        req_id = msg.get("req_id", "")
        method = str(msg.get("method", "GET")).upper()
        path = str(msg.get("path", "/"))
        query = str(msg.get("query", ""))
        url = f"{path}?{query}" if query else path
        headers = dict(msg.get("headers") or {})
        body_b64 = msg.get("body_b64") or ""
        body = base64.b64decode(body_b64) if body_b64 else b""

        try:
            resp = await client.request(method, url, headers=headers, content=body if body else None)
            out = {
                "type": "http_res",
                "req_id": req_id,
                "status": resp.status_code,
                "headers": {"content-type": resp.headers.get("content-type", "application/json")},
                "body_b64": base64.b64encode(resp.content).decode("ascii") if resp.content else "",
            }
        except Exception as e:
            err_body = json.dumps({"detail": f"Local backend error: {e}"}).encode("utf-8")
            out = {
                "type": "http_res",
                "req_id": req_id,
                "status": 502,
                "headers": {"content-type": "application/json"},
                "body_b64": base64.b64encode(err_body).decode("ascii"),
            }
        try:
            await ws.send(json.dumps(out))
        except Exception:
            pass


relay_client = CloudRelayClient()
