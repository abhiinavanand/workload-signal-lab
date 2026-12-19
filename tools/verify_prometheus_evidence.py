"""Compare recorded detector values with historical Prometheus queries."""
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.prometheus import expressions

OUT = ROOT / "test-results/m7"
SOURCES = {"cpu": "container_cpu_usage_seconds_total", "memory": "container_memory_working_set_bytes",
           "latency": "http_request_duration_seconds_count", "error_rate": "http_requests_total",
           "throughput": "http_requests_total"}
MAPPING = {"cpuMillicores": ("cpu", 1000), "memoryMb": ("memory", 1 / 1024**2),
           "latencyMs": ("latency", 1000), "errorRate": ("error_rate", 1),
           "throughputRps": ("throughput", 1)}


def main():
    snapshots = sorted((json.loads(p.read_text()) for p in (OUT / "snapshots").glob("*.json")),
                       key=lambda s: s["timestamp"])
    results = []
    for path in sorted((OUT / "trials").glob("*/result.json")):
        trial = json.loads(path.read_text())
        prepath = path.parent / "preflight.json"
        start = next((e["timestamp"] for e in trial["events"] if e["event"] in
                      ("create_requested", "control_start")), None)
        if not prepath.exists() or start is None:
            continue
        inv = json.loads(prepath.read_text())["inventory"]
        snap = next((s for s in snapshots if s["timestamp"] >= start + 30), None)
        if not snap:
            continue
        for name, item in inv.items():
            evidence = snap["observations"].get(item["workload_uid"])
            if not evidence:
                continue
            expr = expressions("demo-app", [item["pod"]])
            for metric, (key, factor) in MAPPING.items():
                observed = evidence["metrics"][metric].get("observed")
                if observed is None:
                    continue
                params = urllib.parse.urlencode({"query": expr[key][0], "time": int(snap["timestamp"])})
                url = "http://127.0.0.1:19090/api/v1/query?" + params
                with urllib.request.urlopen(url, timeout=10) as response:
                    body = json.load(response)
                values = body.get("data", {}).get("result", [])
                direct = float(values[0]["value"][1]) * factor if values else None
                match = direct is not None and math.isfinite(direct) and math.isclose(
                    observed, direct, rel_tol=1e-5, abs_tol=1e-6)
                source_query = (f'max(timestamp({SOURCES[key]}{{namespace="demo-app",'
                                f'pod="{item["pod"]}"' + (',container="app"' if key in ("cpu", "memory") else "") +
                                '}))')
                source_params = urllib.parse.urlencode({"query": source_query, "time": int(snap["timestamp"])})
                with urllib.request.urlopen("http://127.0.0.1:19090/api/v1/query?" + source_params,
                                            timeout=10) as response:
                    sources = json.load(response)["data"]["result"]
                direct_source = float(sources[0]["value"][1]) if sources else None
                recorded_source = evidence["metrics"][metric].get("timestamp")
                results.append({"trial": trial["trial_id"], "workload": name, "metric": metric,
                                "timestamp": int(snap["timestamp"]), "query": expr[key][0],
                                "recorded": observed, "direct": direct, "match": match,
                                "recorded_source_timestamp": recorded_source,
                                "direct_source_timestamp": direct_source,
                                "source_timestamp_changed": recorded_source != direct_source})
    (OUT / "prometheus-comparison.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"{sum(r['match'] for r in results)}/{len(results)} comparisons matched")


if __name__ == "__main__":
    main()
