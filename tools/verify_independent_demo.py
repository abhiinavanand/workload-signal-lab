"""Read-only evidence capture for the independent demo. No fault injection."""
import collections
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import tracing

OUT = ROOT / "test-results/m8"
OUT.mkdir(parents=True, exist_ok=True)
API = "http://127.0.0.1:8005"
PROM = "http://127.0.0.1:19090"
JAEGER = "http://127.0.0.1:16686"


def save(name, data):
    (OUT / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def main():
    now = time.time()
    with httpx.Client(timeout=90) as c:
        def get(url, **kwargs):
            response = c.get(url, **kwargs)
            response.raise_for_status()
            return response.json()

        inventory = get(API + "/discovery", params={"namespace": "independent-demo"})
        workloads = inventory["workloads"]
        pods = {p["uid"]: w for w in workloads for p in w["pods"]}
        traces, coverage = tracing.fetch_traces(JAEGER, now, 900)
        traces = [t for t in traces if any(
            tracing.tags(p.get("tags")).get("k8s.pod.uid") in pods
            for p in t.get("processes", {}).values())]
        graph = tracing.build_graph(traces, workloads, now, 900)
        # Independently count direct client/server parent pairs using raw Jaeger IDs.
        counts = collections.Counter()
        for trace in traces:
            processes = trace.get("processes", {})
            spans = {s["spanID"]: s for s in trace["spans"]}
            def identity(span, processes=processes):
                process = processes.get(span.get("processID"), {})
                attrs = {**tracing.tags(process.get("tags")), **tracing.tags(span.get("tags"))}
                uid = attrs.get("k8s.pod.uid")
                w = pods.get(uid)
                if not w or attrs.get("k8s.namespace.name") != w["namespace"]:
                    return None, attrs
                return w["uid"], attrs

            for span in spans.values():
                dest, attrs = identity(span)
                refs = [r for r in span.get("references", []) if r.get("refType") == "CHILD_OF"
                        and r.get("traceID") == trace["traceID"]]
                if not dest or attrs.get("span.kind") != "server" or len(refs) != 1:
                    continue
                parent = spans.get(refs[0]["spanID"])
                if not parent:
                    continue
                src, parent_attrs = identity(parent)
                if src and src != dest and parent_attrs.get("span.kind") == "client":
                    counts[(src, dest)] += 1
        engine = {(e["caller"], e["callee"]): e["count"] for e in graph["edges"]
                  if e["caller"] in {w["uid"] for w in workloads}
                  and e["callee"] in {w["uid"] for w in workloads}}
        keep_tags = {"k8s.pod.uid", "k8s.pod.name", "k8s.namespace.name", "span.kind",
                     "http.method", "http.status_code", "rpc.system", "error"}
        def relevant(items):
            return [x for x in items or [] if x.get("key") in keep_tags]
        raw = [{"traceID": t["traceID"],
                "processes": {k: {"serviceName": p.get("serviceName"), "tags": relevant(p.get("tags"))}
                              for k, p in t["processes"].items()},
                "spans": [{**{k: s.get(k) for k in ("spanID", "processID", "operationName",
                           "references", "startTime", "duration")}, "tags": relevant(s.get("tags"))}
                          for s in t["spans"]]} for t in traces]
        save("jaeger-sample.json", raw)
        names = {w["uid"]: w["name"] for w in workloads}
        rows = [{"caller": names.get(a, a), "callee": names.get(b, b),
                 "raw_count": count, "engine_count": engine.get((a, b), 0)}
                for (a, b), count in sorted(counts.items())]
        save("trace-comparison.json", {"timestamp": now, "traces": len(traces), "coverage": coverage,
             "pairs": rows, "matches": dict(counts) == engine,
             "workload_uids": names, "engine_edges": graph["edges"]})
        expressions = {
            "cpu_cores": 'sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="independent-demo",container!="",container!="POD"}[5m]))',
            "memory_bytes": 'sum by (pod) (container_memory_working_set_bytes{namespace="independent-demo",container!="",container!="POD"})',
            "http_rps": 'sum by (pod) (rate(http_requests_total{namespace="independent-demo"}[5m]))',
            "http_latency_seconds": 'sum by (pod) (rate(http_request_duration_seconds_sum{namespace="independent-demo"}[5m])) / sum by (pod) (rate(http_request_duration_seconds_count{namespace="independent-demo"}[5m]))',
            "http_5xx_ratio": '(sum by (pod) (rate(http_requests_total{namespace="independent-demo",status=~"5.."}[5m])) or (0 * sum by (pod) (rate(http_requests_total{namespace="independent-demo",status!=""}[5m])))) / sum by (pod) (rate(http_requests_total{namespace="independent-demo",status!=""}[5m]))',
        }
        queries = {k: {"expression": q, "result": get(PROM + "/api/v1/query",
                   params={"query": q, "time": now})["data"]["result"]} for k, q in expressions.items()}
        save("prometheus-queries.json", {"timestamp": now, "queries": queries,
             "targets": [{"labels": t["labels"], "health": t["health"], "lastError": t["lastError"]}
                         for t in get(PROM + "/api/v1/targets")["data"]["activeTargets"]]})
        save("readiness.json", get(API + "/onboarding/readiness", params={"namespace": "independent-demo"}))
        save("monitoring.json", get(API + "/monitoring"))
        save("cycles.json", get(API + "/monitoring/cycles", params={"limit": 50}))
        print(json.dumps({"traces": len(traces), "pairs": rows, "matches": dict(counts) == engine}, indent=2))


if __name__ == "__main__":
    main()
