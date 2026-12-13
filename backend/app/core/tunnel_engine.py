from __future__ import annotations

import hashlib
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
    # 1. Pre-bundled inside Runfold Studio frozen installer (_internal/bin/cloudflared.exe)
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


def _reachable(base: str) -> bool:
    """An address is usable only if it routes back to this exact instance."""
    try:
        response = httpx.get(base + "/api/health/tunnel", timeout=5, trust_env=False,
                             headers={"Cache-Control": "no-cache"}, follow_redirects=False)
        return response.status_code == 200 and response.json() == {"instance": PROBE_ID}
    except (httpx.HTTPError, ValueError):
        return False


def _diagnose(line: str) -> str:
    text = line.lower()
    if "lookup" in text or "no such host" in text or "dns" in text:
        return "节点域名解析失败，请检查 DNS 和网络连接"
    if "token" in text or "unauthorized" in text:
        return "固定隧道认证失败，请核对 Token 和域名"
    if "x509" in text or "certificate" in text:
        return "证书校验失败，请检查系统时间和网络代理"
    if "config.yaml" in text or "config.yml" in text:
        return "检测到 cloudflared 配置冲突，请检查用户目录的 .cloudflared 配置"
    if "429" in text or "too many" in text:
        return "临时隧道服务限流，请稍后再试或使用固定域名"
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

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict[str, Any]:
        cfg = db.get_global_config()
        with self._lock:
            running = self.is_running()
            ready = running and self._phase == "ready"
            fixed = bool((cfg.cloudflare_tunnel_token or "").strip())
            return {
                "enabled": not self._stop.is_set(), "running": running, "ready": ready,
                "phase": self._phase, "protocol": self._protocol,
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
                if persist:
                    cfg.auto_start_tunnel = True
                db.save_global_config(cfg)
            if self._stop.is_set():
                self._stop = threading.Event()
                self._phase, self._error = "starting", ""
                threading.Thread(target=self._worker, args=(self._stop, port, timeout_sec),
                                 name="RunfoldTunnel", daemon=True).start()
        return self.status()

    def restore_on_boot(self, port: int = SERVER_PORT) -> None:
        if db.get_global_config().auto_start_tunnel:
            self.start(port, persist=False)

    def _worker(self, stop: threading.Event, port: int, timeout: float) -> None:
        failures = 0
        while not stop.is_set():
            try:
                self._attempt(stop, port, timeout, "http2" if failures % 2 else "auto")
                return
            except Exception as exc:
                with self._lock:
                    if stop.is_set():
                        return
                    if self._phase == "ready":
                        failures = 0
                    self._terminate()
                    delay = min(60, 4 * 2 ** min(failures, 4))
                    if isinstance(exc, PermissionError):
                        reason = "系统拒绝运行穿透组件，请检查应用权限及安全软件记录"
                    elif isinstance(exc, RuntimeError):
                        reason = str(exc)
                    else:
                        reason = "无法启动穿透组件，请检查安装文件与数据目录权限"
                    self._phase, self._error = "retrying", f"{reason}。{delay} 秒后重试"
                    failures += 1
                stop.wait(delay)

    def _attempt(self, stop: threading.Event, port: int, timeout: float, protocol: str) -> None:
        with self._lock:
            if stop.is_set():
                return
            self._phase = "starting"
        local = f"http://127.0.0.1:{port}"
        if not _reachable(local):
            raise RuntimeError("电脑本机服务尚未就绪，请确认 Runfold 已启动")
        cfg = db.get_global_config()
        if not cfg.mobile_pin.strip():
            raise RuntimeError("请先配置手机访问口令")
        token = cfg.cloudflare_tunnel_token.strip()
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
        threading.Thread(target=self._watch_stream, args=(proc, fixed, ready), daemon=True).start()
        deadline = time.monotonic() + timeout
        while not stop.is_set():
            if proc.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(self._error or "穿透注册失败，请检查组件版本与 7844 端口出站连接")
            if ready.wait(.25):
                break
        with self._lock:
            if stop.is_set():
                return
            self._phase, self._error = "verifying", ""
            base = self._public_url
        failures = 0
        while not stop.is_set():
            if proc.poll() is not None:
                raise RuntimeError("穿透进程已退出")
            ok = _reachable(base)
            with self._lock:
                if stop.is_set():
                    return
                if ok:
                    if self._phase != "ready":
                        self._started_at = time.monotonic()
                    self._phase, self._error, failures = "ready", "", 0
                else:
                    failures += 1
                    self._phase = "verifying"
                    self._error = "已注册，公网回连尚未通过，请检查域名、代理或隧道目标端口"
                    if failures >= 5:
                        raise RuntimeError(self._error)
            # Allow short DNS propagation delays without rotating the quick URL.
            until = time.monotonic() + (45 if ok else 4)
            while time.monotonic() < until and proc.poll() is None and not stop.wait(.5):
                pass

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
                    elif "ERR" in line and not ready.is_set():
                        self._error = _diagnose(line)
        finally:
            proc.stdout.close()

    def _terminate(self) -> None:
        proc, self._proc = self._proc, None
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
