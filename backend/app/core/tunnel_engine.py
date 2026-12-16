from __future__ import annotations

import hashlib
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote
from typing import Any, Optional

import httpx

from app.config import BUNDLE_DIR, DATA_DIR, PROJECT_ROOT, SERVER_PORT, get_lan_ips
from app.database import db

_TRYCF_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
CLOUDFLARED_CANDIDATES = [
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\cloudflared\cloudflared.exe"),
]


def find_cloudflared() -> Optional[str]:
    # 1. Pre-bundled inside Runfold frozen installer (_internal/bin/cloudflared.exe)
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
    existing = find_cloudflared()
    if existing:
        return existing
    if os.name != "nt":
        raise RuntimeError("未检测到 cloudflared，请先安装穿透组件")
    target = DATA_DIR / "bin" / "cloudflared.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    # Never launch an executable from a mirror or one verified by size alone.
    part = target.with_suffix(f".{secrets.token_hex(8)}.part")
    try:
        with httpx.Client(timeout=httpx.Timeout(12, read=40), follow_redirects=True) as client:
            release = client.get("https://api.github.com/repos/cloudflare/cloudflared/releases/latest")
            release.raise_for_status()
            asset = next(a for a in release.json()["assets"] if a["name"] == "cloudflared-windows-amd64.exe")
            url = asset["browser_download_url"]
            if not url.startswith("https://github.com/cloudflare/cloudflared/releases/download/"):
                raise ValueError()
            digest = hashlib.sha256()
            with client.stream("GET", url) as resp, part.open("xb") as output:
                resp.raise_for_status()
                for chunk in resp.iter_bytes(chunk_size=65536):
                    digest.update(chunk)
                    output.write(chunk)
            if "sha256:" + digest.hexdigest() != asset.get("digest") or part.stat().st_size < 5_000_000:
                raise RuntimeError("穿透组件校验未通过，请重新安装完整版")
            part.replace(target)
        return str(target)
    except (httpx.HTTPError, ValueError, KeyError, StopIteration, TypeError) as exc:
        raise RuntimeError("缺少穿透组件，无法从 GitHub 获取官方版本。请重装完整版或安装 cloudflared") from exc
    finally:
        part.unlink(missing_ok=True)


PROBE_ID = secrets.token_hex(16)


def _reachable(base: str) -> bool | None:
    """True for this instance, False for mismatches, None for transient outages."""
    try:
        response = httpx.get(base + "/api/health/tunnel", params={"probe": secrets.token_hex(6)},
                             timeout=httpx.Timeout(6, connect=4), trust_env=False,
                             headers={"Cache-Control": "no-cache"}, follow_redirects=False)
        if response.status_code in (408, 429) or response.status_code >= 500:
            return None
        return response.status_code == 200 and response.json() == {"instance": PROBE_ID}
    except httpx.HTTPError:
        return None
    except ValueError:
        return False


_RATE_LIMIT = "Cloudflare 临时隧道申请受限（HTTP 429），将自动重试。也可使用同一 Wi-Fi、固定域名或云中继"


def _diagnose(line: str) -> str:
    text = line.lower()
    if re.search(r"\b429\b|too many requests|rate limit exceeded", text):
        return _RATE_LIMIT
    if "flag provided but not defined" in text or "incorrect usage" in text:
        return "穿透组件不支持当前启动参数，请更新 cloudflared"
    if "lookup" in text or "no such host" in text or "dns" in text:
        return "节点域名解析失败，请检查 DNS 和网络连接"
    if "token" in text or "unauthorized" in text:
        return "固定隧道认证失败，请核对 Token 和域名"
    if "x509" in text or "certificate" in text:
        return "证书校验失败，请检查系统时间和网络代理"
    if "config.yaml" in text or "config.yml" in text:
        return "检测到 cloudflared 配置冲突，请检查用户目录的 .cloudflared 配置"
    if "quick tunnel" in text or "api.trycloudflare.com" in text:
        code = re.search(r"\b[45]\d\d\b", text)
        return "临时域名申请失败" + (f"（HTTP {code[0]}）" if code else "，请检查 HTTPS 连接")
    return "公网节点未响应，请检查网络是否允许连接 Cloudflare 的 UDP 或 TCP 7844 端口"


