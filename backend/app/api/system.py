"""System environment check, OS autostart, and LAN firewall endpoints."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import platform
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()


class AutostartReq(BaseModel):
    enabled: bool


def probe_windows_audio_inputs() -> list[dict[str, Any]]:
    """Enumerate active OS waveIn recording devices on Windows without external dependencies."""
    if platform.system() != "Windows":
        return []
    try:
        class WAVEINCAPSW(ctypes.Structure):
            _fields_ = [
                ("wMid", wintypes.WORD),
                ("wPid", wintypes.WORD),
                ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32),
                ("dwFormats", wintypes.DWORD),
                ("wChannels", wintypes.WORD),
                ("wReserved1", wintypes.WORD),
            ]

        winmm = ctypes.windll.winmm
        count = int(winmm.waveInGetNumDevs())
        devices: list[dict[str, Any]] = []
        for idx in range(min(count, 16)):
            caps = WAVEINCAPSW()
            if winmm.waveInGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                devices.append({
                    "index": idx,
                    "name": str(caps.szPname or "").strip(),
                    "channels": int(caps.wChannels or 1),
                })
        return devices
    except Exception:
        return []


@router.get("/audio/devices")
def list_audio_devices():
    """Diagnostic check for OS-level microphone availability when browser voice capture fails."""
    devices = probe_windows_audio_inputs()
    return {"platform": platform.system(), "count": len(devices), "devices": devices}


@router.get("/skills")
def list_cached_skills(domain: str = "", limit: int = 80):
    """Inspect learned zero-token AI SkillCache selectors."""
    from app.database import db
    return {"skills": db.list_skill_cache(domain=domain, limit=limit)}


@router.delete("/skills/{cache_id}")
def delete_cached_skill(cache_id: str):
    """Invalidate a stale or broken SkillCache entry so next run re-learns it fresh."""
    from app.database import db
    return {"ok": True, "deleted": db.delete_skill_cache(cache_id)}


@router.get("/env-check")
def env_check():
    from app.core.env_check import check_system_environment
    return check_system_environment()


@router.get("/autostart")
def get_autostart():
    from app.core.env_check import get_autostart_enabled
    return {"enabled": get_autostart_enabled()}


@router.post("/autostart")
def toggle_autostart(req: AutostartReq):
    from app.core.env_check import set_autostart_enabled
    try:
        return set_autostart_enabled(req.enabled)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/firewall/allow-lan")
def allow_lan_firewall():
    from app.core.env_check import add_lan_firewall_rule
    return add_lan_firewall_rule()
