"""Run from the repo root with backend/.venv/Scripts/python.exe scripts/benchmark_pool_find.py.

Compare the original eager search and the current search against the same indexed
SQLite database. Report median wall time and peak traced Python allocations.
"""
from __future__ import annotations

import gc
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc


def benchmark(db):
    from app.core.data_tables import list_fields, match_row_filters, resolve_pool_rows
    from app.models import DataPoolCreate

    pid = db.create_pool(DataPoolCreate(
        name="bench",
        initial_items=[{"uid": str(i), "name": f"item {i}"} for i in range(10_000)],
    ))["id"]

    def eager(target):
        with db._tx() as conn:
            pool = conn.execute("SELECT * FROM data_pools WHERE id = ? OR name = ?", (pid, pid)).fetchone()
            rows = conn.execute(
                "SELECT * FROM data_pool_items WHERE pool_id = ? ORDER BY seq ASC", (pid,),
            ).fetchall()
            fields = list_fields(conn, pid)
            items = resolve_pool_rows(conn, dict(pool), [db._row_to_item_dict(r) for r in rows], fields)
            filters = [{"field": "uid", "op": "eq", "value": target}]
            for item in items:
                if match_row_filters(item, filters, fields):
                    item["runtime_value"] = db._wrap_runtime_value(pid, item["id"], item["value"])
                    return [item]
            return []

    def current(target):
        return db.find_pool_rows(pid, field_ident="uid", value=target, limit=1)

    print("10,000 synthetic rows, limit=1, median of 7 calls, separate tracemalloc sample")
    for target in ("0", "4999", "missing"):
        if current(target) != eager(target):
            raise AssertionError(f"Search result mismatch for uid={target}")
        for search in (eager, current):
            times = []
            for _ in range(7):
                start = perf_counter()
                search(target)
                times.append((perf_counter() - start) * 1000)
            gc.collect()
            tracemalloc.start()
            try:
                search(target)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            print(f"{target:>8} {search.__name__:>8} {median(times):9.3f} ms {peak / 1024:10.1f} KiB")


if __name__ == "__main__":
    # app.database initializes the database on import. Only load it after isolating the data directory.
    if "app.config" in sys.modules or "app.database" in sys.modules:
        raise RuntimeError("Run this benchmark in a fresh Python process.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    with TemporaryDirectory(prefix="runfold-benchmark-") as folder:
        os.environ["AUTOFORGE_DATA_DIR"] = folder
        from app.database import db

        try:
            benchmark(db)
        finally:
            db.close_pooled_connections()
