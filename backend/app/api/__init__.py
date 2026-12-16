# Runfold REST API Routers
from __future__ import annotations

import sys
from typing import Any


def resolve_tools_attr(name: str, fallback: Any) -> Any:
    """Resolve an attribute through `app.api.tools` when loaded, preserving test patches on the facade."""
    mod = sys.modules.get("app.api.tools")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return fallback
