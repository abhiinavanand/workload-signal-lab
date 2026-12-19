"""Compare current RCA scoring with archived M7 rankings on identical evidence."""
import json
import sys
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import rca


def main():
    folder = ROOT / "test-results/m7"
    snapshots = {}
    for path in (folder / "snapshots").glob("*.json"):
        snap = json.loads(path.read_text())
        snapshots[snap["timestamp"]] = snap
    checked = missing = 0
    mismatches = []
    for path in sorted((folder / "trials").glob("*/algorithm-rankings.jsonl")):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            snap = snapshots.get(record["timestamp"])
            if snap is None:
                missing += 1
                continue
            observations = {u: rca.observation(e) for u, e in snap["observations"].items()}
            graph = nx.DiGraph()
            graph.add_nodes_from(observations)
            graph.add_edges_from(snap["verified_edges"])
            result = rca.rank(observations, graph, record["requested_algorithm"],
                              bool(graph.number_of_edges()))
            candidates = [{k: c[k] for k in ("uid", "rank", "score", "role", "paths",
                          "anomaly_score", "propagation_score", "temporal_score")}
                          for c in result["candidates"]]
            checked += 1
            if (candidates != record["candidates"] or result["suspected_roots"] != record["roots"]
                    or result["status"] != record["status"]):
                mismatches.append({"trial": path.parent.name, "timestamp": record["timestamp"],
                                   "algorithm": record["requested_algorithm"]})
    report = {"rankings_checked": checked, "missing_snapshots": missing,
              "mismatch_count": len(mismatches), "examples": mismatches[:20],
              "note": "Identical recorded evidence, unchanged RCA scoring. Does not validate new detection windows."}
    (ROOT / "test-results/m9/recorded-ranking-parity.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
