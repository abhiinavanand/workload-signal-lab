"""Measure the real monitoring worker on the disposable M9 database."""
import asyncio
import json
import os
import sys
import time
from itertools import pairwise
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import monitoring
from app.db import MonitoringConfig, MonitoringCycle, Session


def cycles_since(start):
    with Session() as s:
        return [{"started_at": r.started_at, "finished_at": r.finished_at,
                 "elapsed_seconds": r.elapsed_seconds, "status": r.status, "error": r.error}
                for r in s.scalars(select(MonitoringCycle).where(
                    MonitoringCycle.started_at >= start).order_by(MonitoringCycle.started_at))]


async def main():
    if "/tracemesh_m9_validation_" not in os.environ.get("DATABASE_URL", ""):
        raise SystemExit("Use a disposable M9 validation database")
    with Session.begin() as s:
        cfg = s.get(MonitoringConfig, 1)
        cfg.enabled, cfg.namespaces, cfg.interval = True, ["independent-demo"], 15
    stop = asyncio.Event()
    start = time.time()
    task = asyncio.create_task(monitoring.worker(stop))
    try:
        deadline = time.monotonic() + 55
        while time.monotonic() < deadline:
            rows = await asyncio.to_thread(cycles_since, start)
            if sum(r["status"] == "completed" for r in rows) >= 3:
                break
            if task.done():
                await task
                break
            await asyncio.sleep(.5)
    finally:
        stop.set()
        try:
            await task
        finally:
            with Session.begin() as s:
                s.get(MonitoringConfig, 1).enabled = False
    rows = await asyncio.to_thread(cycles_since, start)
    starts = [r["started_at"] for r in rows]
    result = {"configured_interval_seconds": 15, "cycles": rows,
              "start_intervals_seconds": [b - a for a, b in pairwise(starts)],
              "note": "Worker scheduling on the disposable database; no fault injection."}
    Path("test-results/m9/scheduler.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    if sum(r["status"] == "completed" for r in rows) < 3:
        raise SystemExit("Fewer than three completed cycles")


if __name__ == "__main__":
    asyncio.run(main())
