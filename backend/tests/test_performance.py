
import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import anomalies, collection_cache, extended_telemetry, prometheus_batch
from app.db import Base, BaselineSummary, ProfileBaseline, baseline_rows, settings


def test_profiles_keep_default_and_separate_baselines(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(BaselineSummary(context="c", workload_uid="u", metric="cpuMillicores",
                              summary={"mean": 1}, captured_at=1))
        s.add(ProfileBaseline(context="c", workload_uid="u", metric="cpuMillicores",
                              profile="fast", summary={"mean": 2}, captured_at=1))
        s.commit()
        monkeypatch.setattr(settings, "detection_profile", "conservative")
        assert baseline_rows(s, "c", "u")[0].summary["mean"] == 1
        assert anomalies.profile_config()["rate_seconds"] == 300
        monkeypatch.setattr(settings, "detection_profile", "fast")
        assert baseline_rows(s, "c", "u")[0].summary["mean"] == 2
        assert baseline_rows(s, "c", "other") == []
        assert anomalies.profile_config()["rate_seconds"] == 60
        assert anomalies.configured_policy().required("cpuMillicores") == 2
        assert anomalies.configured_policy().required("memoryMb") == 3
    engine.dispose()


def test_fast_distinct_samples_throttle_and_volume_guard():
    policy = anomalies.Policy(metric_consecutive={"cpuMillicores": 2, "cpuThrottledRatio": 2},
                              min_requests=20, rate_seconds=60)
    base = {name: anomalies.summarize([{"value": 0}] * 5, name)
            for name in ("cpuMillicores", "cpuThrottledRatio", "errorRate")}
    points = [{"timestamp": t, "value": 200} for t in (100, 115, 115)]
    result = anomalies.detect({"cpuMillicores": points,
        "cpuThrottledRatio": [{"timestamp": t, "value": .5} for t in (100, 115)],
        "errorRate": [{"timestamp": t, "value": .5} for t in (100, 115, 130)],
        "throughputRps": [{"timestamp": 100, "value": .1}]}, base, 130, policy=policy)
    assert result["metrics"]["cpuMillicores"]["consecutive"] == 2
    assert result["metrics"]["cpuThrottledRatio"]["persistent"]
    assert result["metrics"]["errorRate"]["reason"] == "insufficient_request_volume"
    assert not result["metrics"]["errorRate"]["persistent"]
    guarded = anomalies.detect({
        "errorRate": [{"timestamp": 115, "value": .5}],
        "throughputRps": [{"timestamp": 100, "value": 10}, {"timestamp": 115, "value": None}],
    }, base, 115, policy=policy)
    assert guarded["metrics"]["errorRate"]["status"] == "missing"


def test_batch_partial_failure_and_distinct_scrapes(monkeypatch):
    queries = []
    def handler(request):
        q = request.url.params["query"]
        queries.append(q)
        if "memory_working_set" in q:
            return httpx.Response(503)
        # One evaluation per scrape, for two pods.
        rows = [{"metric": {"pod": p}, "values": [[100, "2"], [115, "2"]]}
                for p in ("p1", "p2")]
        if "timestamp(" in q and q.startswith("max by"):
            rows = [{"metric": {"pod": p}, "values": [[100, "95"], [115, "95"]]}
                    for p in ("p1", "p2")]
        return httpx.Response(200, json={"status": "success", "data": {"result": rows}})
    client = httpx.Client
    monkeypatch.setattr(prometheus_batch.httpx, "Client",
                        lambda **kw: client(transport=httpx.MockTransport(handler)))
    out = prometheus_batch.collect("http://localhost:9090", "demo", {"u": ["p1", "p2"]},
                                   900, 115, 60, True)["u"]
    assert out["cpu"]["points"] == [{"timestamp": 95, "value": 4}]
    assert out["memory"]["state"] == "error"
    assert out["cpu_throttled"]["points"][0]["value"] == 1
    assert any("[60s]" in q for q in queries)
    assert all("namespace=" in q for q in queries)


def test_batch_supports_otel_kubernetes_labels(monkeypatch):
    monkeypatch.setattr(settings, "prometheus_namespace_label", "k8s_namespace_name")
    monkeypatch.setattr(settings, "prometheus_pod_label", "k8s_pod_name")
    queries = []
    def handler(request):
        expression = request.url.params["query"]
        queries.append(expression)
        value = "95" if expression.startswith("max by") else "2"
        return httpx.Response(200, json={"status": "success", "data": {"result": [
            {"metric": {"k8s_pod_name": "p"}, "values": [[100, value]]}]}})
    client = httpx.Client
    monkeypatch.setattr(prometheus_batch.httpx, "Client",
                        lambda **kw: client(transport=httpx.MockTransport(handler)))
    result = prometheus_batch.collect("http://localhost:9090", "n", {"u": ["p"]}, 900, 100)
    assert result["u"]["cpu"]["points"] == [{"timestamp": 95, "value": 2}]
    assert any("k8s_namespace_name=" in q and "by (k8s_pod_name)" in q for q in queries)


def test_cache_incremental_outage_expiry_and_replacement(monkeypatch):
    cache = collection_cache.CollectionCache(inventory_ttl=30, trace_interval=60, window=120)
    inv = {"workloads": [{"uid": "u", "namespace": "n", "pods": [{"uid": "p"}]}],
           "warnings": []}
    calls = []
    monkeypatch.setattr(collection_cache.kube, "discover", lambda _: inv)
    def fetch(endpoint, now, window):
        calls.append(window)
        if now == 1060:
            raise ValueError("offline")
        return [{"traceID": str(now), "spans": [{"startTime": now * 1000000}]}], {
            "services_queried": 1, "services_available": 1, "failed_services": []}
    monkeypatch.setattr(collection_cache.tracing, "fetch_traces", fetch)
    monkeypatch.setattr(collection_cache.tracing, "build_graph",
                        lambda *args: {"nodes": [], "edges": []})
    assert cache.prepare("c", "j", 1000, "p")[3] == "incomplete"
    cache.prepare("c", "j", 1010, "p")
    assert calls == [120]
    assert cache.prepare("c", "j", 1060, "p")[3] == "unavailable"
    assert cache.freshness(1060)["last_trace_success_at"] == 1000
    cache.prepare("c", "j", 1120, "p")
    assert calls == [120, 75, 120]
    inv["workloads"][0]["pods"][0]["uid"] = "replacement"
    cache.prepare("c", "j", 1151, "p")
    assert cache.freshness(1151)["cached_traces"] == 1


def test_grpc_and_limits_are_supplemental(monkeypatch):
    def instant(_, expression):
        if "grpc_server_handled_total" in expression:
            return [{"value": [100, "0"]}]
        return []
    monkeypatch.setattr(extended_telemetry.prometheus, "instant", instant)
    workload = {"namespace": "n", "desired": 1, "available": 1, "restarts": 0,
                "pods": [{"name": "p", "containers": [{"name": "c",
                          "limits": {"cpu": "250m", "memory": "128Mi"}}]}]}
    result = extended_telemetry.snapshot("http://localhost:9090", workload)
    assert result["grpc_throughput"]["state"] == "available"
    assert result["grpc_throughput"]["value"] == 0
    assert result["grpc_latency"]["state"] == "unavailable"
    assert result["cpu_limit_ratio"]["value"] is None
    assert result["availability"]["value"] == 1


def test_grpc_status_breakdown_and_legacy_units(monkeypatch):
    def instant(_, expression):
        if expression.startswith("sum by (rpc_grpc_status_code)"):
            return [{"metric": {"rpc_grpc_status_code": "0"}, "value": [100, "2"]}]
        if "rpc_server_duration_milliseconds_sum" in expression:
            assert "/ 1000" in expression
            return [{"metric": {}, "value": [100, ".025"]}]
        return []
    monkeypatch.setattr(extended_telemetry.prometheus, "instant", instant)
    result = extended_telemetry.snapshot("http://localhost:9090", {
        "namespace": "n", "pods": [{"name": "p", "ready": 1, "containers": [{"name": "c"}]}]})
    assert result["grpc_latency"]["value"] == .025
    assert result["grpc_status_codes"]["value"] == [{"code": "0", "requests_per_second": 2}]
    assert result["pod_readiness"]["value"] == 1


def test_prometheus_outage_backoff_and_recovery(monkeypatch):
    from types import SimpleNamespace

    prometheus_batch._failures.clear()
    clock = [100.0]
    monkeypatch.setattr(prometheus_batch, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    requests = []
    status = [503]
    def handler(request):
        requests.append(request)
        return httpx.Response(status[0], json={"status": "success", "data": {"result": []}})
    client = httpx.Client
    monkeypatch.setattr(prometheus_batch.httpx, "Client",
                        lambda **kw: client(transport=httpx.MockTransport(handler)))
    args = ("http://localhost:9090", "n", {"u": ["p"]}, 900, 100)
    assert prometheus_batch.collect(*args)["u"]["cpu"]["state"] == "error"
    count = len(requests)
    assert prometheus_batch.collect(*args)["u"]["cpu"]["retry_after_seconds"] == 15
    assert len(requests) == count
    clock[0] += 16
    status[0] = 200
    assert prometheus_batch.collect(*args)["u"]["cpu"]["state"] == "unavailable"
    assert len(requests) > count
    assert not prometheus_batch._failures


def test_schedule_and_retention_preserve_incidents():
    from app import monitoring
    from app.db import Incident, MonitoringCycle

    assert monitoring.next_delay(15, 4, 0) == 11
    assert monitoring.next_delay(15, 20, 0) == .01
    assert [monitoring.next_delay(15, 0, n) for n in range(1, 6)] == [15, 30, 60, 120, 120]
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s, s.begin():
        for key, status, timestamp in (("old", "completed", 1), ("running", "running", 1),
                                       ("new", "completed", 200000)):
            s.add(MonitoringCycle(id=key, worker_id="w", status=status, started_at=timestamp))
        s.add(Incident(id="i", context="c", namespace="n", status="Resolved",
                       detected_at=1, last_seen=1, healthy_count=0, payload={}))
        s.flush()
        monitoring.prune_cycles(s, 200001, 1)
        assert s.get(MonitoringCycle, "old") is None
        assert s.get(MonitoringCycle, "running") is not None
        assert s.get(MonitoringCycle, "new") is not None
        assert s.get(Incident, "i") is not None
    engine.dispose()


def test_incident_history_pages(monkeypatch):
    from sqlalchemy.pool import StaticPool

    from app import monitoring_api
    from app.db import Incident, IncidentObservation

    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = __import__("sqlalchemy.orm", fromlist=["sessionmaker"]).sessionmaker(engine)
    with factory.begin() as s:
        s.add(Incident(id="i", context="c", namespace="n", status="Resolved",
                       detected_at=1, last_seen=1, healthy_count=0, payload={}))
        for n in range(3):
            s.add(IncidentObservation(incident_id="i", timestamp=n, evidence={"n": n}))
    monkeypatch.setattr(monitoring_api, "Session", factory)
    first = monitoring_api.incident_detail("i", 2, 0)
    second = monitoring_api.incident_detail("i", 2, 2)
    assert len(first["observations"]) == 2 and first["history_page"]["has_more"]
    assert len(second["observations"]) == 1 and not second["history_page"]["has_more"]
    engine.dispose()
