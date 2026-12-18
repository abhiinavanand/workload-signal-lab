from contextlib import nullcontext
from types import SimpleNamespace

from kubernetes.client.exceptions import ApiException

from app import permissions


def test_preflight_reports_denied_and_unknown(monkeypatch):
    class Review:
        def create_self_subject_access_review(self, review, **kwargs):
            resource = review.spec.resource_attributes.resource
            if resource == "nodes":
                raise ApiException(status=403)
            return SimpleNamespace(status=SimpleNamespace(allowed=resource != "pods"))

    monkeypatch.setattr(permissions, "api_client", lambda context: nullcontext(object()))
    monkeypatch.setattr(permissions.client, "AuthorizationV1Api", lambda api: Review())
    result = permissions.preflight("test", "ops-demo")
    assert next(r for r in result if r["resource"] == "nodes")["state"] == "unknown"
    assert all(r["state"] == "denied" for r in result if r["resource"] == "pods")
    assert next(r for r in result if r["resource"] == "services")["namespace"] == "ops-demo"
