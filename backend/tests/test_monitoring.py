import asyncio
from types import SimpleNamespace

import networkx as nx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import anomalies, monitoring, rca
from app.db import Base, Incident, IncidentObservation, IncidentRanking, IncidentTransition
from app.monitoring_api import MonitoringSettings, stream_events


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


CFG = SimpleNamespace(recovery_count=3)
BASE = {"cpuMillicores": {"mean": 50, "std": 15, "count": 10, "sufficient": True}}


def result(now, values, edges=(), signals=None):
    observations = {}
    for uid, value in values.items():
        points = [] if value is None else [
            {"timestamp": now - 30 + i * 15, "value": value} for i in range(3)]
        observations[uid] = anomalies.detect(
            {"cpuMillicores": points}, BASE, now, (signals or {}).get(uid, []))
    graph = nx.DiGraph()
    graph.add_nodes_from(values)
    graph.add_edges_from(edges)
    ranked = rca.rank({u: rca.observation(e) for u, e in observations.items()},
                      graph, topology_available=bool(edges))
    for c in ranked["candidates"]:
        c.update(name=c["uid"], namespace="app")
    return {"observations": observations,
            "nodes": [{"uid": u, "name": u, "namespace": "app"} for u in values],
            "verified_edges": list(edges), "candidates": ranked["candidates"],
            "coverage": {}, "limitations": [], "suspected_roots": ranked["suspected_roots"]}


def apply(s, now, values, edges=(), signals=None):
    monitoring.apply_observation(s, "cluster", result(now, values, edges, signals), CFG, now)
    s.commit()
    return list(s.scalars(select(Incident).order_by(Incident.detected_at, Incident.id)))


def test_healthy_dedup_and_independent_incidents(session):
    assert apply(session, 1000, {"a": 50, "b": 50}) == []
    incidents = apply(session, 1030, {"a": 200, "b": 200})
    assert len(incidents) == 2
    apply(session, 1030, {"a": 200, "b": 200})
    assert len(list(session.scalars(select(IncidentObservation)))) == 2
    assert len(list(session.scalars(select(IncidentRanking)))) == 2


def test_verified_edge_correlates_and_preserves_ranking_changes(session):
    incidents = apply(session, 1000, {"a": 200, "b": 200, "c": 200}, [("a", "b")])
    assert len(incidents) == 2
    linked = next(i for i in incidents if "a" in i.payload["members"])
    assert linked.payload["members"] == ["a", "b"]
    apply(session, 1030, {"a": 300, "b": 200, "c": 200}, [("a", "b")])
    assert len(list(session.scalars(select(IncidentRanking).where(
        IncidentRanking.incident_id == linked.id)))) >= 1
    assert len(list(session.scalars(select(Incident)))) == 2


def test_recovery_requires_distinct_fresh_healthy_samples(session):
    incident = apply(session, 1000, {"a": 200})[0]
    apply(session, 1030, {"a": 50})
    assert incident.status == "Recovering" and incident.healthy_count == 1
    apply(session, 1030, {"a": 50})
    assert incident.healthy_count == 1
    apply(session, 1060, {"a": None})
    assert incident.status == "Ongoing" and incident.healthy_count == 0
    apply(session, 1090, {"a": 50})
    apply(session, 1120, {"a": 50})
    apply(session, 1150, {"a": 50})
    assert incident.status == "Resolved" and incident.resolved_at == 1150
    states = [t.status for t in session.scalars(select(IncidentTransition).order_by(IncidentTransition.id))]
    assert states[:3] == ["Detected", "Investigating", "Ongoing"]
    assert states[-1] == "Resolved"
    assert len(apply(session, 1180, {"a": 200})) == 2


def test_missing_stale_and_deleted_workloads_never_resolve(session):
    incident = apply(session, 1000, {"a": 200})[0]
    r = result(1000, {"a": 50})
    r["observations"]["a"]["metrics"]["cpuMillicores"]["status"] = "stale"
    monitoring.apply_observation(session, "cluster", r, CFG, 1500)
    assert incident.healthy_count == 0
    monitoring.apply_observation(session, "cluster", result(1500, {}), CFG, 1500)
    assert incident.status != "Resolved"


def test_lifecycle_failure_and_recovery_require_fresh_metrics(session):
    incident = apply(session, 1000, {"a": None}, signals={"a": ["OOMKilled"]})[0]
    assert incident.payload["types"] == ["OOMKilled"]
    apply(session, 1030, {"a": None})
    assert incident.healthy_count == 0
    apply(session, 1060, {"a": 50})
    assert incident.healthy_count == 1


def test_incidents_survive_session_restart_and_do_not_modify_baselines(session):
    incident = apply(session, 1000, {"a": 200})[0]
    incident_id = incident.id
    session.expunge_all()
    reloaded = session.get(Incident, incident_id)
    assert reloaded.status == "Ongoing"
    assert len(list(session.scalars(select(IncidentObservation)))) == 1
    assert BASE["cpuMillicores"]["mean"] == 50


def test_settings_validation():
    assert MonitoringSettings(namespaces=["demo", "demo"]).namespaces == ["demo"]
    for args in ({"interval": 1}, {"recovery_count": 0}, {"namespaces": ["bad/name"]}):
        with pytest.raises(ValueError):
            MonitoringSettings(**args)


