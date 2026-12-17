"""Facade composing Runfold's modular SQLite storage repositories."""
from __future__ import annotations

import sqlite3

from app.config import DB_PATH, SECRET_KEY_PATH
from app.models import new_id
from app.storage.connection import NETWORK_SECRETS, StorageBackend, VaultCipher as _BaseVaultCipher, utc_now_iso
from app.storage.memory_repo import MemoryRepositoryMixin
from app.storage.metrics_repo import MetricsRepositoryMixin
from app.storage.pool_repo import PoolRepositoryMixin
from app.storage.run_repo import RunRepositoryMixin
from app.storage.schedule_repo import ScheduleRepositoryMixin
from app.storage.vault_repo import VaultRepositoryMixin
from app.storage.workflow_repo import WorkflowRepositoryMixin
from app.storage.workflow_versions import WorkflowVersionRepositoryMixin


class VaultCipher(_BaseVaultCipher):
    def __init__(self) -> None:
        super().__init__(lambda: SECRET_KEY_PATH)


class Database(
    WorkflowRepositoryMixin,
    WorkflowVersionRepositoryMixin,
    ScheduleRepositoryMixin,
    RunRepositoryMixin,
    MetricsRepositoryMixin,
    PoolRepositoryMixin,
    VaultRepositoryMixin,
    MemoryRepositoryMixin,
    StorageBackend,
):
    """Backward-compatible facade delegating to modular repositories in `app.storage`."""

    def __init__(self) -> None:
        super().__init__(
            db_path_getter=lambda: DB_PATH,
            key_path_getter=lambda: SECRET_KEY_PATH,
            sqlite_connect_getter=lambda: sqlite3.connect,
            base_connect_fn=_ORIGINAL_DATABASE_CONNECT,
        )

    def _connect(self) -> sqlite3.Connection:
        return self._raw_connect()


_ORIGINAL_DATABASE_CONNECT = Database._connect

db = Database()
