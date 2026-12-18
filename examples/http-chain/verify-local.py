"""Verify actual local OTLP traces; does not claim Kubernetes identity mapping."""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "backend"))
from app.tracing import build_graph  # noqa: E402
processes = []
logs = []


def start(command, env=None):
    log = open("/tmp/trace-chain-process.log", "a")
    logs.append(log)
    process = subprocess.Popen(command, env=env, stdout=log, stderr=log)
    processes.append(process)


try:
    start([str(root / ".local/jaeger-1.68.0-darwin-arm64/jaeger-all-in-one"),
           "--collector.otlp.enabled=true", "--collector.otlp.grpc.host-port=127.0.0.1:14317",
           "--query.http-server.host-port=127.0.0.1:16686", "--memory.max-traces=1000"])
    for name, port in [("payments", 18093), ("orders", 18092), ("gateway", 18091)]:
        env = {**os.environ, "SERVICE_NAME": name, "PORT": str(port), "BIND_HOST": "127.0.0.1",
               "ORDERS_URL": "http://127.0.0.1:18092/",
               "PAYMENTS_URL": "http://127.0.0.1:18093/",
               "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:14317"}
        start([str(root / ".local/chain-venv/bin/python"),
               str(root / "examples/http-chain/app.py")], env)
    with httpx.Client(timeout=3, trust_env=False) as client:
        for _ in range(60):
            try:
                if all(client.get(f"http://127.0.0.1:{p}/health").status_code == 200
                       for p in (18091, 18092, 18093)):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("HTTP chain did not become ready")
        for _ in range(10):
            client.get("http://127.0.0.1:18091/").raise_for_status()
        for _ in range(30):
            time.sleep(1)
            response = client.get("http://127.0.0.1:16686/api/traces",
                                  params={"service": "gateway", "limit": 30})
            response.raise_for_status()
            traces = response.json()["data"]
            graph = build_graph(traces, [])
            if len(graph["edges"]) >= 2:
                break
        else:
            raise RuntimeError("Complete traces did not arrive")
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    print("traces", graph["observed_traces"])
    for edge in graph["edges"]:
        print(names[edge["caller"]], "->", names[edge["callee"]], "count", edge["count"],
              "source", edge["source"], "last", edge["last_observed"])
    trace = next(t for t in traces if len({p["serviceName"] for p in t["processes"].values()}) >= 3)
    print("trace", trace["traceID"])
    for span in trace["spans"]:
        print("span", span["spanID"], "service", trace["processes"][span["processID"]]["serviceName"],
              "parents", [r["spanID"] for r in span.get("references", []) if r["refType"] == "CHILD_OF"])
finally:
    for process in reversed(processes):
        process.terminate()
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    for log in logs:
        log.close()
