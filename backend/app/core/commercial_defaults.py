"""Built-in official Cloud Relay defaults for Runfold Desktop (source & packaged builds).

Supports multi-node intelligent routing (e.g. Guangzhou + Hong Kong) with automatic latency
selection and failover. Automated unittest runs skip auto-dialing external relays so tests
stay fast and offline.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

OFFICIAL_RELAY_URL: str = ""
OFFICIAL_RELAY_URLS: tuple[str, ...] = ()
OFFICIAL_RELAY_SECRET: str = ""


def _read_local_release_env() -> dict[str, str]:
    """Allow optional local packaging/.release.env overrides during development."""
    out: dict[str, str] = {}
    try:
        env_path = Path(__file__).resolve().parents[3] / "packaging" / ".release.env"
        if not env_path.is_file():
            return out
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def is_test_environment() -> bool:
    if os.getenv("RUNFOLD_DISABLE_AUTO_RELAY", "").strip() == "1":
        return True
    return "unittest" in sys.modules


def official_relay_nodes() -> tuple[list[str], str]:
    """Return (ordered candidate relay WS URLs, shared client handshake secret)."""
    if is_test_environment() and not os.getenv("RUNFOLD_OFFICIAL_RELAY_URL") and not os.getenv("RUNFOLD_OFFICIAL_RELAY_URLS"):
        return [], ""
    local_env = _read_local_release_env()
    raw_urls = (
        os.getenv("RUNFOLD_OFFICIAL_RELAY_URLS", "").strip()
        or local_env.get("OFFICIAL_RELAY_URLS", "").strip()
        or os.getenv("RUNFOLD_OFFICIAL_RELAY_URL", "").strip()
        or local_env.get("OFFICIAL_RELAY_URL", "").strip()
    )
    candidates: list[str] = []
    if raw_urls:
        for item in raw_urls.split(","):
            u = item.strip()
            if u and u not in candidates:
                candidates.append(u)
    else:
        if OFFICIAL_RELAY_URL.strip():
            candidates.append(OFFICIAL_RELAY_URL.strip())
        for item in OFFICIAL_RELAY_URLS:
            u = item.strip()
            if u and u not in candidates:
                candidates.append(u)
    secret = (
        os.getenv("RUNFOLD_OFFICIAL_RELAY_SECRET", "").strip()
        or local_env.get("OFFICIAL_RELAY_SECRET", "").strip()
        or OFFICIAL_RELAY_SECRET
    ).strip()
    return candidates, secret


def official_relay_config() -> tuple[str, str]:
    urls, secret = official_relay_nodes()
    return (urls[0] if urls else ""), secret
