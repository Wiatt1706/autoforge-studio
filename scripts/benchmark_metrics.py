"""Isolated SQLite read benchmarks for indexed step history, release comparison and run status."""
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns


def measure(read, n=40):
    result = read()
    elapsed = []
    for i in range(n + 4):
        start = perf_counter_ns()
        current = read()
        ms = (perf_counter_ns() - start) / 1_000_000
        assert result == current
        if i >= 4:
            elapsed.append(ms)
    return result, elapsed


def report(label, samples):
    p95 = sorted(samples)[(95 * len(samples) - 1) // 100]
    print(f"{label}: n={len(samples)}, median={median(samples):.3f} ms, p95={p95:.3f} ms")


def benchmark(db, folder):
    from app.models import WorkflowCreate, WorkflowStep, WorkflowUpdate

    wf = db.create_workflow(WorkflowCreate(name="sample", steps=[WorkflowStep(type="log_message")]))
    versions = []
    for name in ("first", "second"):
        db.update_workflow(wf.id, WorkflowUpdate(name=name))
        versions.append(db.publish_workflow(wf.id, db.list_workflow_versions(wf.id)["draft_revision"])["id"])
    with db._tx() as conn:
        # Only change indexes on this fresh, disposable database.
        if Path(conn.execute("PRAGMA database_list").fetchone()["file"]).resolve().parent != Path(folder).resolve():
            raise RuntimeError("Unexpected database location")
        conn.executemany("""
            INSERT INTO runs(id, workflow_id, workflow_name, status, started_at, version_id, version_number,
                             dispatched, duration_ms, run_ai_tokens, takeover_count)
            VALUES (?, ?, 'sample', 'completed', '2026-01-01 01:02:03', ?, ?, 1, ?, ?, 0)
        """, ((str(i), wf.id, versions[i % 2], i % 2 + 1, i + 1, i % 19) for i in range(500)))
        conn.executemany("""
            INSERT INTO step_metrics(run_id, workflow_id, step_id, step_type, status, duration_ms, created_at)
            VALUES (?, ?, ?, 'wait', 'completed', ?, '2026-01-01 01:02:03')
        """, ((str(i // 40), wf.id, str(i % 40), i % 80) for i in range(20_000)))
    db.update_run("0", variables={"sample": "x" * 65536})
    db.add_run_logs_batch([{"run_id": "0", "level": "info", "message": "x" * 64, "extra": {"k": "v" * 128}}] * 1000)
    print("One connection, 500 runs, 20,000 steps. Same aggregator and data in both index configurations.")
    samples = {"previous index": [], "current index": []}
    expected = db.get_workflow_metrics_summary(wf.id)
    assert expected["sample_count"] == 500
    for current in (False, True, True, False):
        with db._tx() as conn:
            if current:
                conn.execute("DROP INDEX IF EXISTS idx_step_metrics_wf")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_step_metrics_recent ON step_metrics(workflow_id)")
            else:
                conn.execute("DROP INDEX IF EXISTS idx_step_metrics_recent")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_step_metrics_wf ON step_metrics(workflow_id, created_at)")
        result, times = measure(lambda: db.get_workflow_metrics_summary(wf.id))
        assert result == expected
        samples["current index" if current else "previous index"].extend(times)
    for label, times in samples.items():
        report(label, times)
    for label, read in (
        ("two releases, 50 runs each", lambda: db.version_performance(wf.id, *versions)),
        ("full history, 1000 logs + 64 KiB variables", lambda: db.get_run("0")),
        ("status projection, same run", lambda: db.get_run_status("0")),
    ):
        _, times = measure(read)
        report(label, times)


if __name__ == "__main__":
    if "app.config" in sys.modules or "app.database" in sys.modules:
        raise RuntimeError("Use a fresh Python process")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    with TemporaryDirectory(prefix="runfold-metrics-") as folder:
        os.environ["AUTOFORGE_DATA_DIR"] = folder
        from app.database import db
        try:
            benchmark(db, folder)
        finally:
            db.close_pooled_connections()
