"""Bounded Jaeger reads and evidence-backed dependency extraction."""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import networkx as nx

from .credentials import integration_headers
from .prometheus import validate_endpoint


def tags(items):
    return {item["key"]: item.get("value") for item in items or [] if "key" in item}


def jaeger_get(endpoint, path, params=None):
    endpoint = validate_endpoint(endpoint)
    with httpx.Client(timeout=35, follow_redirects=False, trust_env=False) as client:
        response = client.get(endpoint + path, params=params, headers=integration_headers(endpoint, "jaeger"))
        response.raise_for_status()
        body = response.json()
    if body.get("errors"):
        raise ValueError("Jaeger query failed")
    return body.get("data") or []


INFRASTRUCTURE_SERVICES = {
    "jaeger-all-in-one",
    "jaeger",
    "otel-collector",
    "opentelemetry-collector",
    "prometheus",
    "kube-state-metrics",
}


def fetch_traces(endpoint, now, window=900, exclude_infrastructure=False):
    services = jaeger_get(endpoint, "/api/services")
    eligible = [
        s for s in services if not exclude_infrastructure or s not in INFRASTRUCTURE_SERVICES
    ]
    selected = sorted(eligible)[:50]

    def fetch(service):
        try:
            return jaeger_get(
                endpoint,
                "/api/traces",
                {
                    "service": service,
                    "start": int((now - window) * 1_000_000),
                    "end": int(now * 1_000_000),
                    "limit": 20,
                    "tags": json.dumps({"span.kind": "server"}),
                },
            ), None
        except (httpx.HTTPError, ValueError, KeyError):
            return [], service

    with ThreadPoolExecutor(max_workers=5) as pool:
        batches = list(pool.map(fetch, selected))
    traces = {}
    failures = []
    for batch, failure in batches:
        if failure:
            failures.append(failure)
        for trace in batch:
            traces[trace["traceID"]] = trace
    return list(traces.values()), {
        "services_queried": len(selected),
        "services_available": len(services),
        "failed_services": failures,
        "trace_limit_per_service": 20,
        "infrastructure_services_excluded": len(services) - len(eligible),
    }


