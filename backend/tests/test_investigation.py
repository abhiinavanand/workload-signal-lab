from fastapi.testclient import TestClient

from app import anomalies, investigation, main


def workload(uid, ns="demo"):
    return {
        "uid": uid,
        "name": uid,
        "namespace": ns,
        "kind": "Deployment",
        "desired": 1,
        "pods": [
            {
                "uid": uid + "-pod",
                "name": uid + "-pod",
                "ready": 1,
                "phase": "Running",
                "containers": [],
            }
        ],
    }


def test_pipeline_uses_shared_window_and_verified_graph(monkeypatch):
    workloads = [workload("gateway"), workload("payments", "other")]
    monkeypatch.setattr(
        investigation.kube,
        "discover",
        lambda _: {"workloads": workloads, "warnings": [], "events": []},
    )
    monkeypatch.setattr(
        investigation.tracing,
        "fetch_traces",
        lambda endpoint, now, window: (
            [],
            {"failed_services": [], "services_queried": 1, "services_available": 1},
        ),
    )
    monkeypatch.setattr(
        investigation.tracing,
        "build_graph",
        lambda *args: {
            "nodes": [
                {"id": w["uid"], "workload_uid": w["uid"], "identity": "verified_pod_uid"}
                for w in workloads
            ],
            "edges": [
                {
                    "caller": "gateway",
                    "callee": "payments",
                    "count": 1,
                    "last_observed": 990,
                    "source": "jaeger_client_server_spans",
                }
            ],
        },
    )
    calls = []

    def history(endpoint, ns, pods, window, now):
        calls.append((window, now))
        value = 0.03 if ns == "demo" else 0.3
        return {
            "cpu": {
                "state": "available",
                "unit": "cores",
                "points": [{"timestamp": t, "value": value} for t in (960, 975, 990)],
            }
        }

    monkeypatch.setattr(investigation.prometheus, "anomaly_history", history)
    baseline = anomalies.summarize([{"value": 30}] * 5, "cpuMillicores")
    result = investigation.run(
        "dev",
        None,
        "anomaly_topology",
        "prom",
        "jaeger",
        {"gateway": {"cpuMillicores": baseline}, "payments": {"cpuMillicores": baseline}},
        now=1000,
    )
    assert result["suspected_root"] == "payments"
    assert result["coverage"]["verified_edges"] == 1
    assert set(calls) == {(900, 1000)}
    assert result["candidates"][0]["charts"]["cpuMillicores"]
    scoped = investigation.run(
        "dev",
        "demo",
        "anomaly_topology",
        "prom",
        "jaeger",
        {"gateway": {"cpuMillicores": baseline}},
        now=1000,
    )
    assert not scoped["candidates"]


def test_missing_baseline_topology_and_cluster(monkeypatch):
    monkeypatch.setattr(
        investigation.kube,
        "discover",
        lambda _: {"workloads": [workload("a")], "warnings": [], "events": []},
    )
    monkeypatch.setattr(
        investigation.prometheus,
        "anomaly_history",
        lambda *args: {
            "cpu": {
                "state": "available",
                "unit": "cores",
                "points": [{"timestamp": 990, "value": 1}],
            }
        },
    )
    result = investigation.run("dev", "demo", "topology_aware", "prom", None, {}, now=1000)
    assert result["status"] == "insufficient_baseline"
    assert result["algorithm"] == "anomaly_only"

    def fail(_):
        raise OSError("offline")

    monkeypatch.setattr(investigation.kube, "discover", fail)
    try:
        investigation.run("dev", None, "anomaly_only", None, None, {}, now=1000)
    except investigation.ClusterUnavailable:
        pass
    else:
        raise AssertionError("Expected cluster failure")


def test_api_algorithms_snapshot_and_validation():
    client = TestClient(main.app)
    assert client.get("/rca/algorithms").json()["default"] == "anomaly_topology"
    assert client.post("/rca/investigations", json={"algorithm": "unknown"}).status_code == 400
    assert client.post("/rca/investigations", json={"namespace": "../bad"}).status_code == 400
    key = investigation.save_snapshot(
        {
            "algorithm": "anomaly_only",
            "candidates": [{"uid": "a", "charts": {"cpu": []}, "evidence": {"metrics": {}}}],
        }
    )
    assert client.get(f"/rca/investigations/{key}/candidates").json()["candidates"] == [
        {"uid": "a"}
    ]
    assert client.get(f"/rca/investigations/{key}/candidates/a").json()["uid"] == "a"
    assert client.get(f"/rca/investigations/{key}/candidates/missing").status_code == 404
