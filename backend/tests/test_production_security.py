import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import http_security, main, monitoring_api, notifications, security
from app.db import Base, Incident, IncidentObservation, IncidentRanking, settings
from app.security_models import (
    AuditLog,
    AuthState,
    Delivery,
    NotificationCursor,
    NotificationRule,
    RetentionConfig,
    UserSession,
)


@pytest.fixture
def auth_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory.begin() as s:
        s.add(AuthState(id=1))
    for module in (security, http_security, notifications, main, monitoring_api):
        monkeypatch.setattr(module, "Session", factory)
    monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 48))
    monkeypatch.setattr(settings, "bootstrap_token", SecretStr("b" * 48))
    monkeypatch.setattr(settings, "cookie_secure", False)
    yield factory
    engine.dispose()


def setup(client):
    return client.post("/auth/setup", json={"username": "admin", "password": "a long test password",
                                            "token": "b" * 48})


def csrf(client):
    return {"X-CSRF-Token": client.cookies.get(security.CSRF)}


@pytest.mark.security_boundary
def test_setup_auth_roles_csrf_expiration_and_revocation(auth_db):
    client = TestClient(main.app)
    assert client.get("/health").status_code == 200
    assert client.get("/connection").status_code == 401
    assert client.get("/events").status_code == 401
    assert client.post("/auth/setup", json={"username": "admin", "password": "short",
                                            "token": "secret"}).json() == {"detail": "Invalid request fields"}
    response = setup(client)
    assert response.status_code == 200
    assert "HttpOnly" in response.headers.get_list("set-cookie")[0]
    assert setup(client).status_code == 403
    assert client.get("/auth/me").json()["role"] == "administrator"
    assert client.post("/auth/users", json={"username": "reader", "password": "another long password",
                                             "role": "viewer"}).status_code == 403
    created = client.post("/auth/users", headers=csrf(client),
                           json={"username": "reader", "password": "another long password", "role": "viewer"})
    assert created.status_code == 201
    assert client.post("/auth/logout", headers=csrf(client)).status_code == 200
    assert client.get("/connection").status_code == 401
    assert client.post("/auth/login", json={"username": "reader", "password": "another long password"}).status_code == 200
    assert client.get("/connection").status_code == 200
    assert client.get("/auth/users").status_code == 403
    assert client.put("/monitoring", headers=csrf(client), json={}).status_code == 403
    assert client.get("/notifications").status_code == 403
    with auth_db.begin() as s:
        for row in s.scalars(select(UserSession)):
            row.expires_at = time.time() - 1
    assert client.get("/auth/me").status_code == 401
    with auth_db() as s:
        assert {"administrator_setup", "login", "user_created", "logout"} <= {
            a.action for a in s.scalars(select(AuditLog))}


@pytest.mark.security_boundary
def test_rate_limit_origin_and_role_revocation(auth_db, monkeypatch):
    monkeypatch.setattr(settings, "login_attempts", 2)
    client = TestClient(main.app)
    assert setup(client).status_code == 200
    assert client.post("/auth/login", headers={"Origin": "https://evil.example"},
                       json={"username": "admin", "password": "a long test password"}).status_code == 403
    user = client.post("/auth/users", headers=csrf(client), json={
        "username": "second", "password": "second long password", "role": "administrator"}).json()
    other = TestClient(main.app)
    assert other.post("/auth/login", json={"username": "second", "password": "second long password"}).status_code == 200
    assert client.put("/auth/users/" + user["id"], headers=csrf(client), json={"role": "viewer"}).status_code == 200
    assert other.get("/auth/me").status_code == 401
    for _ in range(2):
        assert other.post("/auth/login", json={"username": "admin", "password": "incorrect password"}).status_code == 401
    assert other.post("/auth/login", json={"username": "admin", "password": "a long test password"}).status_code == 429


def test_password_hash_and_credential_boundaries(monkeypatch):
    from app.credentials import integration_headers, validate_origin
    encoded = security.password_hash("long password example")
    assert "long password" not in encoded
    assert security.verify_password("long password example", encoded)
    assert not security.verify_password("incorrect", encoded)
    for bad in ("http://127.0.0.1@evil.example", "http://169.254.169.254", "http://localhost/a",
                "http://localhost?token=x", "file:///etc/passwd"):
        with pytest.raises(ValueError):
            validate_origin(bad, "localhost,169.254.169.254")
    monkeypatch.setattr(settings, "prometheus_bearer_token", SecretStr("sensitive"))
    monkeypatch.setattr(settings, "prometheus_credential_origin", "https://metrics.internal")
    with pytest.raises(ValueError):
        integration_headers("https://other.internal", "prometheus")
    assert integration_headers("https://metrics.internal", "prometheus")["Authorization"] == "Bearer sensitive"
    monkeypatch.setattr(settings, "prometheus_credential_origin", "http://localhost")
    with pytest.raises(ValueError):
        integration_headers("http://localhost", "prometheus")


