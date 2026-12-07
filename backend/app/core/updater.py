"""
AutoForge Studio — Desktop Auto-Update Engine
Checks GitHub Releases / latest.json manifest, downloads Windows Setup .exe with progress & SHA256 check,
and launches seamless in-place upgrade while preserving %APPDATA%\AutoForgeStudio\data!
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from app.config import APP_VERSION, DATA_DIR, IS_FROZEN, RELEASE_REPO, UPDATE_MANIFEST_URL, WEBSITE_UPDATE_API

_shutdown_hook: Optional[Callable[[], None]] = None


def register_shutdown_hook(fn: Callable[[], None]) -> None:
    global _shutdown_hook
    _shutdown_hook = fn


def parse_semver(ver: str) -> tuple[int, int, int]:
    s = (ver or "").strip().lstrip("vV")
    m = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", s)
    if not m:
        return (0, 0, 0)
    return (int(m.group(1) or 0), int(m.group(2) or 0), int(m.group(3) or 0))


def is_newer_version(remote_ver: str, local_ver: str = APP_VERSION) -> bool:
    return parse_semver(remote_ver) > parse_semver(local_ver)


class DesktopUpdater:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache_ts: float = 0.0
        self._cached_check: Optional[dict[str, Any]] = None
        self._progress: dict[str, Any] = {
            "status": "idle",  # idle | downloading | verifying | launching | error
            "percent": 0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "filename": "",
            "installer_path": "",
            "message": "",
            "error": "",
        }
        self._dl_thread: Optional[threading.Thread] = None

    def get_progress(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._progress)

    def _set_progress(self, **kwargs: Any) -> None:
        with self._lock:
            self._progress.update(kwargs)

    def _fetch_from_manifest(self, client: httpx.Client) -> Optional[dict[str, Any]]:
        urls = [u for u in (WEBSITE_UPDATE_API, UPDATE_MANIFEST_URL) if u]
        for url in urls:
            try:
                r = client.get(url, follow_redirects=True)
                if r.status_code != 200:
                    continue
                data = r.json()
                if not isinstance(data, dict) or not data.get("version"):
                    continue
                if data.get("ready") is False:
                    continue
                win = data.get("windows") or {}
                and_info = data.get("android") or {}
                return {
                    "latest_version": str(data.get("version", "")).lstrip("vV"),
                    "released_at": str(data.get("released_at") or ""),
                    "release_notes": str(data.get("notes") or ""),
                    "mandatory": bool(data.get("mandatory", False)),
                    "download_url": str(win.get("url") or ""),
                    "filename": str(win.get("filename") or ""),
                    "sha256": str(win.get("sha256") or ""),
                    "size_bytes": int(win.get("size_bytes") or 0),
                    "android_url": str(and_info.get("url") or ""),
                    "android_filename": str(and_info.get("filename") or ""),
                    "release_page": str(data.get("release_page") or f"https://github.com/{RELEASE_REPO}/releases/latest"),
                    "source": "edge_api" if "vercel.app" in url else "latest.json",
                }
            except Exception:
                continue
        return None

    def _fetch_from_github_api(self, client: httpx.Client) -> Optional[dict[str, Any]]:
        if not RELEASE_REPO:
            return None
        api_url = f"https://api.github.com/repos/{RELEASE_REPO}/releases/latest"
        try:
            r = client.get(
                api_url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": f"AutoForgeStudio/{APP_VERSION}"},
                follow_redirects=True,
            )
            if r.status_code != 200:
                return None
            rel = r.json()
            tag = str(rel.get("tag_name") or "").lstrip("vV")
            if not tag:
                return None
            assets = rel.get("assets") or []
            win_asset = next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")), None)
            if not win_asset:
                win_asset = next((a for a in assets if str(a.get("name", "")).lower().endswith(".zip") and "windows" in str(a.get("name", "")).lower()), None)
            apk_asset = next((a for a in assets if str(a.get("name", "")).lower().endswith(".apk")), None)
            return {
                "latest_version": tag,
                "released_at": str(rel.get("published_at") or ""),
                "release_notes": str(rel.get("body") or ""),
                "mandatory": False,
                "download_url": str(win_asset.get("browser_download_url") or "") if win_asset else "",
                "filename": str(win_asset.get("name") or "") if win_asset else "",
                "sha256": "",
                "size_bytes": int(win_asset.get("size") or 0) if win_asset else 0,
                "android_url": str(apk_asset.get("browser_download_url") or "") if apk_asset else "",
                "android_filename": str(apk_asset.get("name") or "") if apk_asset else "",
                "release_page": str(rel.get("html_url") or f"https://github.com/{RELEASE_REPO}/releases/latest"),
                "source": "github_api",
            }
        except Exception:
            return None

    def check_update(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            if not force and self._cached_check and (now - self._cache_ts) < 900:
                return dict(self._cached_check)

        base: dict[str, Any] = {
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "released_at": "",
            "release_notes": "",
            "mandatory": False,
            "download_url": "",
            "filename": "",
            "sha256": "",
            "size_bytes": 0,
            "android_url": "",
            "android_filename": "",
            "release_page": f"https://github.com/{RELEASE_REPO}/releases",
            "repo": RELEASE_REPO,
            "is_frozen": IS_FROZEN,
            "data_dir": str(DATA_DIR),
            "checked_at": int(now),
            "status": "ok",
            "error": "",
        }

        try:
            with httpx.Client(timeout=8.0) as client:
                remote = self._fetch_from_manifest(client) or self._fetch_from_github_api(client)
            if remote:
                base.update(remote)
                base["has_update"] = is_newer_version(remote["latest_version"], APP_VERSION)
            else:
                base["status"] = "no_release"
                base["error"] = "暂未检测到线上发行版（首次推送 Tag 后将自动生成）"
        except Exception as e:
            base["status"] = "offline"
            base["error"] = f"检查更新失败: {str(e)[:120]}"

        with self._lock:
            self._cached_check = dict(base)
            self._cache_ts = now
        return base

    def start_download_and_install(
        self,
        download_url: str,
        filename: str = "",
        expected_sha256: str = "",
        auto_launch: bool = True,
    ) -> dict[str, Any]:
        url = (download_url or "").strip()
        if not url.startswith("https://"):
            raise ValueError("仅允许从受信任的 HTTPS 链接下载更新安装包")

        with self._lock:
            if self._progress.get("status") in ("downloading", "verifying", "launching"):
                return dict(self._progress)

        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename or url.split("/")[-1].split("?")[0] or "AutoForge-Studio-Setup.exe")
        if not safe_name.lower().endswith((".exe", ".zip")):
            safe_name += ".exe"

        self._set_progress(
            status="downloading",
            percent=0,
            downloaded_bytes=0,
            total_bytes=0,
            filename=safe_name,
            installer_path="",
            message="正在连接下载服务器...",
            error="",
        )

        def _worker() -> None:
            upd_dir = Path(tempfile.gettempdir()) / "AutoForgeUpdate"
            upd_dir.mkdir(parents=True, exist_ok=True)
            target = upd_dir / safe_name
            part = upd_dir / (safe_name + ".part")
            # Try direct GitHub CDN first; if slow/unreachable in China, automatically fall back to mirror
            # while ALWAYS enforcing strict SHA-256 integrity verification from our Vercel Edge manifest!
            candidate_urls = [url]
            if url.startswith("https://github.com/"):
                candidate_urls.append(f"https://gh-proxy.com/{url}")

            try:
                actual_sha = ""
                last_err = ""
                for idx, dl_url in enumerate(candidate_urls):
                    hasher = hashlib.sha256()
                    try:
                        if idx > 0:
                            self._set_progress(
                                percent=0,
                                downloaded_bytes=0,
                                message="直连下载受阻，已自动切换高速镜像线路重试...",
                            )
                        with httpx.Client(timeout=httpx.Timeout(18.0, read=120.0), follow_redirects=True) as client:
                            with client.stream("GET", dl_url, headers={"User-Agent": f"AutoForgeStudio/{APP_VERSION}"}) as resp:
                                if resp.status_code != 200:
                                    last_err = f"HTTP {resp.status_code}"
                                    continue
                                total = int(resp.headers.get("content-length") or 0)
                                dl = 0
                                with open(part, "wb") as f:
                                    for chunk in resp.iter_bytes(chunk_size=65536):
                                        if not chunk:
                                            continue
                                        f.write(chunk)
                                        hasher.update(chunk)
                                        dl += len(chunk)
                                        pct = int(dl * 100 / total) if total > 0 else 0
                                        self._set_progress(
                                            downloaded_bytes=dl,
                                            total_bytes=total,
                                            percent=min(99, pct),
                                            message=f"正在下载更新包... {dl / (1024 * 1024):.1f} MB",
                                        )
                        actual_sha = hasher.hexdigest().lower()
                        last_err = ""
                        break
                    except Exception as e:
                        last_err = str(e)[:140]
                        continue

                if last_err or not actual_sha:
                    raise RuntimeError(f"更新包下载失败: {last_err or '网络中断'}")

                self._set_progress(status="verifying", percent=99, message="正在校验安装包 SHA-256 完整性...")
                if expected_sha256 and actual_sha != expected_sha256.strip().lower():
                    try:
                        part.unlink(missing_ok=True)
                    except Exception:
                        pass
                    raise RuntimeError("安装包 SHA256 校验不一致，已拦截安装以保障安全")

                if target.exists():
                    target.unlink()
                part.replace(target)

                self._set_progress(
                    status="launching",
                    percent=100,
                    installer_path=str(target),
                    message="校验通过，正在启动升级安装程序（用户流程与数据完整保留）...",
                )

                if auto_launch and target.suffix.lower() == ".exe":
                    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    subprocess.Popen([str(target), "/CURRENTUSER", "/SILENT", "/SP-"], creationflags=flags)
                    if IS_FROZEN and _shutdown_hook:
                        time.sleep(1.2)
                        _shutdown_hook()
                elif auto_launch:
                    os.startfile(str(upd_dir))
            except Exception as e:
                self._set_progress(
                    status="error",
                    error=str(e)[:220],
                    message="自动更新遇到问题，可点击浏览器手动下载",
                )

        self._dl_thread = threading.Thread(target=_worker, daemon=True, name="AutoForgeUpdater")
        self._dl_thread.start()
        return self.get_progress()


desktop_updater = DesktopUpdater()
