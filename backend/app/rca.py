"""Read-only RCA scoring. Edges point from caller to callee; hypotheses flow upstream."""

from collections import deque

import networkx as nx

METHODS = {
    "anomaly_only": (1.0, 0.0, 0.0),
    "anomaly_topology": (0.625, 0.375, 0.0),
    "anomaly_temporal": (0.7143, 0.0, 0.2857),
    "topology_aware": (0.5, 0.3, 0.2),
    "evidence_topology_aware": (0.5, 0.3, 0.2),
}
DEFAULT_METHOD = "anomaly_topology"


def profile(metrics, lifecycle):
    names = set(metrics)
    intrinsic = bool(names & {"cpuMillicores", "cpuThrottledRatio", "memoryMb"})
    life = bool(names & {"restarts", "availability"} or lifecycle)
    local = bool(names & {"latencyMs", "errorRate"})
    drop = "throughputRps" in names and metrics["throughputRps"].get("z_score", 0) < 0
    return {
        "intrinsic": intrinsic,
        "lifecycle": life,
        "local": local,
        "throughput_drop": drop,
        "propagatable": local,
        "starvation_only": drop and not (intrinsic or life or local),
    }


def observation(evidence):
    """Adapt the existing detector's evidence without synthesizing missing metrics."""
    metrics = {
        k: v
        for k, v in evidence["metrics"].items()
        if v["status"] == "anomalous" and v["persistent"]
    }
    events = evidence.get("lifecycle", [])
    maximum = max((m["severity"] for m in metrics.values()), default=0)
    severity = max(
        min(1, maximum + min(0.15, max(0, len(metrics) - 1) * 0.06)),
        max((e["severity"] for e in events), default=0),
    )
    times = [m["onset"] for m in metrics.values() if m.get("onset") is not None]
    if events and not times:
        times = [evidence["evaluated_at"]]
    return {
        "severity": round(severity, 4),
        "onset": min(times) if times else None,
        "profile": profile(metrics, events),
        "metrics": metrics,
        "events": events,
        "evidence": evidence,
    }


def verified_graph(topology, now, window):
    graph = nx.DiGraph()
    nodes = {
        n["id"]: n
        for n in topology.get("nodes", [])
        if n.get("identity") == "verified_pod_uid" and n.get("workload_uid") == n["id"]
    }
    graph.add_nodes_from(nodes)
    for e in topology.get("edges", []):
        if (
            e.get("source") == "jaeger_client_server_spans"
            and e.get("caller") in nodes
            and e.get("callee") in nodes
            and e.get("count", 0) > 0
            and now - window <= e.get("last_observed", 0) <= now
        ):
            graph.add_edge(e["caller"], e["callee"], **e)
    return graph


def ancestors(graph, node):
    return nx.ancestors(graph, node) if node in graph else set()


def descendants(graph, node):
    return nx.descendants(graph, node) if node in graph else set()


def evidence_path(graph, source, target):
    if source not in graph or target not in graph:
        return []
    queue = deque([[source]])
    visited = {source}
    while queue:
        path = queue.popleft()
        if path[-1] == target:
            return path
        for neighbor in sorted(graph.successors(path[-1])):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append([*path, neighbor])
    return []


