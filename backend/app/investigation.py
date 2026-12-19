"""On-demand read-only investigation snapshots. No background incident management."""

import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from uuid import uuid4

import httpx

from . import anomalies, kube, prometheus, prometheus_batch, rca, tracing

WINDOW = 900
MAX_WORKLOADS = 30
TTL = 600
_snapshots = OrderedDict()
_lock = Lock()


class ClusterUnavailable(Exception):
    pass


def save_snapshot(result):
    key = str(uuid4())
    with _lock:
        now = time.time()
        for old in list(_snapshots):
            if now - _snapshots[old][0] > TTL:
                del _snapshots[old]
        _snapshots[key] = (now, result)
        while len(_snapshots) > 20:
            _snapshots.popitem(last=False)
    return key


def get_snapshot(key):
    with _lock:
        entry = _snapshots.get(key)
        if not entry or time.time() - entry[0] > TTL:
            return None
        return entry[1]


def prepare(context, jaeger_endpoint, now, prom_endpoint, cached=False):
    if cached:
        from .collection_cache import monitoring_cache
        return monitoring_cache.prepare(context, jaeger_endpoint, now, prom_endpoint)
    try:
        inventory = kube.discover(context)
    except Exception as exc:
        raise ClusterUnavailable("Cluster discovery unavailable") from exc
    workloads = inventory["workloads"]
    limitations = list(inventory["warnings"])
    if not prom_endpoint:
        limitations.append("Prometheus is not configured")
    topology = {"nodes": [], "edges": []}
    topology_state = "not_configured"
    if jaeger_endpoint:
        try:
            traces, coverage = tracing.fetch_traces(jaeger_endpoint, now, WINDOW)
            topology = tracing.build_graph(traces, workloads, now, WINDOW)
            topology_state = "available"
            if (
                coverage["failed_services"]
                or coverage["services_queried"] < coverage["services_available"]
            ):
                limitations.append("Trace coverage is partial")
        except (httpx.HTTPError, ValueError, KeyError):
            topology_state = "unavailable"
            limitations.append("Jaeger is unavailable")
    graph = rca.verified_graph(topology, now, WINDOW)
    if graph.number_of_edges() == 0:
        limitations.append("No fresh verified trace edges; anomaly-only fallback")
        topology_state = "incomplete" if topology_state == "available" else topology_state
    return inventory, graph, limitations, topology_state


