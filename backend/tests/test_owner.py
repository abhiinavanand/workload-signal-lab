from types import SimpleNamespace as Obj

from app.kube import workload_owner


def resource(uid, owner=None):
    refs = [Obj(uid=owner, controller=True)] if owner else []
    return Obj(metadata=Obj(uid=uid, owner_references=refs))


def test_deployment_ownership():
    pod = resource("p", "rs")
    assert workload_owner(pod, {"rs": resource("rs", "d")}, {"d": resource("d")}) == "d"


def test_cycle_and_orphan():
    assert workload_owner(resource("p", "a"), {"a": resource("a", "a")}, {}) is None
    assert workload_owner(resource("p"), {}, {}) is None
