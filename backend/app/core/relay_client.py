from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
import socket
import threading
import time
from typing import Any, Optional
from urllib.parse import urlencode, urlparse

import httpx

from app.config import SERVER_PORT
from app.core.commercial_defaults import official_relay_config
from app.core.mobile_events import MobileOutbox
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
        self._events: MobileOutbox | None = None
        self._connected = False
        self._relay_ws_url = ""
        self._relay_http_base = ""
        self._device_id = ""
        self._device_name = ""
        self._last_error = ""
        self._connected_at = 0.0
        self._stun: list[str] = []
        self._turn: dict = {}
        self._quota: dict[str, Any] = {}
        self._license: dict[str, Any] = {}
        self._stream_proxy = False

    def stun_servers(self) -> list[dict]:
        with self._lock:
            if self._connected and self._stun:
                return [{"urls": list(self._stun)}]
        return []

    def media_server(self) -> dict | None:
        with self._lock:
            if (self._connected and self._relay_ws_url.startswith("wss://")
                    and not self._quota.get("floor")
                    and self._turn.get("expires", 0) > time.time() + 60):
                return {k: self._turn[k] for k in ("urls", "username", "credential")}
        return None

    def relay_floor(self) -> bool:
        with self._lock:
            return bool(self._connected and self._quota.get("floor"))

    def relay_quota(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._quota) if self._connected and self._quota else {}

    @staticmethod
    def _parse_stun(data: Any) -> list[str]:
        if isinstance(data, list):
            return [u.strip() for u in data if isinstance(u, str) and u.strip().startswith("stun:")][:8]
        return []

    @staticmethod
    def _parse_quota(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            return {}
        return {
            "tier": str(data.get("tier") or "free")[:16],
            "month": str(data.get("month") or "")[:16],
            "used_bytes": int(data.get("used_bytes") or 0),
            "limit_bytes": int(data.get("limit_bytes") or 0),
            "floor": bool(data.get("floor")),
            "floor_kbps": int(data.get("floor_kbps") or 0),
        }

    @staticmethod
    def _parse_license(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            return {}
        return {
            "tier": str(data.get("tier") or "free")[:16],
            "active": bool(data.get("active")),
            "expires_at": int(data.get("expires_at") or 0),
            "days_left": int(data.get("days_left") or 0),
            "max_devices": int(data.get("max_devices") or 1),
            "bound_devices": int(data.get("bound_devices") or 0),
            "code_masked": str(data.get("code_masked") or "")[:32],
        }

    def redeem_license(self, code: str) -> dict[str, Any]:
        clean = (code or "").strip().upper()
        if len(clean) < 6:
            raise ValueError("请输入有效的激活卡密")
        dev_id, dev_name = ensure_device_identity()
        cfg = db.get_global_config()
        with self._lock:
            http_base = self._relay_http_base or (_ws_to_http_base(cfg.cloud_relay_url) if cfg.cloud_relay_url else "")
        if not http_base:
            raise RuntimeError("请先在「网络与通知」连接云端中继服务")
        headers = {"X-Runfold-Relay-Key": cfg.cloud_relay_secret} if cfg.cloud_relay_secret else {}
        resp = httpx.post(
            f"{http_base}/api/licenses/redeem",
            json={"code": clean, "device_id": dev_id, "device_name": dev_name},
            headers=headers,
            timeout=10.0,
            trust_env=False,
        )
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            raise RuntimeError(data.get("detail") or f"激活失败（HTTP {resp.status_code}）")
        with self._lock:
            if "license" in data:
                self._license = self._parse_license(data.get("license"))
            if "quota" in data:
                self._quota = self._parse_quota(data.get("quota"))
        return {"ok": True, "license": self._license, "quota": self._quota}

    @staticmethod
    def _parse_turn(data: Any) -> dict:
        if (isinstance(data, dict) and type(data.get("expires")) is int
                and isinstance(data.get("urls"), list) and 0 < len(data["urls"]) <= 8
                and all(isinstance(u, str) and u.startswith(("turn:", "turns:")) for u in data["urls"])
                and all(isinstance(data.get(k), str) and data[k] for k in ("username", "credential"))):
            return data
        return {}

    def status(self) -> dict[str, Any]:
        dev_id, dev_name = ensure_device_identity()
        cfg = db.get_global_config()
        with self._lock:
            public_base = f"{self._relay_http_base}/d/{dev_id}" if (self._connected and self._relay_http_base) else ""
            pin = (cfg.mobile_pin or "").strip()
            mobile_url = f"{public_base}/mobile" + ("?" + urlencode({"pin":pin}) if pin else "") if public_base else ""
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
                "stream_proxy": bool(self._connected and self._stream_proxy),
                "relay_floor": bool(self._connected and self._quota.get("floor")),
                "relay_quota": dict(self._quota) if self._connected and self._quota else None,
                "relay_license": dict(self._license) if self._connected and self._license else None,
            }

    def get_mobile_url(self) -> Optional[str]:
        st = self.status()
        return st["mobile_url"] if st["connected"] and st["mobile_url"] else None

    def start(self, relay_url: Optional[str] = None, secret: Optional[str] = None) -> dict[str, Any]:
        dev_id, dev_name = ensure_device_identity()
        cfg = db.get_global_config()
        official_url, official_secret = official_relay_config()
        target_url = (relay_url if relay_url is not None else (cfg.cloud_relay_url or official_url)).strip().rstrip("/")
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

        # Auto-generate 6-digit PIN when exposing to cloud relay for security!
        effective_secret = secret if secret is not None else (cfg.cloud_relay_secret or official_secret)
        changed = False
        if cfg.cloud_relay_url != target_url:
            cfg.cloud_relay_url = target_url
            changed = True
        if secret is not None and cfg.cloud_relay_secret != secret:
            cfg.cloud_relay_secret = secret
            changed = True
        elif not (cfg.cloud_relay_secret or "").strip() and official_secret and target_url == official_url.rstrip("/"):
            cfg.cloud_relay_secret = official_secret
            changed = True
        if not (cfg.mobile_pin or "").strip():
            cfg.mobile_pin = f"{secrets.randbelow(900000) + 100000}"
            changed = True
        if changed:
            db.save_global_config(cfg)

        with self._lock:
            self._stop_locked()
            self._stop_ev = threading.Event()
            self._relay_ws_url = target_url
            self._relay_http_base = _ws_to_http_base(target_url)
            self._device_id = dev_id
            self._device_name = dev_name
            self._last_error = ""
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(target_url, dev_id, dev_name, effective_secret or "", self._stop_ev),
                daemon=True,
                name="AutoForgeCloudRelay",
            )
            self._thread.start()

        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
        return self.status()

    def _stop_locked(self) -> None:
        self._stop_ev.set()
        loop = self._loop
        ws = self._ws
        if loop and ws and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(lambda: asyncio.create_task(ws.close()))
            except Exception:
                pass
        self._connected = False
        self._ws = self._loop = None
        self._events = None
        self._stun = []
        self._turn = {}
        self._quota = {}
        self._license = {}
        self._stream_proxy = False
        self._last_error = ""

    def forward_event(self, event_type: str, payload: dict[str, Any]) -> None:
        events = self._events
        if self._connected and events:
            events.post(event_type, payload)

    def _run_loop(self, *args) -> None:
        asyncio.run(self._connect_forever(*args))

    async def _connect_forever(self, base_ws_url: str, dev_id: str, dev_name: str, secret: str,
                               stop: threading.Event) -> None:
        import websockets

        qs = urlencode({"name": dev_name})
        full_ws = f"{base_ws_url}/{dev_id}?{qs}"
        headers = {"X-Runfold-Relay-Key": secret} if secret else None

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{SERVER_PORT}", timeout=30.0, trust_env=False) as http_client:
            delay = 1
            while not stop.is_set():
                events = None
                stream_tasks: set[asyncio.Task] = set()
                try:
                    async with websockets.connect(full_ws, additional_headers=headers, open_timeout=10,
                                                  ping_interval=20, ping_timeout=15, max_size=16 * 1024 * 1024) as ws:
                        with self._lock:
                            if stop.is_set():
                                return
                            self._loop = asyncio.get_running_loop()
                            self._ws = ws
                        registration = json.loads(await asyncio.wait_for(ws.recv(), 10))
                        if registration.get("type") != "registered" or registration.get("device_id") != dev_id:
                            raise ValueError("registration")
                        with self._lock:
                            if stop.is_set():
                                return
                            self._stun = self._parse_stun(registration.get("stun"))
                            self._turn = self._parse_turn(registration.get("turn"))
                            self._quota = self._parse_quota(registration.get("quota"))
                            self._license = self._parse_license(registration.get("license"))
                            self._stream_proxy = bool(registration.get("stream_proxy"))
                            events = MobileOutbox(ws.send, ws.close, relayed=True)
                            self._events = events
                            self._connected = True
                            self._connected_at = time.time()
                            self._last_error = ""
                        delay = 1
                        refresh = time.monotonic() + 300
                        while not stop.is_set():
                            if time.monotonic() >= refresh:
                                await ws.send('{"type":"ping"}')
                                refresh = time.monotonic() + 300
                            try:
                                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                            except asyncio.TimeoutError:
                                continue
                            if stop.is_set():
                                break
                            try:
                                msg = json.loads(raw)
                            except Exception:
                                continue
                            mtype = msg.get("type")
                            if mtype == "pong":
                                with self._lock:
                                    if not stop.is_set():
                                        if "stun" in msg:
                                            self._stun = self._parse_stun(msg.get("stun"))
                                        self._turn = self._parse_turn(msg.get("turn"))
                                        if "quota" in msg:
                                            self._quota = self._parse_quota(msg.get("quota"))
                                        if "license" in msg:
                                            self._license = self._parse_license(msg.get("license"))
                            elif mtype == "http_req":
                                asyncio.create_task(self._handle_http_req(ws, http_client, msg))
                            elif mtype == "open_stream":
                                sid = str(msg.get("stream_id") or "")
                                if re.fullmatch(r"[a-f0-9]{16,64}", sid):
                                    task = asyncio.create_task(
                                        self._bridge_stream(base_ws_url, dev_id, sid, headers, stop)
                                    )
                                    stream_tasks.add(task)
                                    task.add_done_callback(stream_tasks.discard)
                except Exception as e:
                    with self._lock:
                        if stop.is_set():
                            return
                        if isinstance(e, ValueError):
                            self._last_error = "设备注册未通过，请检查中继版本和设备标识"
                        elif "403" in str(e) or "4403" in str(e):
                            self._last_error = "中继认证失败，请检查中继密钥和服务版本"
                        else:
                            self._last_error = "中继连接中断，请检查地址、网络或代理，正在重连"
                finally:
                    for task in list(stream_tasks):
                        task.cancel()
                    if stream_tasks:
                        await asyncio.gather(*stream_tasks, return_exceptions=True)
                    with self._lock:
                        if not stop.is_set():
                            self._connected = False
                            self._stun = []
                            self._turn = {}
                            self._quota = {}
                            self._license = {}
                            self._stream_proxy = False
                            self._ws = None
                            self._events = None
                    if events:
                        await events.close()
                await asyncio.to_thread(stop.wait, delay)
                delay = min(30, delay * 2)

    async def _bridge_stream(self, base_ws_url: str, dev_id: str, stream_id: str,
                             headers: dict[str, str] | None, stop: threading.Event) -> None:
        """Open a dedicated binary WS tunnel for a single remote desktop session."""
        import websockets

        stream_base = (
            base_ws_url[:-len("/ws/device")]
            if base_ws_url.endswith("/ws/device")
            else base_ws_url.rsplit("/", 2)[0]
        )
        relay_stream_url = f"{stream_base}/ws/stream/{dev_id}/{stream_id}"
        local_stream_url = f"ws://127.0.0.1:{SERVER_PORT}/api/remote/stream"
        try:
            async with websockets.connect(
                relay_stream_url,
                additional_headers=headers,
                open_timeout=8,
                ping_interval=20,
                ping_timeout=15,
                compression=None,
                max_size=16 * 1024 * 1024,
            ) as relay_ws, websockets.connect(
                local_stream_url,
                open_timeout=5,
                ping_interval=None,
                compression=None,
                proxy=None,
                max_size=16 * 1024 * 1024,
            ) as local_ws:
                async def pipe(src: Any, dst: Any) -> None:
                    while not stop.is_set():
                        frame = await src.recv()
                        await dst.send(frame)

                t1 = asyncio.create_task(pipe(relay_ws, local_ws))
                t2 = asyncio.create_task(pipe(local_ws, relay_ws))
                try:
                    await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
                finally:
                    t1.cancel()
                    t2.cancel()
                    await asyncio.gather(t1, t2, return_exceptions=True)
        except Exception:
            pass

    async def _handle_http_req(self, ws: Any, client: httpx.AsyncClient, msg: dict[str, Any]) -> None:
        req_id = msg.get("req_id", "")
        method = str(msg.get("method", "GET")).upper()
        path = str(msg.get("path", "/"))
        if not path.startswith("/") or path.startswith("//") or "\\" in path:
            return
        query = str(msg.get("query", ""))
        url = f"{path}?{query}" if query else path
        headers = dict(msg.get("headers") or {})
        headers["X-Runfold-Relayed"] = "1"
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
