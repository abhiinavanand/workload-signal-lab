from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import bootstrap, kube, permissions
from app.db import Base, Connection, PrometheusConfig, TracingConfig, settings


def test_invalid_seed_endpoint_is_rejected(monkeypatch):
    import pytest

    monkeypatch.setattr(settings, "prometheus_endpoint", "http://unapproved.example:9090")
    monkeypatch.setattr(settings, "prometheus_allowed_hosts", "localhost")
    with pytest.raises(ValueError, match="approved"):
        bootstrap.approved_endpoints()


def test_scoped_discovery_and_preflight_reject_other_namespaces(monkeypatch):
    import pytest

    monkeypatch.setattr(settings, "kube_monitor_namespace", "demo-app")
    with pytest.raises(ValueError, match="outside"):
        kube.discover("in-cluster", "other")
    with pytest.raises(ValueError, match="outside"):
        permissions.preflight("in-cluster", "other")


def test_installation_seeds_only_missing_configuration(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(engine)
    monkeypatch.setattr(bootstrap, "Session", session)
    monkeypatch.setattr(settings, "auto_connect_in_cluster", True)
    monkeypatch.setattr(settings, "kube_in_cluster_only", True)
    monkeypatch.setattr(settings, "prometheus_endpoint", "http://localhost:9090")
    monkeypatch.setattr(settings, "jaeger_endpoint", "http://localhost:16686")
    monkeypatch.setattr(settings, "prometheus_allowed_hosts", "localhost")
    monkeypatch.setattr(settings, "integration_allowed_origins", "")
    bootstrap.configure_installation()
    with session.begin() as s:
        assert s.get(Connection, "in-cluster")
        assert s.get(TracingConfig, 1).endpoint == "http://localhost:16686"
        s.get(PrometheusConfig, 1).endpoint = "http://localhost:9091"
    bootstrap.configure_installation()
    with session() as s:
        assert s.get(PrometheusConfig, 1).endpoint == "http://localhost:9091"
    engine.dispose()
