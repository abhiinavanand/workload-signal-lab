import math

import pytest

from app.anomalies import (
    Policy,
    detect,
    evaluate,
    lifecycle,
    prepare_baselines,
    prometheus_series,
    summarize,
    workload_signals,
)


def points(values, start=100, step=15):
    return [{"timestamp": start + i * step, "value": v} for i, v in enumerate(values)]


def baseline(name, value):
    return summarize(points([value] * 5), name)


@pytest.mark.parametrize(
    "name,normal,spike",
    [
        ("cpuMillicores", 30, 150),
        ("memoryMb", 60, 110),
        ("latencyMs", 25, 80),
        ("errorRate", 0.01, 0.2),
        ("throughputRps", 10, 4),
        ("availability", 1, 0.5),
        ("restarts", 0, 1),
        ("cpuThrottledRatio", 0, 0.2),
    ],
)
def test_directional_detection(name, normal, spike):
    ref = baseline(name, normal)
    assert evaluate(name, normal, ref)["status"] == "healthy"
    result = evaluate(name, spike, ref)
    assert result["status"] == "anomalous"
    assert 0.35 <= result["severity"] <= 1
    assert result["z_score"] != 0


def test_direction_and_meaningful_delta_guards():
    ref = baseline("cpuMillicores", 100)
    assert evaluate("cpuMillicores", 0, ref)["status"] == "healthy"
    policy = Policy(floors={"cpuMillicores": 1}, deltas={"cpuMillicores": 40})
    ref = summarize(points([100] * 5), "cpuMillicores", policy)
    assert evaluate("cpuMillicores", 105, ref, policy)["status"] == "healthy"
    assert evaluate("throughputRps", 20, baseline("throughputRps", 10))["status"] == "anomalous"


def test_sample_variance_floor_missing_and_insufficient():
    ref = summarize(points([1, 2, 3, None, float("nan")]), "cpuMillicores")
    assert ref["mean"] == 2
    assert ref["raw_std"] == 1
    assert ref["std"] == 15
    assert ref["missing_count"] == 2
    assert not ref["sufficient"]
    assert evaluate("cpuMillicores", 200, ref)["status"] == "insufficient_baseline"
    for value in (None, float("nan"), float("inf"), True):
        assert evaluate("cpuMillicores", value, ref)["status"] == "missing"
    assert summarize([], "memoryMb")["mean"] is None


def test_persistence_distinct_timestamps_gaps_and_staleness():
    refs = {"cpuMillicores": baseline("cpuMillicores", 30)}
    samples = points([30, 150, 150, 150])
    samples.append(samples[-1])
    result = detect({"cpuMillicores": samples}, refs, 145)
    assert result["is_anomalous"]
    assert result["metrics"]["cpuMillicores"]["consecutive"] == 3
    assert result["metrics"]["cpuMillicores"]["onset"] == 115
    assert not detect({"cpuMillicores": samples}, refs, 300)["is_anomalous"]
    assert (
        detect({"cpuMillicores": samples}, refs, 300)["metrics"]["cpuMillicores"]["status"]
        == "stale"
    )
    assert not detect({"cpuMillicores": points([150, None, 150])}, refs, 130)["is_anomalous"]
    assert not detect({"cpuMillicores": points([150, 150, 150], step=60)}, refs, 220)[
        "is_anomalous"
    ]
    assert detect({}, refs, 100)["metrics"]["cpuMillicores"]["status"] == "missing"


def test_lifecycle_immediate_without_baseline():
    result = detect({}, {}, 100, ["OOMKilled", "OOMKilled", "CrashLoopBackOff"])
    assert result["is_anomalous"] and result["severity"] == 0.95
    assert len(result["lifecycle"]) == 2
    assert lifecycle(["Completed", "Unknown"]) == []
    workload = {
        "desired": 1,
        "pods": [{"ready": 0, "phase": "Running", "containers": [{"reason": "CrashLoopBackOff"}]}],
    }
    assert set(workload_signals(workload)) == {"CrashLoopBackOff", "ServiceDown"}
    workload["pods"] = []
    assert workload_signals(workload) == []


def test_capture_requires_fresh_healthy_evidence_and_rejects_contamination():
    series = {"cpuMillicores": points([30] * 5)}
    saved = prepare_baselines(series, {}, 160)
    assert saved["cpuMillicores"]["healthy_attested"]
    with pytest.raises(ValueError, match="failure"):
        prepare_baselines(series, saved, 160, ["OOMKilled"])
    with pytest.raises(ValueError, match="Incident"):
        prepare_baselines({"cpuMillicores": points([30, 30, 30, 30, 150])}, saved, 160)
    with pytest.raises(ValueError, match="fresh"):
        prepare_baselines(series, {}, 500)
    with pytest.raises(ValueError, match="fresh"):
        prepare_baselines({"cpuMillicores": points([30] * 4)}, {}, 145)
    assert saved["cpuMillicores"]["mean"] == 30


