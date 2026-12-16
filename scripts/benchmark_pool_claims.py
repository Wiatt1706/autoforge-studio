"""Storage latency per row for immediate and acknowledged consumption. No UI or network."""
import os
from pathlib import Path
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns


def benchmark(db):
    from app.models import DataPoolCreate

    count = 10_000
    pool_id = db.create_pool(DataPoolCreate(name="bench"))["id"]
    db.push_pool_items(pool_id, [{"id": i} for i in range(count)], summary=True)
    # Alternate the order of the two modes. Reuse the same table and connection.
    timings = {"immediate": [], "reliable": []}
    for mode in ("immediate", "reliable", "reliable", "immediate"):
        db.reset_pool_items(pool_id, summary=True)
        for index in range(220):
            start = perf_counter_ns()
            if mode == "immediate":
                item = db.pop_pool_item(pool_id, "benchmark")
            else:
                item = db.claim_pool_item(pool_id, "benchmark", step_id="loop")
                db.start_pool_claim(item["claim_token"])
                db.finish_pool_claim(item["claim_token"], "consumed")
            elapsed = (perf_counter_ns() - start) / 1_000_000
            assert item["value"]["id"] == index and item["remaining"] == count - index - 1
            if index >= 20:
                timings[mode].append(elapsed)
        pool = db.get_pool(pool_id, include_items=False)
        assert pool["consumed_count"] == 220 and not (pool["claimed_count"] or pool["review_count"])
    print("10,000 synthetic rows, no view, one worker, elapsed ms per row")
    for mode, samples in timings.items():
        p95 = quantiles(samples, n=100, method="inclusive")[94]
        print(f"{mode}: n={len(samples)}, median={median(samples):.3f}, p95={p95:.3f}")


if __name__ == "__main__":
    if "app.config" in sys.modules or "app.database" in sys.modules:
        raise RuntimeError("Run the benchmark in a fresh Python process.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    with TemporaryDirectory(prefix="runfold-claims-") as folder:
        os.environ["AUTOFORGE_DATA_DIR"] = folder
        from app.database import db
        try:
            benchmark(db)
        finally:
            db.close_pooled_connections()