def test_notification_dedup_retry_and_retention(auth_db, monkeypatch):
    monkeypatch.setattr(settings, "notification_destinations", {"hook": "https://hooks.example/secret"})
    monkeypatch.setattr(settings, "notification_allowed_hosts", "hooks.example")
    with auth_db.begin() as s:
        s.add(NotificationRule(id="rule", channel="slack", destination="hook", enabled=True, cooldown=30))
        s.add(Incident(id="incident", context="c", namespace="n", status="Ongoing", detected_at=100,
                       last_seen=100, healthy_count=0, payload={"root": "u", "severity": .5,
                       "members": ["u"], "workloads": {"u": "web"}, "types": ["cpu"]}))
        s.flush()
        notifications.enqueue(s, "c", 100)
        s.flush()
        notifications.enqueue(s, "c", 101)
    with auth_db() as s:
        assert len(list(s.scalars(select(Delivery)))) == 1
    calls = []
    def fail(rule, payload):
        calls.append(payload["event"])
        raise RuntimeError("secret should never be persisted")
    monkeypatch.setattr(notifications, "deliver", fail)
    assert notifications.deliver_one(100)
    assert not notifications.deliver_one(120)
    assert notifications.deliver_one(130)
    assert notifications.deliver_one(190)
    with auth_db() as s:
        row = s.scalar(select(Delivery))
        assert row.status == "failed" and row.attempts == 3 and "secret" not in row.error
    with auth_db.begin() as s:
        incident = s.get(Incident, "incident")
        incident.payload = {**incident.payload, "root": "v", "severity": .8}
        notifications.enqueue(s, "c", 200)
        s.flush()
        incident.status, incident.resolved_at = "Resolved", 300
        notifications.enqueue(s, "c", 300)
        s.add(Incident(id="active", context="c", namespace="n", status="Ongoing",
                       detected_at=1, last_seen=1, healthy_count=0, payload={}))
        s.add(IncidentObservation(incident_id="active", timestamp=1, evidence={}))
        s.add(IncidentRanking(incident_id="active", timestamp=1, ranking={}))
        s.add(IncidentObservation(incident_id="incident", timestamp=1, evidence={}))
        s.flush()
        notifications.prune(s, 200000, RetentionConfig(id=1, observation_days=1, ranking_days=1,
                                                      delivery_days=7, audit_days=7))
    with auth_db() as s:
        assert len(list(s.scalars(select(IncidentObservation)))) == 1
        assert s.get(NotificationCursor, "incident").status == "Resolved"
        assert len(list(s.scalars(select(Delivery)))) == 4


def test_sse_revocation():
    async def run():
        class Request:
            async def is_disconnected(self):
                return False
        stream = monitoring_api.stream_events(Request(), authorized=lambda: False)
        assert "session_expired" in await anext(stream)
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
    asyncio.run(run())


@pytest.mark.security_boundary
def test_password_reset_audit_and_request_bounds(auth_db):
    client = TestClient(main.app)
    assert setup(client).status_code == 200
    reader = client.post("/auth/users", headers=csrf(client), json={
        "username": "reader", "password": "another long password", "role": "viewer"}).json()
    other = TestClient(main.app)
    assert other.post("/auth/login", json={
        "username": "reader", "password": "another long password"}).status_code == 200
    assert client.post("/auth/users/" + reader["id"] + "/password", headers=csrf(client),
                       json={"password": "replacement long password"}).status_code == 200
    assert other.get("/auth/me").status_code == 401
    assert client.put("/retention", headers=csrf(client), json={"audit_days": 60}).status_code == 200
    entries = client.get("/security/audit").json()["entries"]
    assert {"user_password_reset", "retention_configuration"} <= {e["action"] for e in entries}
    assert "replacement long password" not in json.dumps(entries)
    assert client.post("/auth/login", content=b"x" * 65537).status_code == 413
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/ready").status_code == 200


@pytest.mark.parametrize("channel", ["webhook", "slack"])
def test_webhook_delivery_uses_approved_destination(monkeypatch, channel):
    monkeypatch.setattr(settings, "notification_destinations", {"hook": "https://hooks.example/secret"})
    monkeypatch.setattr(settings, "notification_allowed_hosts", "hooks.example")
    received = []
    def handler(request):
        received.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200)
    original = httpx.Client
    monkeypatch.setattr(notifications.httpx, "Client", lambda **kwargs: original(
        transport=httpx.MockTransport(handler), **kwargs))
    notifications.deliver(SimpleNamespace(channel=channel, destination="hook"), {"event": "detected"})
    assert received[0][0] == "https://hooks.example/secret"
    assert ("text" if channel == "slack" else "event") in received[0][1]


