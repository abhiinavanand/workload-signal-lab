
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import onboarding
from app.onboarding import PreviewRequest

WORKLOAD = {"uid": "workload-uid", "name": "example", "namespace": "demo-app",
            "pods": [{"uid": "pod-uid", "name": "example-pod",
                      "containers": [{"name": "app"}]}]}


def preview(**overrides):
    data = {"workload_uid": "workload-uid", "pod_uid": "pod-uid", "container": "app",
            "fault": "cpu", "duration": 30, "intensity": 25}
    return PreviewRequest(**(data | overrides))


def test_preview_is_scoped_and_bounded(monkeypatch):
    monkeypatch.setattr(onboarding.settings, "chaos_lab_context", "kind-tracemesh-test")
    monkeypatch.setattr(onboarding.settings, "chaos_lab_namespace", "demo-app")
    manifest = onboarding.preview_manifest(preview(), "kind-tracemesh-test", WORKLOAD)
    assert manifest["spec"]["selector"]["pods"] == {"demo-app": ["example-pod"]}
    assert manifest["spec"]["stressors"] == {"cpu": {"workers": 1, "load": 25}}
    assert onboarding.preview_manifest(preview(fault="memory"), "kind-tracemesh-test",
                                        WORKLOAD)["spec"]["stressors"]["memory"]["size"] == "25MB"
    for context, workload, request in [
        ("kind-other", WORKLOAD, preview()),
        ("kind-tracemesh-test", WORKLOAD | {"namespace": "other"}, preview()),
        ("kind-tracemesh-test", WORKLOAD, preview(pod_uid="other")),
        ("kind-tracemesh-test", WORKLOAD, preview(container="other")),
        ("kind-tracemesh-test", WORKLOAD, preview(fault="pod-failure")),
    ]:
        with pytest.raises(ValueError):
            onboarding.preview_manifest(request, context, workload)
    for args in ({"duration": 121}, {"intensity": 51}, {"duration": 0}):
        with pytest.raises(ValueError):
            preview(**args)


def test_lab_disabled_by_default_and_has_no_execution_route(monkeypatch):
    monkeypatch.setattr(onboarding.settings, "chaos_lab_preview_enabled", False)
    app = FastAPI()
    app.include_router(onboarding.router)
    client = TestClient(app)
    assert client.get("/lab").json()["mode"] == "preview_only"
    assert client.post("/lab/preview", json=preview().model_dump()).status_code == 403
    assert client.post("/lab/inject", json={}).status_code == 404


def test_metric_readiness_distinguishes_zero_stale_missing(monkeypatch):
    def instant(endpoint, expression):
        if expression.startswith("max(timestamp("):
            return [{"value": [1000, "800" if "working_set" in expression else "990"]}]
        if "duration" in expression:
            return [{"value": [1000, "NaN"]}]
        return [{"value": [1000, "0"]}]
    monkeypatch.setattr(onboarding.prometheus, "instant", instant)
    metrics = onboarding.metric_readiness("http://localhost:9090", WORKLOAD, 1000)
    assert metrics["cpu"]["state"] == "healthy" and metrics["cpu"]["value"] == 0
    assert metrics["memory"]["state"] == "stale"
    assert metrics["latency"]["state"] == "unavailable"
    assert onboarding.metric_readiness(None, WORKLOAD, 1000)["cpu"]["state"] == "not_configured"


def test_readiness_without_context_does_not_discover(monkeypatch):
    monkeypatch.setattr(onboarding, "configuration", lambda: (None, None, None))
    monkeypatch.setattr(onboarding.integrations, "health", lambda *args: {
        "kubernetes": {"state": "not_configured"}})
    monkeypatch.setattr(onboarding.kube, "discover", lambda *args: pytest.fail("Unexpected discovery"))
    result = onboarding.readiness()
    assert result["workloads"] == []
    assert result["capabilities"]["detector_ready_workloads"] == 0


def test_lab_context_guard_precedes_discovery(monkeypatch):
    monkeypatch.setattr(onboarding.settings, "chaos_lab_preview_enabled", True)
    monkeypatch.setattr(onboarding, "configuration", lambda: ("kind-other", None, None))
    monkeypatch.setattr(onboarding.kube, "discover", lambda *args: pytest.fail("Unexpected discovery"))
    with pytest.raises(onboarding.HTTPException) as exc:
        onboarding.lab_preview(preview())
    assert exc.value.status_code == 403


def test_lab_scope_can_use_an_independent_namespace(monkeypatch):
    monkeypatch.setattr(onboarding.settings, "chaos_lab_context", "kind-sandbox")
    monkeypatch.setattr(onboarding.settings, "chaos_lab_namespace", "isolated-app")
    workload = WORKLOAD | {"namespace": "isolated-app"}
    manifest = onboarding.preview_manifest(preview(), "kind-sandbox", workload)
    assert manifest["metadata"]["namespace"] == "isolated-app"
    assert manifest["spec"]["selector"]["pods"] == {"isolated-app": ["example-pod"]}
    with pytest.raises(ValueError):
        onboarding.preview_manifest(preview(), "kind-sandbox", WORKLOAD)
    monkeypatch.setattr(onboarding.settings, "chaos_lab_namespace", "")
    assert onboarding.lab_scope() is None
