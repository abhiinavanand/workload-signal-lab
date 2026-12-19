"""Read-only equivalence check against the original per-workload queries."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import kube, prometheus, prometheus_batch


def main():
    context = os.getenv("TEST_CONTEXT", "kind-tracemesh-test")
    endpoint = os.getenv("TEST_PROMETHEUS", "http://127.0.0.1:19090")
    ns = os.getenv("TEST_NAMESPACE", "independent-demo")
    now = int(time.time())
    ws = kube.discover(context, ns)["workloads"]
    pods = {w["uid"]: [p["name"] for p in w["pods"]] for w in ws}
    batch = prometheus_batch.collect(endpoint, ns, pods, 900, now)
    mismatches, compared = [], 0
    for uid, names in pods.items():
        old = prometheus.anomaly_history(endpoint, ns, names, 900, now)
        for metric in old:
            a = {p["timestamp"]: p["value"] for p in old[metric]["points"]}
            b = {p["timestamp"]: p["value"] for p in batch[uid][metric]["points"]}
            for ts in sorted(a.keys() | b.keys()):
                compared += 1
                if ts not in a or ts not in b or abs(a[ts] - b[ts]) > 1e-7 * max(1, abs(a[ts])):
                    mismatches.append({"uid": uid, "metric": metric, "timestamp": ts,
                                       "original": a.get(ts), "batch": b.get(ts)})
    result = {"namespace": ns, "now": now, "workloads": len(ws), "compared": compared,
              "mismatches": mismatches}
    print(json.dumps(result, indent=2))
    if mismatches:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
