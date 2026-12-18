from types import SimpleNamespace

from app import kube


def test_cluster_wide_discovery_uses_all_namespace_methods(monkeypatch):
    class FakeApi:
        def __getattr__(self, name):
            if name in ("list_namespace", "list_node") or (
                name.startswith("list_") and name.endswith("_for_all_namespaces")
            ):
                return lambda **kwargs: SimpleNamespace(items=[])
            if name == "call_api":
                return lambda *args, **kwargs: {"items": []}
            raise AttributeError(name)

    class Client:
        def __enter__(self):
            return FakeApi()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(kube, "api_client", lambda context: Client())
    for name in ("CoreV1Api", "AppsV1Api", "BatchV1Api"):
        monkeypatch.setattr(kube.client, name, lambda api: api)
    result = kube.discover("dev")
    assert result["workloads"] == []
    assert result["metrics_status"] == "available"