def build_graph(traces, workloads, now=None, window=900):
    now = time.time() if now is None else now
    pods = {}
    for workload in workloads:
        for pod in workload["pods"]:
            pods[pod["uid"]] = workload
    graph = nx.DiGraph()
    seen = set()
    spans = {}
    for trace in traces:
        processes = trace.get("processes", {})
        tid = trace.get("traceID")
        for span in trace.get("spans", []):
            sid = span.get("spanID")
            if not tid or not sid or (tid, sid) in seen:
                continue
            seen.add((tid, sid))
            start = span.get("startTime", 0) / 1_000_000
            if not now - window <= start <= now:
                continue
            process = processes.get(span.get("processID"), {})
            attrs = {**tags(process.get("tags")), **tags(span.get("tags"))}
            name = process.get("serviceName")
            if not name:
                continue
            uid = attrs.get("k8s.pod.uid") or attrs.get("k8s_pod_uid")
            workload = pods.get(uid)
            namespace = attrs.get("k8s.namespace.name") or attrs.get("k8s_namespace_name")
            if workload and namespace and workload["namespace"] != namespace:
                workload = None
            if workload:
                node_id = workload["uid"]
                node = {
                    "id": node_id,
                    "name": workload["name"],
                    "namespace": workload["namespace"],
                    "kind": workload["kind"],
                    "identity": "verified_pod_uid",
                    "available": workload["available"],
                    "desired": workload["desired"],
                    "restarts": workload["restarts"],
                    "workload_uid": node_id,
                }
            else:
                # An unverified service is never merged into a Kubernetes workload by name.
                identity = f"{namespace or ''}/{name}/{uid or ''}"
                node_id = "unresolved-" + hashlib.sha256(identity.encode()).hexdigest()[:16]
                node = {
                    "id": node_id,
                    "name": name,
                    "namespace": namespace,
                    "kind": "Unresolved",
                    "identity": "unverified",
                    "workload_uid": None,
                }
            spans[(tid, sid)] = (span, attrs, node, start)
            graph.add_node(node_id, **node)
    paired_clients = set()
    for (tid, _), (span, attrs, dest, start) in spans.items():
        if str(attrs.get("span.kind", "")).lower() != "server":
            continue
        parents = [
            r.get("spanID")
            for r in span.get("references", [])
            if r.get("refType") == "CHILD_OF" and r.get("traceID", tid) == tid
        ]
        if len(parents) != 1:
            continue
        parent = spans.get((tid, parents[0]))
        if not parent:
            continue
        _, parent_attrs, source, _ = parent
        if str(parent_attrs.get("span.kind", "")).lower() != "client" or source["id"] == dest["id"]:
            continue
        paired_clients.add((tid, parents[0]))
        duration = span.get("duration")
        latency = (
            duration / 1_000_000 if isinstance(duration, (int, float)) and duration >= 0 else None
        )
        error = (
            attrs.get("error") is True or str(attrs.get("otel.status_code", "")).upper() == "ERROR"
        )
        edge = graph.get_edge_data(source["id"], dest["id"])
        if edge is None:
            graph.add_edge(
                source["id"],
                dest["id"],
                count=0,
                first_observed=start,
                last_observed=start,
                errors=0,
                latency_sum=0.0,
                latency_count=0,
                source="jaeger_client_server_spans",
            )
            edge = graph[source["id"]][dest["id"]]
        edge["count"] += 1
        edge["first_observed"] = min(edge["first_observed"], start)
        edge["last_observed"] = max(edge["last_observed"], start)
        edge["errors"] += int(error)
        if latency is not None:
            edge["latency_sum"] += latency
            edge["latency_count"] += 1
    # A declared peer on an unpaired client span is weaker evidence. Keep it
    # unresolved and label the source explicitly.
    for key, (span, attrs, source, start) in spans.items():
        if key in paired_clients or str(attrs.get("span.kind", "")).lower() != "client":
            continue
        peer = (
            attrs.get("peer.service") or attrs.get("server.address") or attrs.get("net.peer.name")
        )
        if not isinstance(peer, str) or not peer:
            continue
        target = "peer-" + hashlib.sha256(peer.encode()).hexdigest()[:16]
        graph.add_node(
            target,
            id=target,
            name=peer,
            namespace=None,
            kind="External / unresolved",
            identity="unverified",
            workload_uid=None,
        )
        if not graph.has_edge(source["id"], target):
            graph.add_edge(
                source["id"],
                target,
                count=0,
                first_observed=start,
                last_observed=start,
                errors=0,
                latency_sum=0.0,
                latency_count=0,
                source="jaeger_client_peer_attribute",
            )
        edge = graph[source["id"]][target]
        edge["count"] += 1
        edge["first_observed"] = min(edge["first_observed"], start)
        edge["last_observed"] = max(edge["last_observed"], start)
        edge["errors"] += int(
            attrs.get("error") is True or str(attrs.get("otel.status_code", "")).upper() == "ERROR"
        )
        duration = span.get("duration")
        if isinstance(duration, (int, float)) and duration >= 0:
            edge["latency_sum"] += duration / 1_000_000
            edge["latency_count"] += 1
    edges = []
    for source, target, data in graph.edges(data=True):
        data = dict(data)
        total, count = data.pop("latency_sum"), data.pop("latency_count")
        edges.append(
            {
                "caller": source,
                "callee": target,
                **data,
                "mean_latency_seconds": total / count if count else None,
            }
        )
    positions = {}
    if graph:
        # Collapse strongly connected components before assigning left-to-right layers.
        dag = nx.condensation(graph)
        for layer, components in enumerate(nx.topological_generations(dag)):
            members = sorted(n for c in components for n in dag.nodes[c]["members"])
            for index, node_id in enumerate(members):
                positions[node_id] = (layer * 260, (index - (len(members) - 1) / 2) * 100)
    nodes = [
        {**data, "x": positions[node_id][0], "y": positions[node_id][1]}
        for node_id, data in graph.nodes(data=True)
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "observed_traces": len({tid for tid, _ in spans}),
        "window_seconds": window,
        "verified_nodes": sum(
            n["identity"] == "verified_pod_uid" for _, n in graph.nodes(data=True)
        ),
        "unresolved_nodes": sum(n["identity"] == "unverified" for _, n in graph.nodes(data=True)),
    }
