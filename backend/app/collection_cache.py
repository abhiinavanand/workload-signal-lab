"""Bounded process-local inventory and trace cache for the monitoring leader."""
from threading import Lock

import networkx as nx

from . import kube, rca, tracing


class CollectionCache:
    def __init__(self, inventory_ttl=30, trace_interval=60, window=900, max_traces=1000):
        self.inventory_ttl = inventory_ttl
        self.trace_interval = trace_interval
        self.window = window
        self.max_traces = max_traces
        self.lock = Lock()
        self.key = None
        self.inventory = None
        self.inventory_at = 0
        self.trace_at = 0
        self.last_trace_success = None
        self.trace_failed = False
        self.traces = {}
        self.graph = nx.DiGraph()
        self.graph_signature = None
        self.next_expiry = 0
        self.coverage = {}

    def prepare(self, context, endpoint, now, prom_endpoint):
        with self.lock:
            key = (context, endpoint)
            if key != self.key:
                self.key = key
                self.inventory = None
                self.trace_at = 0
                self.last_trace_success = None
                self.trace_failed = False
                self.traces = {}
                self.graph = nx.DiGraph()
                self.graph_signature = None
                self.next_expiry = 0
                self.coverage = {}
            if self.inventory is None or now - self.inventory_at >= self.inventory_ttl:
                try:
                    inventory = kube.discover(context)
                except Exception as exc:
                    from .investigation import ClusterUnavailable
                    raise ClusterUnavailable("Cluster discovery unavailable") from exc
                self.inventory, self.inventory_at = inventory, now
            inventory = self.inventory
            limitations = list(inventory["warnings"])
            if not prom_endpoint:
                limitations.append("Prometheus is not configured")
            if not endpoint:
                return inventory, nx.DiGraph(), limitations + ["Jaeger is not configured"], "not_configured"
            changed = False
            if not self.trace_at or now - self.trace_at >= self.trace_interval:
                try:
                    lookback = (min(self.window, int(now - self.last_trace_success + 15))
                                if self.last_trace_success else self.window)
                    batch, self.coverage = tracing.fetch_traces(endpoint, now, lookback)
                    if (self.coverage.get("services_queried", 0) > 0 and
                            len(self.coverage.get("failed_services", [])) ==
                            self.coverage["services_queried"]):
                        raise ValueError("All trace queries failed")
                    for trace in batch:
                        tid = trace.get("traceID")
                        if tid and self.traces.get(tid) != trace:
                            self.traces[tid] = trace
                            changed = True
                    self.trace_at, self.trace_failed = now, False
                    self.last_trace_success = now
                except Exception:
                    # Preserve history internally, but do not present it as current.
                    self.trace_at, self.trace_failed = now, True
            if self.trace_failed:
                return inventory, nx.DiGraph(), limitations + ["Jaeger is unavailable"], "unavailable"
            def latest(trace):
                return max((s.get("startTime", 0) / 1e6 for s in trace.get("spans", [])), default=0)
            expired = [tid for tid, t in self.traces.items() if latest(t) < now - self.window]
            for tid in expired:
                del self.traces[tid]
                changed = True
            if len(self.traces) > self.max_traces:
                for tid in sorted(self.traces, key=lambda t: latest(self.traces[t]))[:-self.max_traces]:
                    del self.traces[tid]
                changed = True
                limitations.append("Trace cache reached its capacity")
            signature = tuple(sorted((w["uid"], w["namespace"], tuple(sorted(p["uid"] for p in w["pods"])))
                                     for w in inventory["workloads"]))
            if changed or signature != self.graph_signature or now >= self.next_expiry:
                topology = tracing.build_graph(list(self.traces.values()), inventory["workloads"], now, self.window)
                self.graph = rca.verified_graph(topology, now, self.window)
                self.graph_signature = signature
                expires = [s.get("startTime", 0) / 1e6 + self.window
                           for t in self.traces.values() for s in t.get("spans", [])
                           if s.get("startTime", 0) / 1e6 >= now - self.window]
                self.next_expiry = min(expires, default=now + self.window) + 0.001
            if self.coverage.get("failed_services") or (
                self.coverage.get("services_queried", 0) < self.coverage.get("services_available", 0)
            ):
                limitations.append("Trace coverage is partial")
            state = "available" if self.graph.number_of_edges() else "incomplete"
            if state == "incomplete":
                limitations.append("No fresh verified trace edges; anomaly-only fallback")
            return inventory, self.graph.copy(), limitations, state

    def freshness(self, now):
        with self.lock:
            edges = list(self.graph.edges(data=True))
            current = sum(now - 2 * self.trace_interval <= e["last_observed"] <= now
                          for _, _, e in edges)
            return {
                "inventory_updated_at": self.inventory_at or None,
                "last_trace_success_at": self.last_trace_success,
                "trace_refresh_failed": self.trace_failed,
                "cached_traces": len(self.traces),
                "evidence_window_seconds": self.window,
                "refresh_interval_seconds": self.trace_interval,
                "current_edges": current if not self.trace_failed else 0,
                "historical_edges": len(edges) - current if not self.trace_failed else 0,
                "last_edge_observed_at": max((e["last_observed"] for _, _, e in edges), default=None),
            }


monitoring_cache = CollectionCache()
