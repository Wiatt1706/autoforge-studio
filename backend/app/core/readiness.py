"""Bounded, interruptible probes used by desktop replay and list iteration."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

import cv2
import mss
import numpy as np

from app.core.vision_engine import read_template


T = TypeVar("T")


def poll_until(ctx: Any, deadline: float, probe: Callable[[], T], *,
               interval: float = 0.08, max_interval: float = 0.32,
               initial_delay: float = 0) -> Optional[T]:
    """Return the first truthy sample. A slow probe counts against the same budget."""
    if initial_delay:
        ctx.sleep(min(initial_delay, max(0, deadline - time.perf_counter())))
    while time.perf_counter() < deadline:
        ctx.check_stop()
        if time.perf_counter() >= deadline:
            break
        sample = probe()
        remaining = deadline - time.perf_counter()
        if remaining < 0:
            break
        if sample:
            return sample
        ctx.sleep(min(interval, remaining))
        interval = min(max_interval, interval * 1.5)
    return None


def wait_for_patch(ctx: Any, path: Path, position: Callable[[], tuple[int, int]],
                   deadline: float) -> None:
    """A nearby lookalike outside the click point is not evidence for a click."""
    template = read_template(path)
    height, width = template.shape[:2]
    # CCOEFF returns 1 everywhere for a constant template. Compare the actual
    # colour for uniform patches such as the interior of a text input.
    uniform = cv2.meanStdDev(template)[1].max() < 2
    margin = min(8, width // 4, height // 4)
    with mss.mss() as capture:
        def matches() -> bool:
            x, y = position()
            shot = capture.grab({
                "left": x - width // 2 - margin, "top": y - height // 2 - margin,
                "width": width + margin * 2, "height": height + margin * 2,
            })
            frame = np.asarray(shot)[:, :, :3]
            if uniform:
                area = frame[margin:margin + height, margin:margin + width]
                return float(cv2.absdiff(area, template).mean()) < 5
            score = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
            return cv2.minMaxLoc(score)[1] >= 0.80

        if not poll_until(ctx, deadline, matches, max_interval=0.2):
            raise TimeoutError("未在点击位置匹配到录制图像，请检查窗口、缩放或重新录制该目标")


def wait_for_screen(ctx: Any, deadline: float, unchanged_until: float, remote: bool, *, not_before: float = 0) -> None:
    """Require consecutive nonblank samples. Allow extra time for a static old screen."""
    previous = None
    stable = 0
    changed = False
    with mss.mss() as capture:
        monitor = capture.monitors[1] if len(capture.monitors) > 1 else capture.monitors[0]

        def settled() -> bool:
            nonlocal previous, stable, changed
            # Shrink BGRA before the colour conversion to avoid copying full-size frames.
            small = cv2.resize(np.asarray(capture.grab(monitor)), (240, 144))
            gray = cv2.cvtColor(small, cv2.COLOR_BGRA2GRAY)
            last, previous = previous, gray
            if last is None:
                return False
            delta = cv2.absdiff(gray, last)
            tiles = cv2.resize(delta, (8, 6), interpolation=cv2.INTER_AREA)
            if delta.mean() > 1.2 or tiles.max() > 4:
                changed = True
                stable = 0
            elif gray.std() < 9:
                stable = 0
            else:
                stable += 1
            now = time.perf_counter()
            return stable >= (4 if remote else 3) and now >= not_before and (changed or now >= unchanged_until)

        if not poll_until(ctx, deadline, settled, interval=0.10, max_interval=0.16):
            raise TimeoutError("画面持续变化或空白，请指定加载完成后才出现的文字或目标控件")