def test_event_stream_reconnect_and_cleanup():
    async def run():
        class Request:
            disconnected = False

            async def is_disconnected(self):
                return self.disconnected

        request = Request()
        data = {"monitoring": {"enabled": True, "snapshot": {}}, "incidents": []}
        stream = stream_events(request, read=lambda: data, delay=0)
        assert "event: monitoring" in await anext(stream)
        await stream.aclose()
        stream = stream_events(request, read=lambda: data, delay=0)
        assert "event: monitoring" in await anext(stream)
        request.disconnected = True
        await stream.aclose()
    asyncio.run(run())


def test_controls_persist_and_validate(session, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app import monitoring_api
    from app.db import MonitoringConfig

    factory = sessionmaker(session.get_bind())
    with factory.begin() as s:
        s.add(MonitoringConfig(id=1, enabled=False, interval=15, namespaces=[],
                               recovery_count=3, retention_days=30, snapshot={}, cycle_summary={}))
    monkeypatch.setattr(monitoring_api, "Session", factory)
    app = FastAPI()
    app.include_router(monitoring_api.router)
    client = TestClient(app)
    for action, enabled in [("start", True), ("pause", False), ("resume", True)]:
        assert client.post("/monitoring/" + action).json()["enabled"] is enabled
    assert client.put("/monitoring", json={"interval": 1}).status_code == 422
    assert client.put("/monitoring", json={"namespaces": ["app"], "recovery_count": 4}).status_code == 200
    assert client.get("/monitoring").json()["monitoring"]["recovery_count"] == 4
    assert client.post("/monitoring/invalid").status_code == 404


def test_overlapping_cycle_does_not_collect(monkeypatch):
    from contextlib import contextmanager

    class LockedSession:
        def scalar(self, *args):
            return False

    @contextmanager
    def begin():
        yield LockedSession()

    monkeypatch.setattr(monitoring, "Session", SimpleNamespace(begin=begin))
    monkeypatch.setattr(monitoring.investigation, "prepare",
                        lambda *args: pytest.fail("Overlapping cycle collected telemetry"))
    monitoring.cycle()


def test_context_replacement_does_not_recover_old_cluster(session):
    r = result(1000, {"a": 200})
    r["cluster_uid"] = "old"
    monitoring.apply_observation(session, "cluster", r, CFG, 1000)
    session.commit()
    incident = session.scalar(select(Incident))
    replacement = result(1030, {"a": 50})
    replacement["cluster_uid"] = "new"
    monitoring.apply_observation(session, "cluster", replacement, CFG, 1030)
    assert incident.healthy_count == 0


def test_trace_loss_does_not_duplicate_existing_incident(session):
    apply(session, 1000, {"a": 200, "b": 200}, [("a", "b")])
    incidents = apply(session, 1030, {"a": 200, "b": 200})
    assert len(incidents) == 1
    assert incidents[0].payload["members"] == ["a", "b"]


def test_cycle_runs_detector_results_and_persists_summary(session, monkeypatch):
    from contextlib import contextmanager

    from sqlalchemy.orm import sessionmaker

    from app.db import BaselineSummary, Connection, MonitoringConfig

    factory = sessionmaker(session.get_bind())
    with factory.begin() as s:
        s.add(Connection(context="cluster"))
        s.add(MonitoringConfig(id=1, enabled=True, interval=15, namespaces=["app"],
                               recovery_count=3, retention_days=30, snapshot={}, cycle_summary={}))
        s.add(BaselineSummary(context="cluster", workload_uid="a", metric="cpuMillicores",
                              summary=BASE["cpuMillicores"], captured_at=900))

    class Wrapped:
        def __init__(self, s):
            self.s = s

        def scalar(self, statement, *args):
            if "pg_try_advisory_xact_lock" in str(statement):
                return True
            return self.s.scalar(statement, *args)

        def __getattr__(self, key):
            return getattr(self.s, key)

    @contextmanager
    def begin():
        with factory.begin() as s:
            yield Wrapped(s)

    def run(*args, **kwargs):
        r = result(1000, {"a": 200})
        return {**r, "telemetry_states": {"a": "available"}, "status": "localized"}

    monkeypatch.setattr(monitoring, "Session", SimpleNamespace(begin=begin))
    monkeypatch.setattr(monitoring.investigation, "prepare",
                        lambda *args: ({"cluster_uid": "cluster-uid"}, None, [], "available"))
    monkeypatch.setattr(monitoring.investigation, "run", run)
    monkeypatch.setattr(monitoring, "time", SimpleNamespace(time=lambda: 1000, monotonic=lambda: 1000))
    monitoring.cycle()
    with factory() as s:
        cfg = s.get(MonitoringConfig, 1)
        assert cfg.cycle_summary["analysis_status"] == "localized"
        assert cfg.snapshot["a"]["state"] == "Anomalous"
        assert s.scalar(select(Incident)).payload["cluster_uid"] == "cluster-uid"
        assert s.scalar(select(BaselineSummary)).summary == BASE["cpuMillicores"]
