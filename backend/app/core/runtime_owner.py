"""Keep crash recovery exclusive even when another Runfold uses a different port."""
from __future__ import annotations

import os
from pathlib import Path
from typing import BinaryIO


def lock_runtime(database: Path) -> BinaryIO:
    """Hold the OS lock until the last worker exits. Never unlink a live lock file."""
    handle = database.with_name(database.name + ".runtime.lock").open("a+b")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise RuntimeError("无法独占运行数据库，请确认同一数据目录没有其他 Runfold 服务在运行") from exc
    return handle
