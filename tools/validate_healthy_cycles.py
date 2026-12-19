"""Run three read-only cluster collection cycles, writing only to a disposable database."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import monitoring
from app.db import MonitoringConfig, Session


def main():
    url = os.environ.get("DATABASE_URL", "")
    if "/tracemesh_m9_validation_" not in url:
        raise SystemExit("Use a dedicated tracemesh_m9_validation_ database")
    with Session.begin() as s:
        cfg = monitoring.config(s)
        cfg.enabled = True
        cfg.namespaces = ["independent-demo"]
        cfg.interval = 15
    rows = []
    try:
        for i in range(3):
            start = time.time()
            cpu = time.process_time()
            monitoring.recorded_cycle("m9-healthy-validation")
            with Session() as s:
                cfg = s.get(MonitoringConfig, 1)
                rows.append({"started_at": start, "seconds": time.time() - start,
                    "cpu_seconds": time.process_time() - cpu, "last_error": cfg.last_error,
                    "summary": cfg.cycle_summary,
                    "states": {u: w["state"] for u, w in cfg.snapshot.items()}})
            if i < 2:
                time.sleep(max(0, 15 - (time.time() - start)))
    finally:
        with Session.begin() as s:
            s.get(MonitoringConfig, 1).enabled = False
        Path("test-results/m9/healthy-cycles.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps([{"seconds": r["seconds"], "states": r["states"],
                       "status": r["summary"].get("analysis_status")} for r in rows], indent=2))


if __name__ == "__main__":
    main()
