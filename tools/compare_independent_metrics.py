"""Compare TraceMesh history points to direct Prometheus queries at the same time."""
import json
import math
from pathlib import Path

import httpx

OUT = Path("test-results/m8/metric-comparison.json")
API = "http://127.0.0.1:8005"
PROM = "http://127.0.0.1:19090"
NS = "independent-demo"


def main():
    rows = []
    with httpx.Client(timeout=90) as client:
        def get(url, **kwargs):
            response = client.get(url, **kwargs)
            response.raise_for_status()
            return response.json()

        for w in get(API + "/discovery", params={"namespace": NS})["workloads"]:
            history = get(API + "/workloads/" + w["uid"] + "/history",
                          params={"namespace": NS, "range_seconds": 3600})["metrics"]
            pods = "|".join(p["name"] for p in w["pods"])
            labels = f'namespace={json.dumps(NS)},pod=~{json.dumps(pods)}'
            resource = labels + ',container!="",container!="POD"'
            requests = f"http_requests_total{{{labels}}}"
            classified = f'http_requests_total{{{labels},status!=""}}'
            errors = f'http_requests_total{{{labels},status=~"5.."}}'
            total = f"http_request_duration_seconds_sum{{{labels}}}"
            count = f"http_request_duration_seconds_count{{{labels}}}"
            queries = {
                "cpu": f"sum(rate(container_cpu_usage_seconds_total{{{resource}}}[5m]) and (time() - timestamp(container_cpu_usage_seconds_total{{{resource}}}) < 120))",
                "memory": f"sum(container_memory_working_set_bytes{{{resource}}} and (time() - timestamp(container_memory_working_set_bytes{{{resource}}}) < 120))",
                "throughput": f"sum(rate({requests}[5m]) and (time() - timestamp({requests}) < 120))",
                "error_rate": f"(sum(rate({errors}[5m]) and (time() - timestamp({errors}) < 120)) or (0 * sum(rate({classified}[5m]) and (time() - timestamp({classified}) < 120)))) / sum(rate({classified}[5m]) and (time() - timestamp({classified}) < 120))",
                "latency": f"sum(rate({total}[5m]) and (time() - timestamp({total}) < 120)) / sum(rate({count}[5m]) and (time() - timestamp({count}) < 120))",
            }
            for name, metric in history.items():
                if not metric["points"]:
                    rows.append({"workload": w["name"], "metric": name, "state": metric["state"]})
                    continue
                point = metric["points"][-1]
                query = queries[name]
                result = get(PROM + "/api/v1/query", params={
                    "query": query, "time": point["timestamp"]})["data"]["result"]
                value = float(result[0]["value"][1]) if result else None
                rows.append({"workload": w["name"], "metric": name, "unit": metric["unit"],
                             "timestamp": point["timestamp"], "tracemesh": point["value"],
                             "prometheus": value, "query": query,
                             "matches": value is not None and math.isclose(
                                 point["value"], value, rel_tol=1e-6, abs_tol=1e-9)})
    OUT.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"compared": sum("matches" in r for r in rows),
                      "mismatches": [r for r in rows if r.get("matches") is False],
                      "unavailable": sum("matches" not in r for r in rows)}, indent=2))


if __name__ == "__main__":
    main()
