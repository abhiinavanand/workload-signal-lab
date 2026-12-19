"""Read-only PostgreSQL plans for representative monitoring queries."""
import json
import sys
import time
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.db import engine


def main():
    with engine.connect() as c:
        context = c.scalar(text("SELECT context FROM connections LIMIT 1"))
        uid = c.scalar(text("SELECT workload_uid FROM baseline_summaries WHERE context=:c LIMIT 1"),
                       {"c": context})
        incident = c.scalar(text("SELECT id FROM incidents LIMIT 1"))
        queries = {
            "baseline_by_workload": (("SELECT * FROM baseline_summaries WHERE context=:c "
                "AND workload_uid=:u"), {"c": context, "u": uid}),
            "active_incidents": (("SELECT * FROM incidents WHERE context=:c AND status IN "
                "('Detected','Investigating','Ongoing','Recovering') ORDER BY detected_at"), {"c": context}),
            "incident_history": (("SELECT * FROM incident_observations WHERE incident_id=:i "
                "ORDER BY timestamp, id LIMIT 101"), {"i": incident or "absent"}),
            "cycle_retention": (("SELECT id FROM monitoring_cycles WHERE started_at<:t "
                "AND status!='running'"), {"t": time.time() - 30 * 86400}),
        }
        result = {}
        for name, (sql, params) in queries.items():
            plan = c.scalar(text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql), params)[0]
            result[name] = {"execution_ms": plan["Execution Time"],
                            "planning_ms": plan["Planning Time"], "plan": plan["Plan"]}
    Path("test-results/m9/database-plans.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
