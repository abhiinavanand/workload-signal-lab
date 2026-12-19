"""Read-only inspection of supplemental metrics and available RPC series."""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import extended_telemetry, kube, prometheus
from app.db import Connection, PrometheusConfig, Session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--at", type=float)
    parser.add_argument("--output", default="test-results/m9/extended-telemetry.json")
    args = parser.parse_args()
    with Session() as s:
        context = s.query(Connection).first().context
        endpoint = s.get(PrometheusConfig, 1).endpoint
    inventory = kube.discover(context)
    workloads = [w for w in inventory["workloads"] if w["namespace"] == "independent-demo"]
    now = int(args.at or time.time())
    names = prometheus.request(endpoint, "/api/v1/label/__name__/values", {
        "match[]": '{__name__=~"grpc_.*|rpc_.*"}', "start": now - 900, "end": now})
    report = {"timestamp": now, "context": context, "rpc_metric_names": names,
              "workloads": [{"uid": w["uid"], "name": w["name"],
                            "metrics": extended_telemetry.snapshot(endpoint, w, args.at)}
                           for w in workloads],
              "note": "Prometheus metrics evaluated at the specified time; Kubernetes inventory "
                      "and limits are current. Absent RPC metrics do not prove absence of traffic."}
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"rpc_metric_names": names, "workloads": [
        {"name": w["name"], "states": {k: m["state"] for k, m in w["metrics"].items()}}
        for w in report["workloads"]]}, indent=2))


if __name__ == "__main__":
    main()
