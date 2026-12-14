"""Build-time injected defaults for closed-source commercial Runfold distributions.

In source/dev checkouts these remain empty so offline tests never dial external relays
and no production secrets are ever committed to version control.
`packaging/build-windows.ps1` injects OFFICIAL_RELAY_URL / OFFICIAL_RELAY_SECRET during
release builds (from `-RelayUrl` / `-RelaySecret` or untracked `packaging/.release.env`).
"""
from __future__ import annotations

import os

OFFICIAL_RELAY_URL: str = ""
OFFICIAL_RELAY_SECRET: str = ""


def official_relay_config() -> tuple[str, str]:
    url = (os.getenv("RUNFOLD_OFFICIAL_RELAY_URL", "") or OFFICIAL_RELAY_URL).strip()
    secret = (os.getenv("RUNFOLD_OFFICIAL_RELAY_SECRET", "") or OFFICIAL_RELAY_SECRET).strip()
    return url, secret