def rank(
    observations,
    graph,
    method=DEFAULT_METHOD,
    topology_available=True,
    research_compatible=False,
    scope=None,
):
    if method not in METHODS:
        raise ValueError("Unsupported RCA algorithm")
    requested = method
    if not topology_available or graph.number_of_edges() == 0:
        method = "anomaly_only"
    weights = METHODS[method]
    active = {s for s, o in observations.items() if o["severity"] >= 0.35}
    nonstarved = {s for s in active if not observations[s]["profile"].get("starvation_only")}
    basis = (nonstarved or active) if method == "evidence_topology_aware" else active
    times = [observations[s]["onset"] for s in basis if observations[s]["onset"] is not None]
    low, high = (min(times), max(times)) if times else (None, None)
    candidates = []
    selected = set(observations if research_compatible and active else active)
    if scope is not None:
        selected &= set(scope)
    for s in sorted(selected):
        o = observations[s]
        prof = o["profile"]
        up, down = ancestors(graph, s), descendants(graph, s)
        raw = a = o.get("raw_severity", o["severity"]) if research_compatible else o["severity"]
        p = len(up & active) / len(up) if up and s in active else 0
        t = (
            (high - o["onset"]) / (high - low)
            if high is not None and low is not None and high > low and o["onset"] is not None
            else 1
        )
        if s not in active:
            t = 0
        role = "anomaly"
        affected = sorted(up & active)
        if method == "evidence_topology_aware" and s in active:
            if prof.get("starvation_only"):
                a = round(raw * (0.12 if up & nonstarved else 0.4), 4)
                role = "downstream_starvation_victim" if up & nonstarved else "throughput_drop_weak"
            else:
                intrinsic = prof.get("intrinsic") or prof.get("lifecycle")
                explaining = [
                    d
                    for d in down & nonstarved
                    if (
                        o["onset"] is None
                        or observations[d]["onset"] is None
                        or observations[d]["onset"] <= o["onset"] + 1.5
                    )
                    and (
                        observations[d]["severity"] >= raw * 0.65
                        or observations[d]["profile"].get("intrinsic")
                        or observations[d]["profile"].get("lifecycle")
                    )
                ]
                if not intrinsic and explaining:
                    a, role = round(raw * 0.72, 4), "dependency_induced_symptom"
                else:
                    role = "intrinsic_fault_candidate" if intrinsic else "local_app_fault_candidate"
            consistent = []
            if not prof.get("starvation_only"):
                for u in sorted(up & active):
                    other = observations[u]
                    q = other["profile"]
                    if not q.get("propagatable"):
                        continue
                    before = (
                        other["onset"] is None
                        or o["onset"] is None
                        or other["onset"] <= o["onset"] + 0.5
                    )
                    earlier = (
                        other["onset"] is not None
                        and o["onset"] is not None
                        and other["onset"] < o["onset"] - 1
                    )
                    if ((q.get("intrinsic") or q.get("lifecycle")) and before) or earlier:
                        continue
                    consistent.append(u)
            starved = [
                d for d in down & active if observations[d]["profile"].get("starvation_only")
            ]
            p = (
                0
                if prof.get("starvation_only")
                else min(
                    1,
                    (
                        len(consistent) / len(up) + 0.5 * len(starved) / len(down)
                        if down
                        else len(consistent) / len(up)
                    )
                    if up
                    else (len(starved) / len(down) if down else 0),
                )
            )
            p = round(p, 4)
            t = 0 if prof.get("starvation_only") else t
            affected = sorted(set(consistent + starved))
        p, t = round(p, 4), round(t, 4)
        score = round(min(1, max(0, sum(w * v for w, v in zip(weights, (a, p, t))))), 4)
        paths = [
            evidence_path(graph, u, s) if u in up else evidence_path(graph, s, u)
            for u in affected
            if u in up or u in down
        ]
        candidates.append(
            {
                "uid": s,
                "score": score,
                "anomaly_score": a,
                "raw_anomaly_score": raw,
                "propagation_score": p,
                "temporal_score": t,
                "role": role,
                "affected": affected,
                "paths": [p for p in paths if len(p) > 1],
                "downstream_count": len(down),
                "onset": o["onset"],
                "metrics": o.get("metrics", {}),
                "events": o.get("events", []),
                "profile": prof,
            }
        )
    candidates.sort(
        key=lambda c: (
            -c["score"],
            -c["anomaly_score"],
            -c["propagation_score"],
            c["downstream_count"],
            c["uid"],
        )
    )
    for i, c in enumerate(candidates, 1):
        c["rank"] = i
    # Separate components of anomalous services connected by directed dependency paths.
    components = nx.Graph()
    scoped_active = active & selected
    components.add_nodes_from(scoped_active)
    for s in scoped_active:
        for d in descendants(graph, s) & scoped_active:
            components.add_edge(s, d)
    groups = [sorted(group) for group in nx.connected_components(components)]
    groups.sort()
    roots = []
    for group in groups:
        eligible = [
            c
            for c in candidates
            if c["uid"] in group
            and not c["profile"].get("starvation_only")
            and c["role"] != "dependency_induced_symptom"
        ]
        if eligible:
            # Independent intrinsic/lifecycle evidence can support multiple causes
            # even when the services have an observed dependency between them.
            intrinsic = [
                c
                for c in eligible
                if c["profile"].get("intrinsic") or c["profile"].get("lifecycle")
            ]
            corroborated = [
                c for c in eligible if c["profile"].get("local") and c["propagation_score"] > 0
            ]
            roots.extend(c["uid"] for c in (intrinsic or corroborated[:1]))
    roots.sort(key=lambda uid: next(c["rank"] for c in candidates if c["uid"] == uid))
    return {
        "algorithm": method,
        "requested_algorithm": requested,
        "weights": dict(zip(("A", "P", "T"), weights)),
        "score_is_probability": False,
        "candidates": candidates,
        "components": groups,
        "suspected_roots": roots,
        "suspected_root": roots[0] if roots else None,
        "status": "localized"
        if roots
        else "insufficient_evidence"
        if scoped_active
        else "no_anomalies",
    }


def evaluation(records):
    """Fault-only Top-1, Top-3 and MRR. Labels stay outside the ranking engine."""
    faults = [r for r in records if r.get("target") is not None]
    ranks = []
    for r in faults:
        order = r["ranking"]
        ranks.append(order.index(r["target"]) + 1 if r["target"] in order else None)
    n = len(ranks)
    return {
        "fault_runs": n,
        "top1": sum(x == 1 for x in ranks) / n if n else None,
        "top3": sum(x is not None and x <= 3 for x in ranks) / n if n else None,
        "mrr": sum(1 / x for x in ranks if x) / n if n else None,
    }
