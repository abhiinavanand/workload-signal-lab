import networkx as nx
import pytest

from app import rca


def obs(severity=0.9, onset=100, intrinsic=False, local=False, life=False, drop=False):
    metrics = {}
    if intrinsic:
        metrics["cpuMillicores"] = {"z_score": 8}
    if local:
        metrics["latencyMs"] = {"z_score": 8}
    if drop:
        metrics["throughputRps"] = {"z_score": -8}
    events = [{"reason": "OOMKilled"}] if life else []
    return {
        "severity": severity,
        "onset": onset,
        "profile": rca.profile(metrics, events),
        "metrics": metrics,
        "events": events,
    }


def graph(*edges):
    g = nx.DiGraph()
    g.add_edges_from(edges)
    return g


def by_id(result):
    return {c["uid"]: c for c in result["candidates"]}


@pytest.mark.parametrize("method", list(rca.METHODS))
def test_single_cpu_or_memory_and_lifecycle(method):
    result = rca.rank(
        {"cpu": obs(intrinsic=True), "healthy": obs(0)}, graph(("healthy", "cpu")), method
    )
    assert result["suspected_root"] == "cpu"
    assert result["score_is_probability"] is False
    crash = rca.rank({"crash": obs(life=True)}, graph(), method)
    assert crash["suspected_root"] == "crash"
    assert crash["algorithm"] == "anomaly_only"


def test_downstream_propagation_and_evidence_roles():
    g = graph(("gateway", "orders"), ("orders", "payments"))
    observations = {
        "gateway": obs(0.65, 102, local=True),
        "orders": obs(0.7, 101, local=True),
        "payments": obs(0.95, 100, intrinsic=True),
    }
    result = rca.rank(observations, g, "evidence_topology_aware")
    c = by_id(result)
    assert result["suspected_root"] == "payments"
    assert c["payments"]["propagation_score"] == 1
    assert c["gateway"]["role"] == "dependency_induced_symptom"
    assert c["orders"]["role"] == "dependency_induced_symptom"
    assert ["gateway", "orders", "payments"] in c["payments"]["paths"]
    assert rca.ancestors(g, "payments") == {"gateway", "orders"}


def test_independent_components_and_passive_starvation():
    g = graph(("orders", "payments"), ("orders", "inventory"))
    observations = {
        "orders": obs(0.95, 100, intrinsic=True),
        "payments": obs(0.8, 101, drop=True),
        "inventory": obs(0.9, 99, life=True),
    }
    result = rca.rank(observations, g, "evidence_topology_aware")
    c = by_id(result)
    assert c["payments"]["role"] == "downstream_starvation_victim"
    assert c["payments"]["anomaly_score"] == 0.096
    assert "payments" not in result["suspected_roots"]
    independent = rca.rank(
        {"a": obs(intrinsic=True), "b": obs(life=True)}, graph(), "evidence_topology_aware"
    )
    assert set(independent["suspected_roots"]) == {"a", "b"}
    assert len(independent["components"]) == 2


def test_cycles_ties_and_paths_are_deterministic():
    g = graph(("b", "a"), ("a", "b"), ("a", "c"), ("b", "c"))
    observations = {s: obs(intrinsic=True) for s in ("c", "b", "a")}
    one = rca.rank(observations, g, "anomaly_topology")
    two = rca.rank(
        dict(reversed(list(observations.items()))),
        graph(*reversed(list(g.edges))),
        "anomaly_topology",
    )
    assert one == two
    assert rca.evidence_path(g, "a", "c") == ["a", "c"]
    assert rca.evidence_path(g, "c", "a") == []
    assert "a" not in rca.ancestors(g, "a")
    tied = rca.rank({"z": obs(), "a": obs()}, graph(), "anomaly_only")
    assert [c["uid"] for c in tied["candidates"]] == ["a", "z"]


def test_missing_stale_unverified_topology_and_scope():
    nodes = [{"id": s, "workload_uid": s, "identity": "verified_pod_uid"} for s in ("a", "b")]
    nodes.append({"id": "x", "identity": "unverified"})
    edges = [
        {
            "caller": "a",
            "callee": "b",
            "count": 1,
            "last_observed": 10,
            "source": "jaeger_client_server_spans",
        },
        {
            "caller": "b",
            "callee": "x",
            "count": 2,
            "last_observed": 100,
            "source": "jaeger_client_server_spans",
        },
        {
            "caller": "b",
            "callee": "a",
            "count": 1,
            "last_observed": 100,
            "source": "jaeger_client_peer_attribute",
        },
    ]
    g = rca.verified_graph({"nodes": nodes, "edges": edges}, 200, 100)
    assert not g.edges
    result = rca.rank(
        {"a": obs(intrinsic=True), "b": obs(local=True)}, g, "topology_aware", scope={"b"}
    )
    assert result["algorithm"] == "anomaly_only"
    assert [c["uid"] for c in result["candidates"]] == ["b"]


def test_healthy_missing_and_starvation_abstention():
    assert rca.rank({"a": obs(0)}, graph())["status"] == "no_anomalies"
    assert rca.rank({"a": obs(drop=True)}, graph())["status"] == "insufficient_evidence"
    assert rca.evaluation(
        [
            {"target": "a", "ranking": ["b", "a"]},
            {"target": "b", "ranking": []},
            {"target": None, "ranking": []},
        ]
    ) == {"fault_runs": 2, "top1": 0, "top3": 0.5, "mrr": 0.25}


def test_temporal_weights_and_invalid_method():
    result = rca.rank({"a": obs(0.8, 100), "b": obs(0.8, 110)}, graph(("a", "b")), "topology_aware")
    assert by_id(result)["a"]["temporal_score"] == 1
    assert by_id(result)["b"]["temporal_score"] == 0
    assert result["weights"] == {"A": 0.5, "P": 0.3, "T": 0.2}
    with pytest.raises(ValueError):
        rca.rank({}, graph(), "unknown")


def test_multiple_intrinsic_failures_on_connected_services():
    result = rca.rank(
        {"a": obs(intrinsic=True), "b": obs(life=True)},
        graph(("a", "b")),
        "evidence_topology_aware",
    )
    assert set(result["suspected_roots"]) == {"a", "b"}


def test_local_symptom_without_corroboration_abstains():
    result = rca.rank({"a": obs(local=True)}, graph(), "anomaly_topology")
    assert result["candidates"]
    assert result["suspected_root"] is None
    assert result["status"] == "insufficient_evidence"
