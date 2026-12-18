from fastapi.testclient import TestClient

from app.main import app


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_unknown_context(monkeypatch):
    monkeypatch.setattr("app.kube.contexts", lambda: [])
    assert TestClient(app).put("/connection", json={"context": "unknown"}).status_code == 404


def test_invalid_namespace():
    assert TestClient(app).get("/discovery", params={"namespace": "../bad"}).status_code == 400
