import httpx
import pytest

from app import prometheus


def test_endpoint_validation():
    assert prometheus.validate_endpoint("http://localhost:9090/") == "http://localhost:9090"
    for value in (
        "file:///etc/passwd",
        "http://user:pass@localhost:9090",
        "http://localhost:9090/api",
        "http://example.com",
        "http://localhost/?x=1",
    ):
        with pytest.raises(ValueError):
            prometheus.validate_endpoint(value)


def test_queries_use_rates_freshness_and_workload_labels():
    expressions = prometheus.expressions("ops-demo", ["web-123"])
    assert "rate(" in expressions["cpu"][0]
    assert "timestamp(" in expressions["memory"][0]
    assert 'namespace="ops-demo"' in expressions["throughput"][0]
    assert expressions["error_rate"][1] == "ratio"
    assert prometheus.expressions("ops-demo", []) == {}


def test_history_keeps_zero_drops_nonfinite_and_reports_errors(monkeypatch):
    def request(endpoint, path, params):
        if "memory" in params["query"]:
            raise httpx.ConnectError("offline")
        return {"result": [{"values": [[100, "0"], [115, "NaN"], [130, "2"]]}]}

    monkeypatch.setattr(prometheus, "request", request)
    result = prometheus.history("http://localhost:9090", "demo", ["web"], 900, 1000)
    assert result["cpu"]["points"] == [
        {"timestamp": 100, "value": 0},
        {"timestamp": 130, "value": 2},
    ]
    assert result["memory"]["state"] == "error"


def test_no_series_is_unavailable(monkeypatch):
    monkeypatch.setattr(prometheus, "request", lambda *args: {"result": []})
    result = prometheus.history("http://localhost:9090", "demo", ["web"], 900, 1000)
    assert all(m["state"] == "unavailable" for m in result.values())
