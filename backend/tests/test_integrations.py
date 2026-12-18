import ssl

from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import NewConnectionError, ReadTimeoutError

from app import integrations, kube, tracing


def test_kubernetes_error_classification():
    assert kube.error_details(ApiException(status=401))["code"] == "authentication"
    assert kube.error_details(ApiException(status=403))["code"] == "permission"
    assert kube.error_details(ssl.SSLCertVerificationError())["code"] == "tls"
    assert kube.error_details(ReadTimeoutError(None, "/", "timeout"))["code"] == "timeout"
    assert kube.error_details(NewConnectionError(None, "refused"))["code"] == "connection"
    assert kube.error_details(kube.config.ConfigException("missing"))["code"] == "configuration"


def test_independent_health_and_last_success(monkeypatch):
    monkeypatch.setattr(
        kube,
        "probe",
        lambda context: {
            "state": "unavailable",
            "message": "Kubernetes timed out",
            "action": "Retry",
        },
    )
    result = integrations.health("dev", None, None)
    assert result["kubernetes"]["state"] == "unavailable"
    assert result["prometheus"]["state"] == "not_configured"
    assert result["jaeger"]["state"] == "not_configured"
    assert result["kubernetes"]["last_success"] is None
    monkeypatch.setattr(kube, "probe", lambda context: {"state": "healthy", "message": "Ready"})
    assert integrations.health("test-dev", None, None)["kubernetes"]["last_success"]


def test_topology_skips_infrastructure_queries(monkeypatch):
    queried = []

    def fetch(endpoint, path, params=None):
        if path == "/api/services":
            return ["gateway", "jaeger-all-in-one"]
        queried.append(params["service"])
        return []

    monkeypatch.setattr(tracing, "jaeger_get", fetch)
    _, coverage = tracing.fetch_traces("http://localhost:16686", 1000, exclude_infrastructure=True)
    assert queried == ["gateway"]
    assert coverage["infrastructure_services_excluded"] == 1