def test_email_delivery_requires_verified_tls(monkeypatch):
    monkeypatch.setattr(settings, "notification_destinations", {"mail": "ops@example.com"})
    monkeypatch.setattr(settings, "smtp_host", "smtp.example")
    monkeypatch.setattr(settings, "smtp_from", "monitor@example.com")
    monkeypatch.setattr(settings, "smtp_username", "")
    calls = []
    class SMTP:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def starttls(self, context):
            assert context.check_hostname
            calls.append("tls")
        def send_message(self, message):
            assert message["To"] == "ops@example.com"
            calls.append("send")
    monkeypatch.setattr(notifications.smtplib, "SMTP", SMTP)
    notifications.deliver(SimpleNamespace(channel="email", destination="mail"), {"event": "resolved"})
    assert calls == ["tls", "send"]


def test_readonly_rbac_manifest():
    path = Path(__file__).resolve().parents[2] / "deploy/kubernetes-readonly-rbac.yaml"
    docs = list(yaml.safe_load_all(path.read_text()))
    role = next(d for d in docs if d["kind"] == "ClusterRole")
    for rule in role["rules"]:
        assert not set(rule["resources"]) & {"*", "secrets", "pods/exec", "pods/attach"}
        if rule["verbs"] != ["list"]:
            assert rule["apiGroups"] == ["authorization.k8s.io"]
            assert rule["resources"] == ["selfsubjectaccessreviews"]
            assert rule["verbs"] == ["create"]


def test_batch_bad_credentials_degrade(monkeypatch):
    from app import prometheus_batch
    monkeypatch.setattr(settings, "prometheus_bearer_token", SecretStr("secret"))
    monkeypatch.setattr(settings, "prometheus_credential_origin", "https://other.example")
    result = prometheus_batch.collect("http://localhost", "ns", {"uid": ["pod"]}, 60, 100)
    assert all(v["state"] == "error" for v in result["uid"].values())


def test_production_configuration_rejects_unsafe_defaults():
    from app.db import Settings
    with pytest.raises(ValueError):
        Settings(_env_file=None, environment="production")
    options = dict(_env_file=None, environment="production", session_secret=SecretStr("s" * 48),
                   trusted_hosts="monitor.example.com", kube_in_cluster_only=True,
                   integration_allowed_origins="https://metrics.example.com",
                   database_url="postgresql+psycopg://user@db/tracemesh?sslmode=verify-full")
    assert Settings(**options).cookie_secure
    for change in ({"cookie_secure": False}, {"chaos_lab_preview_enabled": True},
                   {"trusted_hosts": "*.example.com"}, {"allow_insecure_integration_auth": True}):
        with pytest.raises(ValueError):
            Settings(**(options | change))


def test_legacy_integration_credentials_are_not_returned(auth_db):
    from app.db import PrometheusConfig, TracingConfig
    with auth_db.begin() as s:
        s.add(PrometheusConfig(id=1, endpoint="http://user:password@localhost:9090"))
        s.add(TracingConfig(id=1, endpoint="http://localhost:16686?token=secret"))
    assert main.configured_prometheus() is None
    assert main.tracing_endpoint() is None


def test_integration_origins_restrict_ports(monkeypatch):
    from app.prometheus import validate_endpoint
    monkeypatch.setattr(settings, "prometheus_allowed_hosts", "localhost")
    monkeypatch.setattr(settings, "integration_allowed_origins", "http://localhost:9090")
    assert validate_endpoint("http://localhost:9090/") == "http://localhost:9090"
    with pytest.raises(ValueError):
        validate_endpoint("http://localhost:5432")


def test_retention_failure_does_not_block_delivery(monkeypatch):
    async def run():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        calls = []
        def fail():
            raise RuntimeError("fixture")
        def deliver():
            calls.append(True)
            loop.call_soon_threadsafe(stop.set)
        monkeypatch.setattr(notifications, "maintain", fail)
        monkeypatch.setattr(notifications, "deliver_one", deliver)
        await notifications.worker(stop)
        assert calls == [True]
    asyncio.run(run())


@pytest.mark.security_boundary
def test_startup_diagnostics_are_sanitized(auth_db, monkeypatch):
    from sqlalchemy.exc import OperationalError
    client = TestClient(main.app)
    monkeypatch.setattr(settings, "session_secret", SecretStr(""))
    response = client.get("/auth/setup-status")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "invalid_configuration"
    monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 48))
    def unavailable():
        raise OperationalError("secret database URL", {}, Exception("private detail"))
    monkeypatch.setattr(security, "Session", unavailable)
    response = client.get("/auth/setup-status")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "database_unavailable"
    assert "private" not in response.text and "secret database" not in response.text