def run(context, namespace, method, prom_endpoint, jaeger_endpoint, baselines, now=None,
        include_observations=False, prepared=None, metric_cache=None):
    now = time.time() if now is None else now
    policy = anomalies.configured_policy()
    profile = anomalies.profile_config()
    from .db import settings
    if (profile["experimental"] or settings.anomaly_extended_metrics) and metric_cache is None:
        metric_cache = {}
    inventory, graph, limitations, topology_state = prepared or prepare(
        context, jaeger_endpoint, now, prom_endpoint)
    limitations = list(limitations)
    workloads = inventory["workloads"]
    # Query the requested scope and its observed dependency context only.
    relevant = {w["uid"] for w in workloads if not namespace or w["namespace"] == namespace}
    if namespace:
        seeds = set(relevant)
        for uid in seeds:
            relevant.update(rca.ancestors(graph, uid))
            relevant.update(rca.descendants(graph, uid))
    eligible = [w for w in workloads if w["uid"] in relevant]
    selected = sorted(
        eligible, key=lambda w: (bool(namespace and w["namespace"] != namespace), w["uid"])
    )[:MAX_WORKLOADS]
    if len(eligible) > len(selected):
        limitations.append(
            f"Telemetry limited to {len(selected)} of {len(eligible)} relevant workloads"
        )
    events = inventory.get("events", [])

    if metric_cache is not None and prom_endpoint:
        missing = {}
        for w in selected:
            if w["uid"] not in metric_cache and w["pods"]:
                missing.setdefault(w["namespace"], {})[w["uid"]] = [p["name"] for p in w["pods"]]
        for ns, pods in missing.items():
            metric_cache.update(prometheus_batch.collect(
                prom_endpoint, ns, pods, WINDOW, int(now), profile["rate_seconds"],
                settings.anomaly_extended_metrics))

    def collect(w):
        uid = w["uid"]
        metrics = (
            (metric_cache[uid] if metric_cache is not None and uid in metric_cache else
             prometheus.anomaly_history(
                prom_endpoint, w["namespace"], [p["name"] for p in w["pods"]], WINDOW, int(now)
             ))
            if prom_endpoint and w["pods"]
            else {}
        )
        series = anomalies.prometheus_series(metrics)
        ids = {uid, *(p["uid"] for p in w["pods"])}
        related = [
            e
            for e in events
            if e.get("object_uid") in ids
            and e.get("timestamp") is not None
            and now - WINDOW <= e["timestamp"] <= now
        ]
        signals = anomalies.workload_signals(w, now)
        signals += [
            e["reason"]
            for e in related
            if now - e["timestamp"] <= policy.max_age
            and e["reason"] in {"OOMKilled", "CrashLoopBackOff", "ServiceDown", "ProcessKilled"}
        ]
        evidence = anomalies.detect(series, baselines.get(uid, {}), now, signals, policy)
        obs = rca.observation(evidence)
        obs["events"] = related
        states = [m.get("state") for m in metrics.values()]
        obs["telemetry_state"] = ("not_configured" if not prom_endpoint else
            "unavailable" if "error" in states and "available" not in states else
            "partial" if "error" in states else
            "available" if "available" in states else "missing")
        obs["charts"] = series
        return uid, obs

    with ThreadPoolExecutor(max_workers=4) as pool:
        observations = dict(pool.map(collect, selected))
    scope = {w["uid"] for w in selected if not namespace or w["namespace"] == namespace}
    result = rca.rank(observations, graph, method, graph.number_of_edges() > 0, scope=scope)
    by_uid = {w["uid"]: w for w in workloads}
    for candidate in result["candidates"]:
        w = by_uid[candidate["uid"]]
        obs = observations[candidate["uid"]]
        candidate.update(
            name=w["name"],
            namespace=w["namespace"],
            kind=w["kind"],
            charts=obs["charts"],
            evidence=obs["evidence"],
            events=obs["events"],
        )
        candidate["path_edges"] = [
            {"caller": a, "callee": b}
            for path in candidate["paths"]
            for a, b in zip(path, path[1:])
        ]
    scoped = [observations[u] for u in scope]
    has_data = any(
        any(m["status"] in ("healthy", "anomalous") for m in o["evidence"]["metrics"].values())
        or o["events"]
        or o["evidence"]["lifecycle"]
        for o in scoped
    )
    if not result["candidates"] and any(
        any(m["status"] == "anomalous" for m in o["evidence"]["metrics"].values()) for o in scoped
    ):
        result["status"] = "insufficient_evidence"
        limitations.append("Anomalous observations have not met the persistence requirement")
    if not result["candidates"] and not has_data:
        result["status"] = (
            "insufficient_baseline"
            if any(
                any(
                    m["status"] == "insufficient_baseline"
                    for m in o["evidence"]["metrics"].values()
                )
                for o in scoped
            )
            else "insufficient_evidence"
        )
    return {
        **({"observations": {uid: o["evidence"] for uid, o in observations.items()},
            "verified_edges": list(graph.edges()),
            "telemetry_states": {uid: o["telemetry_state"] for uid, o in observations.items()},
            "suspected_roots": result["suspected_roots"]} if include_observations else {}),
        **result,
        "analysis_timestamp": now,
        "window_seconds": WINDOW,
        "context": context,
        "namespace": namespace,
        "topology_state": topology_state,
        "nodes": [
            {"uid": w["uid"], "name": w["name"], "namespace": w["namespace"]} for w in workloads
        ],
        "coverage": {
            "discovered_workloads": len(workloads),
            "observed_workloads": len(selected),
            "scoped_workloads": len(scope),
            "verified_edges": graph.number_of_edges(),
            "prometheus_configured": bool(prom_endpoint),
        },
        "limitations": limitations
        + [
            "Scores are heuristics, not probabilities",
            "Dependency paths are hypotheses, not proof of causation",
        ],
    }
