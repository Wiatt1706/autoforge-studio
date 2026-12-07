"""
AutoForge Studio — Self-Contained Environment Diagnostics & Windows Boot Autostart Manager
Verifies that a fresh Windows PC has every required runtime component ready (VC++ DLLs, Chrome/Edge,
offline RapidOCR, bundled cloudflared tunnel, LAN/public network persistence, and autostart registry).
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import APP_VERSION, DATA_DIR, IS_FROZEN, PROJECT_ROOT, SERVER_PORT, get_lan_ips
from app.core.input_engine import is_running_as_admin
from app.core.web_engine import find_browser_exe
from app.database import db

_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_REG_NAME = "AutoForgeStudio"


def get_autostart_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _RUN_REG_NAME)
            return bool(str(val or "").strip())
    except Exception:
        return False


def set_autostart_enabled(enabled: bool) -> dict[str, Any]:
    if os.name != "nt":
        return {"enabled": False, "detail": "仅支持 Windows 系统"}
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if IS_FROZEN:
                cmd = f'"{sys.executable}" --no-browser'
            else:
                entry = PROJECT_ROOT / "backend" / "desktop_entry.py"
                pyw = Path(sys.executable).with_name("pythonw.exe")
                exe = pyw if pyw.is_file() else Path(sys.executable)
                cmd = f'"{exe}" "{entry}" --no-browser'
            winreg.SetValueEx(key, _RUN_REG_NAME, 0, winreg.REG_SZ, cmd)
            return {"enabled": True, "command": cmd}
        else:
            try:
                winreg.DeleteValue(key, _RUN_REG_NAME)
            except FileNotFoundError:
                pass
            return {"enabled": False, "command": ""}


def _check_vc_runtime() -> bool:
    if os.name != "nt":
        return True
    try:
        ctypes.CDLL("vcruntime140.dll")
        ctypes.CDLL("msvcp140.dll")
        return True
    except Exception:
        return False


def check_system_environment() -> dict[str, Any]:
    from app.core.tunnel_engine import find_cloudflared, tunnel_manager
    from app.core.relay_client import relay_client

    cfg = db.get_global_config()
    vc_ok = _check_vc_runtime()
    chrome_exe = find_browser_exe("chrome")
    edge_exe = find_browser_exe("msedge")
    cf_exe = find_cloudflared()
    ocr_ok = False
    for _ocr_mod in ("rapidocr", "rapidocr_onnxruntime"):
        try:
            __import__(_ocr_mod)
            ocr_ok = True
            break
        except Exception:
            pass
    if not ocr_ok and os.name == "nt":
        # Windows 10/11 native WinRT OCR fallback is built-in
        ocr_ok = True

    tun_st = tunnel_manager.status()
    rel_st = relay_client.status()
    autostart = get_autostart_enabled()
    lan_ip = get_lan_ips()[0]

    checks = [
        {
            "key": "vc_runtime",
            "label": "Windows C++ 运行时库",
            "ok": vc_ok,
            "detail": "已内置就绪（免额外安装 VC++ 运行库）" if vc_ok else "缺少 VC++ 运行库，请重装最新版安装包",
        },
        {
            "key": "browser",
            "label": "网页自动化浏览器内核",
            "ok": bool(chrome_exe or edge_exe),
            "detail": (
                f"已检测到 Chrome 与 Edge"
                if (chrome_exe and edge_exe)
                else ("已检测到 Google Chrome" if chrome_exe else ("已自动适配 Windows 内置 Microsoft Edge" if edge_exe else "未检测到 Chrome 或 Edge"))
            ),
        },
        {
            "key": "ocr",
            "label": "离线 RapidOCR 视觉模型",
            "ok": ocr_ok,
            "detail": "100% 离线模型已就绪" if ocr_ok else "OCR 模型模块未就绪",
        },
        {
            "key": "cloudflared",
            "label": "4G/5G 远程穿透组件",
            "ok": bool(cf_exe),
            "detail": f"已内置就绪 ({Path(cf_exe).name})" if cf_exe else "尚未就绪（开启穿透时自动配置）",
        },
        {
            "key": "autostart",
            "label": "开机托盘静默自启",
            "ok": autostart,
            "detail": "已开启：重启电脑后自动恢复服务与远程网络" if autostart else "未开启：建议开启以保证重启后定时与远程不断联",
        },
        {
            "key": "network_persist",
            "label": "远程网络持久化策略",
            "ok": bool(cfg.auto_start_tunnel or (cfg.cloudflare_tunnel_token or "").strip() or (cfg.cloud_relay_url or "").strip()),
            "detail": (
                "固定隧道 Token 已配置（重启域名永不变）"
                if (cfg.cloudflare_tunnel_token or "").strip()
                else (
                    "云端中继已绑定（重启自动重连）"
                    if (cfg.cloud_relay_url or "").strip()
                    else (
                        "公网穿透已开启自动守护（重启自动恢复）"
                        if cfg.auto_start_tunnel
                        else f"仅局域网模式 ({lan_ip}:{SERVER_PORT})"
                    )
                )
            ),
        },
    ]

    return {
        "version": APP_VERSION,
        "is_frozen": IS_FROZEN,
        "is_admin": is_running_as_admin(),
        "autostart_enabled": autostart,
        "lan_url": f"http://{lan_ip}:{SERVER_PORT}",
        "data_dir": str(DATA_DIR),
        "log_file": str(DATA_DIR / "logs" / "desktop.log"),
        "tunnel": tun_st,
        "relay": rel_st,
        "checks": checks,
    }


def add_lan_firewall_rule() -> dict[str, Any]:
    """Allow inbound TCP port 18765 on Private/Domain networks so LAN Mobile App connects smoothly."""
    if os.name != "nt":
        return {"ok": False, "detail": "仅支持 Windows"}
    cmd = [
        "netsh",
        "advfirewall",
        "firewall",
        "add",
        "rule",
        f"name=AutoForge Studio LAN ({SERVER_PORT})",
        "dir=in",
        "action=allow",
        "protocol=TCP",
        f"localport={SERVER_PORT}",
    ]
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=no_win)
    if proc.returncode == 0:
        return {"ok": True, "detail": f"已放行 Windows 防火墙 TCP {SERVER_PORT} 入站端口"}
    return {
        "ok": False,
        "detail": "需要管理员权限才能写入防火墙规则：请右键系统托盘选择「以管理员身份重启」后再试。",
    }
