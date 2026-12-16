"""Plugin-style StepHandler registry for modularizing step execution."""
from __future__ import annotations

from typing import Any, Callable, Optional

StepHandler = Callable[..., Any]


class StepRegistry:
    """Maps workflow step types to modular domain handler functions."""

    def __init__(self) -> None:
        self._handlers: dict[str, StepHandler] = {}

    def register(self, *step_types: str) -> Callable[[StepHandler], StepHandler]:
        def _decorator(fn: StepHandler) -> StepHandler:
            for st in step_types:
                self._handlers[st] = fn
            return fn
        return _decorator

    def get(self, step_type: str) -> Optional[StepHandler]:
        return self._handlers.get(step_type)

    def registered_types(self) -> list[str]:
        return sorted(self._handlers.keys())


step_registry = StepRegistry()
