from app.tracing import build_graph


def workloads():
    return [
        {
            "uid": "wa",
            "name": "a",
            "namespace": "one",
            "kind": "Deployment",
            "available": 1,
            "desired": 1,
            "restarts": 0,
            "pods": [{"uid": "pa"}],
        },
        {
            "uid": "wb",
            "name": "b",
            "namespace": "two",
            "kind": "Deployment",
            "available": 1,
            "desired": 1,
            "restarts": 0,
            "pods": [{"uid": "pb"}],
        },
    ]


def trace(tid, source, target, start=990, missing=False):
    def process(name, uid, ns):
        return {
            "serviceName": name,
            "tags": [
                {"key": "k8s.pod.uid", "value": uid},
                {"key": "k8s.namespace.name", "value": ns},
            ],
        }

    return {
        "traceID": tid,
        "processes": {"p1": process(*source), "p2": process(*target)},
        "spans": [
            {
                "spanID": "c",
                "processID": "p1",
                "startTime": start * 1_000_000,
                "tags": [{"key": "span.kind", "value": "client"}],
            },
            {
                "spanID": "s",
                "processID": "p2",
                "startTime": start * 1_000_000,
                "duration": 2000,
                "tags": [{"key": "span.kind", "value": "server"}, {"key": "error", "value": True}],
                "references": [
                    {"refType": "CHILD_OF", "traceID": tid, "spanID": "missing" if missing else "c"}
                ],
            },
        ],
    }


A = ("a", "pa", "one")
B = ("b", "pb", "two")


def test_dedup_cross_namespace_and_cycle():
    t = trace("1", A, B)
    graph = build_graph([t, t, trace("2", B, A)], workloads(), now=1000)
    assert graph["observed_traces"] == 2
    assert {(e["caller"], e["callee"]) for e in graph["edges"]} == {("wa", "wb"), ("wb", "wa")}
    assert all(e["count"] == 1 and e["errors"] == 1 for e in graph["edges"])
    assert graph["edges"][0]["mean_latency_seconds"] == 0.002


def test_missing_stale_and_ambiguous_identity():
    graph = build_graph(
        [
            trace("1", A, B, missing=True),
            trace("2", A, B, start=10),
            trace("3", ("a", "pa", "wrong"), B),
        ],
        workloads(),
        now=1000,
    )
    assert len(graph["edges"]) == 1
    assert any(n["identity"] == "unverified" for n in graph["nodes"])
    assert not any(e["caller"] == "wa" for e in graph["edges"])


def test_fetch_unavailable_service_is_reported(monkeypatch):
    import httpx

    from app import tracing

    def get(endpoint, path, params=None):
        if path == "/api/services":
            return ["a", "b"]
        if params["service"] == "b":
            raise httpx.ConnectError("offline")
        return [trace("1", A, B)]

    monkeypatch.setattr(tracing, "jaeger_get", get)
    traces, coverage = tracing.fetch_traces("http://localhost:16686", 1000)
    assert len(traces) == 1
    assert coverage["failed_services"] == ["b"]


def test_same_name_without_pod_uid_is_not_verified():
    t = trace("1", ("a", "unknown", "one"), B)
    graph = build_graph([t], workloads(), now=1000)
    assert any(n["name"] == "a" and n["identity"] == "unverified" for n in graph["nodes"])
    assert not any(n["id"] == "wa" for n in graph["nodes"])


def test_explicit_peer_is_unresolved_evidence():
    t = trace("1", A, B, missing=True)
    t["spans"] = t["spans"][:1]
    t["spans"][0]["tags"].append({"key": "peer.service", "value": "external.example"})
    graph = build_graph([t], workloads(), now=1000)
    assert len(graph["edges"]) == 1
    assert graph["edges"][0]["source"] == "jaeger_client_peer_attribute"
    assert any(n["kind"] == "External / unresolved" for n in graph["nodes"])
