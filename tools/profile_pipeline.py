"""Read-only, bounded profiling of the monitoring collection path."""
import argparse
import collections
import json
import resource
import sys
import threading
import time
from pathlib import Path

import httpx
from kubernetes import client
from sqlalchemy import event, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import investigation, rca, tracing
from app.db import (
    BaselineSummary,
    Connection,
    PrometheusConfig,
    Session,
    TracingConfig,
    engine,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--namespace", default="independent-demo")
    parser.add_argument("--output", required=True)
    parser.add_argument("--batched", action="store_true")
    parser.add_argument("--cached", action="store_true")
    args = parser.parse_args()
    counts = collections.defaultdict(lambda: {"count": 0, "seconds": 0.0, "errors": 0})
    lock = threading.Lock()

    def record(key, duration, error=False):
        with lock:
            counts[key]["count"] += 1
            counts[key]["seconds"] += duration
            counts[key]["errors"] += int(error)

    original_send = httpx.Client.send

    def send(self, request, *a, **kw):
        start, error = time.perf_counter(), True
        try:
            response = original_send(self, request, *a, **kw)
            error = response.is_error
            return response
        finally:
            key = "prometheus" if request.url.port == 19090 else (
                "jaeger" if request.url.port == 16686 else "http_other")
            record(key, time.perf_counter() - start, error)

    httpx.Client.send = send
    original_kube = client.ApiClient.call_api

    def kube_call(self, *a, **kw):
        start, error = time.perf_counter(), True
        try:
            result = original_kube(self, *a, **kw)
            error = False
            return result
        finally:
            record("kubernetes", time.perf_counter() - start, error)

    client.ApiClient.call_api = kube_call

    @event.listens_for(engine, "before_cursor_execute")
    def before(conn, cursor, statement, parameters, context, executemany):
        context._profile_start = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def after(conn, cursor, statement, parameters, context, executemany):
        record("database", time.perf_counter() - context._profile_start)

    def wrap(obj, name, key):
        fn = getattr(obj, name)
        def wrapped(*a, **kw):
            start = time.perf_counter()
            try:
                return fn(*a, **kw)
            finally:
                record(key, time.perf_counter() - start)
        setattr(obj, name, wrapped)

    wrap(rca, "rank", "rca")
    wrap(tracing, "build_graph", "graph")
    start, cpu = time.perf_counter(), time.process_time()
    with Session() as session:
        context = session.scalar(select(Connection.context).limit(1))
        prom = session.get(PrometheusConfig, 1)
        trace = session.get(TracingConfig, 1)
        baselines = {}
        for b in session.scalars(select(BaselineSummary).where(BaselineSummary.context == context)):
            baselines.setdefault(b.workload_uid, {})[b.metric] = b.summary
    prepared = investigation.prepare(context, trace.endpoint if trace else None, time.time(),
                                     prom.endpoint if prom else None, args.cached)
    result = investigation.run(context, args.namespace, rca.DEFAULT_METHOD,
                               prom.endpoint if prom else None, trace.endpoint if trace else None,
                               baselines, include_observations=True, prepared=prepared,
                               metric_cache={} if args.batched else None)
    report = {"namespace": args.namespace, "context": context, "batched": args.batched,
              "elapsed_seconds": time.perf_counter() - start,
              "process_cpu_seconds": time.process_time() - cpu,
              "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss *
                                (1 if sys.platform == "darwin" else 1024),
              "counts": dict(counts), "coverage": result["coverage"],
              "status": result["status"],
              "note": "Read-only collection equivalent; excludes incident persistence and scheduling."}
    report["cached"] = args.cached
    if args.cached:
        counts.clear()
        start, cpu = time.perf_counter(), time.process_time()
        prepared = investigation.prepare(context, trace.endpoint if trace else None, time.time(),
                                         prom.endpoint if prom else None, True)
        investigation.run(context, args.namespace, rca.DEFAULT_METHOD,
                          prom.endpoint if prom else None, trace.endpoint if trace else None,
                          baselines, include_observations=True, prepared=prepared, metric_cache={})
        report["warm_collection"] = {
            "elapsed_seconds": time.perf_counter() - start,
            "process_cpu_seconds": time.process_time() - cpu, "counts": dict(counts),
        }
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
