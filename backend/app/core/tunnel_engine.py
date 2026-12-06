from __future__ import annotations
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

from app.config import SERVER_PORT, get_lan_ips
from app.database import db

_TRYCF_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

CLOUDFLARED_CANDIDATES = [
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\cloudflared\cloudflared.exe"),
]


def find_cloudflared() -> Optional[str]:
    found = shutil.which("cloudflared")
    if found:
        return found
    for p in CLOUDFLARED_CANDIDATES:
        if Path(p).is_file():
            return p
    return None


class TunnelManager:
    """Manages an optional Cloudflare Quick Tunnel so the Mobile App works over 4G/5G cellular anywhere."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._public_url: str = ""
        self._error: str = ""
        self._started_at: Optional[float] = None
        self._url_event = threading.Event()

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running:
                self._public_url = ""
            return {
                "running": running,
                "public_url": self._public_url if running else "",
                "cloudflared_installed": bool(find_cloudflared()),
                "error": self._error,
                "uptime_sec": int(time.time() - self._started_at) if (running and self._started_at) else 0,
            }

    def start(self, port: int = SERVER_PORT, timeout_sec: float = 18.0) -> dict[str, Any]:
        with self._lock:
            if self.is_running() and self._public_url:
                return self.status()
            exe = find_cloudflared()
            if not exe:
                self._error = "未检测到 cloudflared.exe，请安装 Cloudflare Tunnel 或在配置中填写自有公网域名。"
                raise RuntimeError(self._error)

            # Security first: auto-generate a 6-digit PIN if none configured before exposing to public internet!
            cfg = db.get_global_config()
            if not (cfg.mobile_pin or "").strip():
                cfg.mobile_pin = f"{secrets.randbelow(900000) + 100000}"
                db.save_global_config(cfg)

            self._stop_locked()
            self._error = ""
            self._public_url = ""
            self._url_event.clear()

            cmd = [
                exe,
                "tunnel",
                "--url",
                f"http://127.0.0.1:{port}",
                "--protocol",
                "http2",
                "--no-autoupdate",
            ]
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
                bufsize=1,
            )
            self._started_at = time.time()
            threading.Thread(target=self._watch_stream, args=(self._proc.stdout,), daemon=True).start()

        self._url_event.wait(timeout=timeout_sec)
        st = self.status()
        if not st["running"]:
            raise RuntimeError(self._error or "公网穿透进程意外退出，请检查网络连接。")
        if not st["public_url"]:
            raise RuntimeError("等待公网 HTTPS 地址超时，请稍后重试或检查网络是否可访问 Cloudflare。")
        return st

    def _watch_stream(self, stream: Any) -> None:
        if not stream:
            return
        try:
            for line in stream:
                m = _TRYCF_RE.search(line)
                if m:
                    with self._lock:
                        self._public_url = m.group(0).rstrip("/")
                    self._url_event.set()
                elif "ERR" in line and not self._public_url:
                    with self._lock:
                        self._error = line.strip()[-180:]
        except Exception:
            pass

    def _stop_locked(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        self._proc = None
        self._public_url = ""
        self._started_at = None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
        return self.status()

    def get_best_mobile_url(self) -> tuple[str, str]:
        """Returns (mobile_url_with_pin, mode: 'tunnel' | 'custom_public' | 'lan')."""
        cfg = db.get_global_config()
        pin = (cfg.mobile_pin or "").strip()
        suffix = f"/mobile?pin={pin}" if pin else "/mobile"

        st = self.status()
        if st["running"] and st["public_url"]:
            return f"{st['public_url']}{suffix}", "tunnel"

        custom = (cfg.public_base_url or "").strip().rstrip("/")
        if custom:
            return f"{custom}{suffix}", "custom_public"

        ip = get_lan_ips()[0]
        return f"http://{ip}:{SERVER_PORT}{suffix}", "lan"


tunnel_manager = TunnelManager()