def test_prometheus_units_and_absent_series():
    converted = prometheus_series(
        {
            "cpu": {"state": "available", "unit": "cores", "points": points([0.12])},
            "memory": {"state": "available", "unit": "bytes", "points": points([1048576])},
            "latency": {"state": "available", "unit": "seconds", "points": points([0.2])},
            "error_rate": {"state": "unavailable", "unit": "ratio", "points": []},
        }
    )
    assert converted["cpuMillicores"][0]["value"] == 120
    assert converted["memoryMb"][0]["value"] == 1
    assert converted["latencyMs"][0]["value"] == 200
    assert "errorRate" not in converted
    assert math.isfinite(converted["cpuMillicores"][0]["value"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_samples": 1},
        {"consecutive": 0},
        {"floors": {"unknown": 1}},
        {"deltas": {"memoryMb": -1}},
    ],
)
def test_invalid_policy(kwargs):
    with pytest.raises(ValueError):
        Policy(**kwargs)


def test_api_evidence_and_capture_guards(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    workload = {
        "uid": "uid",
        "pods": [
            {"name": "pod", "ready": 0, "phase": "Running", "containers": [{"reason": "OOMKilled"}]}
        ],
        "desired": 1,
    }
    monkeypatch.setattr(main, "anomaly_workload", lambda *args: ("dev", workload))
    monkeypatch.setattr(main, "configured_prometheus", lambda: None)
    monkeypatch.setattr(main, "load_baselines", lambda *args: {})
    from contextlib import nullcontext

    monkeypatch.setattr(main, "Session", lambda: nullcontext(None))
    client = TestClient(main.app)
    response = client.get("/workloads/uid/anomalies", params={"namespace": "dev"})
    assert response.status_code == 200
    assert response.json()["telemetry_state"] == "not_configured"
    assert response.json()["lifecycle"][0]["reason"] == "OOMKilled"
    response = client.post(
        "/workloads/uid/baselines",
        params={"namespace": "dev"},
        json={"healthy_window_confirmed": False},
    )
    assert response.status_code == 400


def test_recent_termination_only():
    pod = {
        "ready": 1,
        "phase": "Running",
        "containers": [{"last_termination": {"reason": "OOMKilled", "finished_at": 90}}],
    }
    workload = {"desired": 1, "pods": [pod]}
    assert workload_signals(workload, now=100) == ["OOMKilled"]
    assert workload_signals(workload, now=300) == []


def test_capture_api_persists_attested_summary(monkeypatch):
    import time
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from app import main, prometheus

    now = int(time.time())
    workload = {"uid": "uid", "pods": [{"name": "pod", "containers": [], "ready": 1}], "desired": 1}
    session = MagicMock()

    class Sessions:
        def begin(self):
            return nullcontext(session)

    monkeypatch.setattr(main, "Session", Sessions())
    monkeypatch.setattr(main, "anomaly_workload", lambda *args: ("dev", workload))
    monkeypatch.setattr(main, "configured_prometheus", lambda: "http://localhost:9090")
    monkeypatch.setattr(main, "load_baselines", lambda *args: {})
    monkeypatch.setattr(
        prometheus,
        "anomaly_history",
        lambda *args: {
            "cpu": {
                "state": "available",
                "unit": "cores",
                "points": points([0.03] * 5, start=now - 60),
            }
        },
    )
    response = TestClient(main.app).post(
        "/workloads/uid/baselines",
        params={"namespace": "demo"},
        json={"healthy_window_confirmed": True},
    )
    assert response.status_code == 200
    assert response.json()["baselines"]["cpuMillicores"]["mean"] == 30
    assert session.merge.call_count == 1


def test_anomaly_history_uses_distinct_scrape_timestamps(monkeypatch):
    from app import prometheus

    monkeypatch.setattr(
        prometheus,
        "history",
        lambda *args: {
            "cpu": {
                "state": "available",
                "unit": "cores",
                "points": [
                    {"timestamp": 100, "value": 0.1},
                    {"timestamp": 115, "value": 0.1},
                    {"timestamp": 130, "value": 0.2},
                ],
            }
        },
    )
    monkeypatch.setattr(
        prometheus,
        "request",
        lambda *args: {"result": [{"values": [[100, "95"], [115, "95"], [130, "125"]]}]},
    )
    result = prometheus.anomaly_history("http://localhost", "demo", ["pod"], 900, 130)
    assert result["cpu"]["points"] == [
        {"timestamp": 95, "value": 0.1},
        {"timestamp": 125, "value": 0.2},
    ]
