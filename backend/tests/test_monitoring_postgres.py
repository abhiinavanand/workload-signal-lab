"""Optional integration checks against a disposable PostgreSQL database."""
import os
import time
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.db import Incident, IncidentTransition, MonitoringConfig

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Set TEST_DATABASE_URL to a disposable database")


def test_postgres_lock_and_restart_persistence():
    if not URL or "/tracemesh_m5_check_" not in URL:
        pytest.fail("Use a disposable database named tracemesh_m5_check_*")
    engine = create_engine(URL)
    with engine.connect() as first, engine.connect() as second:
        assert first.scalar(text("SELECT pg_try_advisory_lock(734916053)"))
        first.commit()
        assert not second.scalar(text("SELECT pg_try_advisory_lock(734916053)"))
        second.commit()
        assert first.scalar(text("SELECT pg_advisory_unlock(734916053)"))
        first.commit()
        assert second.scalar(text("SELECT pg_try_advisory_lock(734916053)"))
        assert second.scalar(text("SELECT pg_advisory_unlock(734916053)"))
        second.commit()
    incident_id = str(uuid4())
    with Session(engine) as s, s.begin():
        s.add(MonitoringConfig(id=1, enabled=True, interval=15, namespaces=["fixture"],
                               recovery_count=3, retention_days=30, snapshot={}, cycle_summary={}))
        s.add(Incident(id=incident_id, context="offline-fixture", namespace="fixture",
                       status="Ongoing", detected_at=1000, last_seen=1000, healthy_count=0,
                       payload={"members": ["fixture-uid"]}))
        s.flush()
        s.add(IncidentTransition(incident_id=incident_id, timestamp=1000, status="Ongoing",
                                 reason="Deterministic integration fixture"))
    engine.dispose()
    engine = create_engine(URL)
    with Session(engine) as s:
        assert s.get(MonitoringConfig, 1).enabled
        assert s.get(Incident, incident_id).payload["members"] == ["fixture-uid"]
        assert s.query(IncidentTransition).filter_by(incident_id=incident_id).count() == 1
    engine.dispose()


def test_durable_cycle_records(monkeypatch):
    if not URL or "/tracemesh_m5_check_" not in URL:
        pytest.fail("Use a disposable database named tracemesh_m5_check_*")
    from sqlalchemy.orm import sessionmaker

    from app import monitoring
    from app.db import MonitoringCycle

    engine = create_engine(URL)
    factory = sessionmaker(engine)
    monkeypatch.setattr(monitoring, "Session", factory)
    with factory.begin() as s:
        cfg = s.get(MonitoringConfig, 1)
        if cfg is None:
            s.add(MonitoringConfig(id=1, enabled=True, interval=15, namespaces=[],
                                   recovery_count=3, retention_days=30, snapshot={}, cycle_summary={}))
        else:
            cfg.enabled = True
        s.add(MonitoringCycle(id=str(uuid4()), worker_id="old-worker", started_at=time.time(),
                              status="running"))
    monkeypatch.setattr(monitoring, "cycle", lambda: True)
    monitoring.recorded_cycle("test-worker")

    def fail():
        raise RuntimeError("fixture failure")

    monkeypatch.setattr(monitoring, "cycle", fail)
    with pytest.raises(RuntimeError):
        monitoring.recorded_cycle("test-worker")
    with factory() as s:
        rows = list(s.scalars(select(MonitoringCycle)))
        assert {r.status for r in rows} == {"interrupted", "completed", "failed"}
        assert all(r.finished_at is not None and r.elapsed_seconds >= 0
                   for r in rows if r.status != "interrupted")
    engine.dispose()