class TunnelManager:
    """One cancellable worker owns startup, URL validation and reconnects."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._stop.set()
        self._proc: Optional[subprocess.Popen] = None
        self._public_url = self._error = self._protocol = ""
        self._phase = "off"
        self._started_at = 0.0
        self._retry_at = 0.0
        self._wake = threading.Event()
        self._preferred = "auto"
        self._limited_until = 0.0
        self._limit_count = 0

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict[str, Any]:
        cfg = db.get_global_config()
        with self._lock:
            running = self.is_running()
            ready = running and self._phase in ("ready", "rechecking")
            fixed = bool((cfg.cloudflare_tunnel_token or "").strip())
            return {
                "enabled": not self._stop.is_set(), "running": running, "ready": ready,
                "phase": self._phase, "protocol": self._protocol,
                "rate_limited": self._phase == "retrying" and self._error == _RATE_LIMIT,
                "retry_in": max(0, math.ceil(self._retry_at - time.monotonic())),
                "public_url": self._public_url if ready else "",
                "mode": "fixed_token" if fixed else "quick",
                "auto_start": bool(cfg.auto_start_tunnel), "has_fixed_token": fixed,
                "cloudflared_installed": bool(find_cloudflared()), "error": self._error,
                "uptime_sec": int(time.monotonic() - self._started_at) if ready else 0,
            }

    def start(self, port: int = SERVER_PORT, timeout_sec: float = 35, persist: bool = True) -> dict[str, Any]:
        with self._lock:
            cfg = db.get_global_config()
            if not cfg.mobile_pin.strip() or (persist and not cfg.auto_start_tunnel):
                if not cfg.mobile_pin.strip():
                    cfg.mobile_pin = f"{secrets.randbelow(900000) + 100000}"
                    cfg.mobile_pin_auto = True
                if persist:
                    cfg.auto_start_tunnel = True
                db.save_global_config(cfg)
            if self._stop.is_set():
                self._stop = threading.Event()
                self._wake = threading.Event()
                self._phase, self._error = "starting", ""
                threading.Thread(target=self._worker, args=(self._stop, port, timeout_sec),
                                 name="RunfoldTunnel", daemon=True).start()
        return self.status()

    def check_now(self) -> None:
        """Wake the current worker without starting a second tunnel or changing the URL."""
        with self._lock:
            if self._error == _RATE_LIMIT and time.monotonic() < self._limited_until:
                return
            if not self._stop.is_set() and self._phase in ("verifying", "rechecking", "ready", "retrying"):
                self._wake.set()

    def restore_on_boot(self, port: int = SERVER_PORT) -> None:
        if db.get_global_config().auto_start_tunnel:
            self.start(port, persist=False)

    def _worker(self, stop: threading.Event, port: int, timeout: float) -> None:
        failures = 0
        protocol = self._preferred
        while not stop.is_set():
            try:
                self._attempt(stop, port, timeout, protocol)
                return
            except Exception as exc:
                with self._lock:
                    if stop.is_set():
                        return
                    if self._started_at:
                        failures = 0
                    # A delayed local API during boot says nothing about UDP reachability.
                    if self._proc is not None and self._error != _RATE_LIMIT:
                        protocol = "http2" if self._protocol in ("auto","quic") else "auto"
                    self._terminate()
                    delay = min(60, 2 ** min(failures, 6))
                    if isinstance(exc, PermissionError):
                        reason = "系统拒绝运行穿透组件，请检查应用权限及安全软件记录"
                    elif isinstance(exc, RuntimeError):
                        reason = str(exc)
                    else:
                        reason = "无法启动穿透组件，请检查安装文件与数据目录权限"
                    if reason == _RATE_LIMIT:
                        # A 429 precedes QUIC/TCP negotiation. Re-opening the
                        # panel or toggling the tunnel must not hammer the API.
                        now = time.monotonic()
                        if self._limited_until <= now:
                            self._limited_until = now + min(900, 60 * 2 ** min(self._limit_count, 4))
                            self._limit_count += 1
                        delay = self._limited_until - now
                        self._wake.clear()
                    self._phase, self._error = "retrying", reason
                    self._retry_at = time.monotonic() + delay
                    wake = self._wake
                    failures += 1
                wake.wait(delay)
                wake.clear()

    def _attempt(self, stop: threading.Event, port: int, timeout: float, protocol: str) -> None:
        with self._lock:
            if stop.is_set():
                return
            self._phase, self._error, self._retry_at = "starting", "", 0.0
            wake = self._wake
        local = f"http://127.0.0.1:{port}"
        if not _reachable(local):
            raise RuntimeError("电脑本机服务尚未就绪，请确认 Runfold 已启动")
        cfg = db.get_global_config()
        if not cfg.mobile_pin.strip():
            raise RuntimeError("请先配置手机访问口令")
        token = cfg.cloudflare_tunnel_token.strip()
        if not token and time.monotonic() < self._limited_until:
            raise RuntimeError(_RATE_LIMIT)
        fixed = cfg.public_base_url.strip().rstrip("/") if token else ""
        if token and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", fixed):
            raise RuntimeError("请在远程设置填写固定隧道对应的 HTTPS 域名")
        exe = ensure_cloudflared()
        env = os.environ.copy()
        env.pop("TUNNEL_TOKEN", None)
        cmd = [exe, "tunnel", "--no-autoupdate", "--protocol", protocol]
        if token:
            env["TUNNEL_TOKEN"] = token
            cmd.append("run")
        else:
            cmd.extend(["--url", local])
        with self._lock:
            if stop.is_set():
                return
            self._phase, self._error, self._protocol = "registering", "", protocol
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, env=env, creationflags=_NO_WIN)
            self._proc = proc
        ready = threading.Event()
        reader = threading.Thread(target=self._watch_stream, args=(proc, fixed, ready), daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        while not stop.is_set():
            exit_code = proc.poll()
            if exit_code is not None:
                # The process can exit before its last diagnostic is read.
                reader.join(timeout=1)
                raise RuntimeError(self._error or f"穿透组件已退出（退出码 {exit_code}），请检查组件和网络配置")
            if time.monotonic() >= deadline:
                raise RuntimeError(self._error or "等待穿透注册超时，请检查网络后重试")
            if ready.wait(.25):
                break
        with self._lock:
            if stop.is_set():
                return
            self._limit_count = 0
            self._limited_until = 0.0
            self._phase, self._error = "verifying", ""
            base = self._public_url
        failures = 0
        first_check = time.monotonic()
        while not stop.is_set():
            if proc.poll() is not None:
                raise RuntimeError("穿透进程已退出")
            ok = _reachable(base)
            with self._lock:
                if stop.is_set():
                    return
                if ok:
                    if not self._started_at:
                        self._started_at = time.monotonic()
                    self._preferred = "http2" if self._protocol == "http2" else "auto"
                    self._phase, self._error, failures = "ready", "", 0
                    delay = 30
                else:
                    failures += 1
                    # A timeout is not a different PC. Preserve a previously
                    # verified link through two transient failures only.
                    grace = ok is None and self._phase in ("ready", "rechecking") and failures <= 2
                    self._phase = "rechecking" if grace else "verifying"
                    if ok is False:
                        self._error = "公网地址未返回本机标识，已暂停分享该地址，请检查域名和转发端口"
                    elif grace:
                        self._error = "公网回连暂时超时，正在复查原地址"
                    else:
                        self._error = "公网回连未通过，正在等待域名解析或线路恢复"
                    delay = min(8, 2 ** min(3, failures-1))
                    if failures >= 6 and (self._started_at or time.monotonic()-first_check >= 45):
                        raise RuntimeError(self._error)
                until = time.monotonic() + delay
                self._retry_at = 0.0 if ok else until
            while not stop.is_set() and proc.poll() is None:
                remaining = until - time.monotonic()
                if remaining <= 0 or wake.wait(min(.5, remaining)):
                    wake.clear()
                    break

    def _watch_stream(self, proc: subprocess.Popen, fixed: str, ready: threading.Event) -> None:
        url, registered = fixed, False
        try:
            for line in proc.stdout:
                with self._lock:
                    if self._proc is not proc:
                        return
                    if not url and "api.trycloudflare.com" not in line and (match := _TRYCF_RE.search(line)):
                        url = match.group(0)
                    if "registered tunnel connection" in line.lower():
                        registered = True
                        if mode := re.search(r"protocol=(quic|http2)", line):
                            self._protocol = mode.group(1)
                    if registered and url and not ready.is_set():
                        self._public_url, self._error = url, ""
                        ready.set()
                    elif not ready.is_set() and self._error != _RATE_LIMIT and re.search(
                            r"\b(?:ERR|error|fatal|failed|failure)\b|too many requests|incorrect usage|flag provided", line, re.I):
                        self._error = _diagnose(line)
        finally:
            proc.stdout.close()

    def _terminate(self) -> None:
        proc, self._proc = self._proc, None
        self._started_at = self._retry_at = 0.0
        self._public_url = self._protocol = ""
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass

    def stop(self, persist: bool = True) -> dict[str, Any]:
        with self._lock:
            self._stop.set()
            self._wake.set()
            self._terminate()
            self._phase, self._error = "off", ""
            if persist:
                cfg = db.get_global_config()
                if cfg.auto_start_tunnel:
                    cfg.auto_start_tunnel = False
                    db.save_global_config(cfg)
        return self.status()

    def get_best_mobile_url(self) -> tuple[str, str]:
        """Returns (mobile_url_with_pin, mode: 'tunnel' | 'custom_public' | 'lan')."""
        cfg = db.get_global_config()
        pin = (cfg.mobile_pin or "").strip()
        suffix = f"/mobile?pin={quote(pin, safe='')}" if pin else "/mobile"

        custom = (cfg.public_base_url or "").strip().rstrip("/")
        st = self.status()
        if st["ready"] and st["public_url"].startswith("http"):
            return f"{st['public_url']}{suffix}", "tunnel"

        if custom and not st["has_fixed_token"] and not st["enabled"]:
            return f"{custom}{suffix}", "custom_public"

        ip = get_lan_ips()[0]
        return f"http://{ip}:{SERVER_PORT}{suffix}", "lan"


tunnel_manager = TunnelManager()
