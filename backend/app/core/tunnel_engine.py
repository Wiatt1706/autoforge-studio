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

import httpx

from app.config import BUNDLE_DIR, DATA_DIR, PROJECT_ROOT, SERVER_PORT, get_lan_ips
from app.database import db

_TRYCF_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_CLOUDFLARED_DL_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

CLOUDFLARED_CANDIDATES = [
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\cloudflared\cloudflared.exe"),
]


def find_cloudflared() -> Optional[str]:
    # 1. Pre-bundled inside AutoForge Studio frozen installer (_internal/bin/cloudflared.exe)
    bundled_candidates = [
        BUNDLE_DIR / "bin" / "cloudflared.exe",
        PROJECT_ROOT / "packaging" / "bin" / "cloudflared.exe",
        DATA_DIR / "bin" / "cloudflared.exe",
    ]
    for p in bundled_candidates:
        if p.is_file() and p.stat().st_size > 1_000_000:
            return str(p)
    found = shutil.which("cloudflared")
    if found:
        return found
    for raw in CLOUDFLARED_CANDIDATES:
        if Path(raw).is_file():
            return raw
    return None


def ensure_cloudflared() -> str:
    """Return bundled/installed cloudflared.exe, or auto-download cleanly into DATA_DIR/bin on demand."""
    existing = find_cloudflared()
    if existing:
        return existing
    if os.name != "nt":
        raise RuntimeError("未检测到 cloudflared，请先安装 cloudflared")
    target_dir = DATA_DIR / "bin"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "cloudflared.exe"
    part = target_dir / "cloudflared.exe.part"
    urls = [
        _CLOUDFLARED_DL_URL,
        f"https://gh-proxy.com/{_CLOUDFLARED_DL_URL}",
    ]
    last_err = ""
    for url in urls:
        try:
            with httpx.Client(timeout=httpx.Timeout(15.0, read=90.0), follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    if resp.status_code != 200:
                        last_err = f"HTTP {resp.status_code}"
                        continue
                    with open(part, "wb") as f:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            if chunk:
                                f.write(chunk)
            if part.stat().st_size > 5_000_000:
                if target.exists():
                    target.unlink()
                part.replace(target)
                return str(target)
        except Exception as e:
            last_err = str(e)[:120]
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
    raise RuntimeError(f"未内置且自动下载穿透组件失败 ({last_err})，请检查网络连接或重装最新完整安装包。")


class TunnelManager:
    """
    Production-grade Cloudflare Tunnel Manager with:
      - Zero-dependency bundled cloudflared.exe (works out of the box on ANY fresh Windows PC!)
      - SQLite reboot persistence (`auto_start_tunnel=True` survives shutdown/reboot!)
      - Auto-reconnect watchdog (waits for Wi-Fi after Windows boot & auto-recovers after PC sleep/network drops)
      - Optional Cloudflare Fixed Named Tunnel Token (`cloudflare_tunnel_token`) for a 100% permanent domain
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._public_url: str = ""
        self._mode: str = "quick"  # quick | fixed_token
        self._error: str = ""
        self._started_at: Optional[float] = None
        self._url_event = threading.Event()
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None
        self._desired_on: bool = False

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict[str, Any]:
        cfg = db.get_global_config()
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running:
                self._public_url = ""
            effective_url = self._public_url if running else ""
            if running and self._mode == "fixed_token" and not effective_url:
                effective_url = (cfg.public_base_url or "").strip().rstrip("/")
            return {
                "running": running,
                "public_url": effective_url,
                "mode": self._mode if running else ("fixed_token" if (cfg.cloudflare_tunnel_token or "").strip() else "quick"),
                "auto_start": bool(cfg.auto_start_tunnel),
                "has_fixed_token": bool((cfg.cloudflare_tunnel_token or "").strip()),
                "cloudflared_installed": bool(find_cloudflared()),
                "error": self._error,
                "uptime_sec": int(time.time() - self._started_at) if (running and self._started_at) else 0,
            }

    def _spawn_once(self, port: int = SERVER_PORT, timeout_sec: float = 20.0) -> dict[str, Any]:
        exe = ensure_cloudflared()
        cfg = db.get_global_config()
        if not (cfg.mobile_pin or "").strip():
            cfg.mobile_pin = f"{secrets.randbelow(900000) + 100000}"
            db.save_global_config(cfg)

        token = (cfg.cloudflare_tunnel_token or "").strip()
        fixed_domain = (cfg.public_base_url or "").strip().rstrip("/")

        with self._lock:
            self._stop_proc_locked()
            self._error = ""
            self._public_url = ""
            self._url_event.clear()

            if token:
                self._mode = "fixed_token"
                cmd = [exe, "tunnel", "--no-autoupdate", "run", "--token", token]
            else:
                self._mode = "quick"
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
                creationflags=_NO_WIN,
            )
            self._started_at = time.time()
            threading.Thread(
                target=self._watch_stream,
                args=(self._proc.stdout, self._mode, fixed_domain),
                daemon=True,
            ).start()

        self._url_event.wait(timeout=timeout_sec)
        st = self.status()
        if not st["running"]:
            raise RuntimeError(self._error or "公网穿透进程意外退出，请检查网络连接。")
        if self._mode == "quick" and not st["public_url"]:
            raise RuntimeError("等待公网 HTTPS 地址超时，请稍后重试或检查网络是否可访问 Cloudflare。")
        return st

    def start(self, port: int = SERVER_PORT, timeout_sec: float = 20.0, persist: bool = True) -> dict[str, Any]:
        if persist:
            cfg = db.get_global_config()
            if not cfg.auto_start_tunnel:
                cfg.auto_start_tunnel = True
                db.save_global_config(cfg)
        with self._lock:
            self._desired_on = True
            if self.is_running() and (self._public_url or self._mode == "fixed_token"):
                self._ensure_watchdog_locked(port)
                return self.status()

        st = self._spawn_once(port=port, timeout_sec=timeout_sec)
        with self._lock:
            self._ensure_watchdog_locked(port)
        return st

    def restore_on_boot(self, port: int = SERVER_PORT) -> None:
        """Non-blocking startup hook: automatically restores persisted 4G/5G tunnel even if Wi-Fi is still connecting."""
        try:
            cfg = db.get_global_config()
            if not (cfg.auto_start_tunnel or (cfg.cloudflare_tunnel_token or "").strip()):
                return
        except Exception:
            return
        with self._lock:
            self._desired_on = True
            self._ensure_watchdog_locked(port)

    def _ensure_watchdog_locked(self, port: int) -> None:
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop,
            args=(port,),
            daemon=True,
            name="AutoForgeTunnelWatchdog",
        )
        self._watchdog_thread.start()

    def _watchdog_loop(self, port: int) -> None:
        backoff = 4.0
        while not self._watchdog_stop.is_set():
            if not self._desired_on:
                break
            if not self.is_running():
                try:
                    self._spawn_once(port=port, timeout_sec=22.0)
                    backoff = 5.0
                except Exception as e:
                    with self._lock:
                        self._error = f"断线重连中: {str(e)[:120]}"
                    self._watchdog_stop.wait(timeout=backoff)
                    backoff = min(30.0, backoff * 1.6)
                    continue
            self._watchdog_stop.wait(timeout=8.0)

    def _watch_stream(self, stream: Any, mode: str, fixed_domain: str) -> None:
        if not stream:
            return
        try:
            for line in stream:
                if mode == "fixed_token":
                    if "Registered tunnel connection" in line or "Connection " in line and "registered" in line.lower():
                        with self._lock:
                            self._public_url = fixed_domain or "已连接固定隧道"
                            self._error = ""
                        self._url_event.set()
                else:
                    m = _TRYCF_RE.search(line)
                    if m:
                        with self._lock:
                            self._public_url = m.group(0).rstrip("/")
                            self._error = ""
                        self._url_event.set()
                if "ERR" in line and not self._public_url:
                    with self._lock:
                        self._error = line.strip()[-180:]
        except Exception:
            pass

    def _stop_proc_locked(self) -> None:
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

    def stop(self, persist: bool = True) -> dict[str, Any]:
        if persist:
            try:
                cfg = db.get_global_config()
                if cfg.auto_start_tunnel:
                    cfg.auto_start_tunnel = False
                    db.save_global_config(cfg)
            except Exception:
                pass
        with self._lock:
            self._desired_on = False
            self._watchdog_stop.set()
            self._stop_proc_locked()
            self._error = ""
        return self.status()

    def get_best_mobile_url(self) -> tuple[str, str]:
        """Returns (mobile_url_with_pin, mode: 'tunnel' | 'custom_public' | 'lan')."""
        cfg = db.get_global_config()
        pin = (cfg.mobile_pin or "").strip()
        suffix = f"/mobile?pin={pin}" if pin else "/mobile"

        custom = (cfg.public_base_url or "").strip().rstrip("/")
        st = self.status()
        if st["running"] and st["public_url"].startswith("http"):
            return f"{st['public_url']}{suffix}", "tunnel"

        if custom:
            return f"{custom}{suffix}", "custom_public"

        ip = get_lan_ips()[0]
        return f"http://{ip}:{SERVER_PORT}{suffix}", "lan"


tunnel_manager = TunnelManager()
