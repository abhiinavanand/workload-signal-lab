"""Bounded synthetic component benchmark. No cluster or production database writes."""
import argparse
import json
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import anomalies, rca
from app.db import Base, MonitoringCycle


def run(n, directory):
    engine = create_engine("sqlite:///" + str(Path(directory) / f"bench-{n}.sqlite"))
    Base.metadata.create_all(engine)
    tracemalloc.start()
    start, cpu = time.perf_counter(), time.process_time()
    baseline = {"cpuMillicores": anomalies.summarize([{"value": 30}] * 10, "cpuMillicores")}
    points = lambda value: [{"timestamp": t, "value": value} for t in (100, 115, 130)]
    observations = {}
    for i in range(n):
        evidence = anomalies.detect({"cpuMillicores": points(200 if i == n - 1 else 30)},
                                   baseline, 130)
        observations[str(i)] = rca.observation(evidence)
    detect_seconds = time.perf_counter() - start
    t = time.perf_counter()
    topology = {"nodes": [{"id": str(i), "workload_uid": str(i), "identity": "verified_pod_uid"}
                          for i in range(n)],
                "edges": [{"caller": str(i), "callee": str(i + 1), "count": 1,
                           "last_observed": 130, "source": "jaeger_client_server_spans"}
                          for i in range(n - 1)]}
    graph = rca.verified_graph(topology, 130, 900)
    graph_seconds = time.perf_counter() - t
    t = time.perf_counter()
    ranked = rca.rank(observations, graph)
    rca_seconds = time.perf_counter() - t
    t = time.perf_counter()
    with Session(engine) as s, s.begin():
        s.add(MonitoringCycle(id=str(n), worker_id="synthetic", started_at=130,
                              finished_at=131, elapsed_seconds=1, status="completed",
                              context="synthetic"))
    db_seconds = time.perf_counter() - t
    elapsed, cpu_seconds = time.perf_counter() - start, time.process_time() - cpu
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    payload = {"workloads": list(observations), "candidates": [c["uid"] for c in ranked["candidates"]]}
    app = FastAPI()
    @app.get("/snapshot")
    def snapshot():
        return payload
    with TestClient(app) as client:
        times = []
        for _ in range(10):
            t = time.perf_counter()
            response = client.get("/snapshot")
            response.raise_for_status()
            times.append(time.perf_counter() - t)
    engine.dispose()
    return {"workloads": n, "edges": graph.number_of_edges(), "cycle_seconds": elapsed,
            "cpu_seconds": cpu_seconds, "detection_seconds": detect_seconds,
            "graph_seconds": graph_seconds, "rca_seconds": rca_seconds,
            "sqlite_write_seconds": db_seconds, "peak_python_bytes": peak,
            "api_median_seconds": statistics.median(times), "api_samples": len(times)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tracemesh-bench-") as directory:
        rows = [run(n, directory) for n in (10, 50, 100, 250, 500)]
    result = {"method": "Synthetic chain, one anomalous workload; in-process detection, graph, "
              "RCA and one SQLite cycle write. Excludes network collection and PostgreSQL. "
              "API measures in-process snapshot serialization, 10 requests per size. "
              "Memory is tracemalloc peak, not RSS. One cycle per size.", "rows": rows}
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
