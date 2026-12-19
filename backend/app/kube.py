"""Read-only Kubernetes discovery. Credentials remain in the server process."""

import os

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException


def contexts():
    from .db import settings
    if settings.kube_in_cluster_only:
        return in_cluster_context()
    try:
        entries, _ = config.list_kube_config_contexts()
        return [entry["name"] for entry in entries] + in_cluster_context()
    except config.ConfigException:
        return in_cluster_context()


def in_cluster_context():
    return (
        ["in-cluster"]
        if os.path.isfile("/var/run/secrets/kubernetes.io/serviceaccount/token")
        else []
    )


def api_client(context):
    from .db import settings
    if settings.kube_in_cluster_only and context != "in-cluster":
        raise ValueError("Only the in-cluster context is permitted")
    configuration = client.Configuration()
    if context == "in-cluster" and in_cluster_context():
        config.load_incluster_config(client_configuration=configuration)
        configuration.retries = 0
        return client.ApiClient(configuration)
    # Surface connection failures promptly to the dashboard. The UI offers an explicit retry.
    configuration.retries = 0
    return config.new_client_from_config(
        context=context, persist_config=False, client_configuration=configuration
    )


TIMEOUT = (3, 10)


def bounded_list(fn, **kwargs):
    items = []
    token = None
    for _ in range(10):
        options = {**kwargs, "limit": 500}
        if token:
            options["_continue"] = token
        page = fn(**options)
        items.extend(page.items)
        token = getattr(getattr(page, "metadata", None), "_continue", None)
        if not token:
            return items, False
    return items, True


def owner_map(objects):
    return {o.metadata.uid: o for o in objects if o.metadata and o.metadata.uid}


def controlling_owner(obj):
    return next((r for r in (obj.metadata.owner_references or []) if r.controller), None)


def workload_owner(pod, replicas, workloads):
    ref = controlling_owner(pod)
    seen = set()
    while ref and ref.uid not in seen:
        seen.add(ref.uid)
        if ref.uid in workloads:
            return ref.uid
        parent = replicas.get(ref.uid)
        ref = controlling_owner(parent) if parent else None
    return None


def discover(context, namespace=None):
    from .db import settings

    scope = settings.kube_monitor_namespace
    if scope and namespace and namespace != scope:
        raise ValueError("Namespace is outside the configured monitoring scope")
    namespace = scope or namespace
    with api_client(context) as api:
        core, apps, batch = client.CoreV1Api(api), client.AppsV1Api(api), client.BatchV1Api(api)
        warnings = []

        def listing(obj, method, namespaced=True):
            if not namespaced:
                name = "list_" + method
            elif namespace:
                name = "list_namespaced_" + method
            else:
                name = "list_" + method + "_for_all_namespaces"
            fn = getattr(obj, name)
            try:
                kwargs = {"_request_timeout": TIMEOUT}
                if namespace and namespaced:
                    kwargs["namespace"] = namespace
                items, truncated = bounded_list(fn, **kwargs)
                if truncated:
                    warnings.append(f"{method}: inventory limited to 5000 objects")
                return items
            except ApiException as exc:
                if exc.status == 401:
                    raise
                warnings.append(f"{method}: Kubernetes returned HTTP {exc.status}")
                return []

        namespaces = [] if scope else listing(core, "namespace", False)
        nodes = [] if scope else listing(core, "node", False)
        groups = [
            ("Deployment", listing(apps, "deployment")),
            ("StatefulSet", listing(apps, "stateful_set")),
            ("DaemonSet", listing(apps, "daemon_set")),
            ("Job", listing(batch, "job")),
            ("CronJob", listing(batch, "cron_job")),
        ]
        rs = owner_map(listing(apps, "replica_set"))
        all_workloads = owner_map([o for _, items in groups for o in items])
        pods = listing(core, "pod")
        result = []
        pod_rows = []
        for pod in pods:
            statuses = pod.status.container_statuses or []
            row = {
                "uid": pod.metadata.uid,
                "name": pod.metadata.name,
                "namespace": pod.metadata.namespace,
                "owner": workload_owner(pod, rs, all_workloads),
                "phase": pod.status.phase,
                "ready": sum(bool(s.ready) for s in statuses),
                "restarts": sum(s.restart_count or 0 for s in statuses),
                "containers": [
                    {
                        "name": c.name,
                        "requests": (c.resources.requests or {}) if c.resources else {},
                        "limits": (c.resources.limits or {}) if c.resources else {},
                        "last_termination": next(
                            (
                                {
                                    "reason": s.last_state.terminated.reason,
                                    "finished_at": s.last_state.terminated.finished_at.timestamp()
                                    if s.last_state.terminated.finished_at
                                    else None,
                                }
                                for s in statuses
                                if s.name == c.name and s.last_state and s.last_state.terminated
                            ),
                            None,
                        ),
                        "reason": next(
                            (
                                s.state.waiting.reason
                                if s.state and s.state.waiting
                                else s.state.terminated.reason
                                if s.state and s.state.terminated
                                else None
                                for s in statuses
                                if s.name == c.name
                            ),
                            None,
                        ),
                    }
                    for c in pod.spec.containers
                ],
            }
            pod_rows.append(row)
        for kind, items in groups:
            for o in items:
                status = o.status
                owned = [p for p in pod_rows if p["owner"] == o.metadata.uid]
                desired = getattr(o.spec, "replicas", None)
                if kind == "DaemonSet":
                    desired = getattr(status, "desired_number_scheduled", None)
                available = getattr(status, "available_replicas", None)
                if kind == "StatefulSet":
                    available = getattr(status, "ready_replicas", None)
                if kind == "DaemonSet":
                    available = getattr(status, "number_available", None)
                result.append(
                    {
                        "uid": o.metadata.uid,
                        "name": o.metadata.name,
                        "namespace": o.metadata.namespace,
                        "kind": kind,
                        "desired": desired,
                        "available": available,
                        "restarts": sum(p["restarts"] for p in owned),
                        "pods": owned,
                    }
                )
        metrics = {}
        try:
            path = "/apis/metrics.k8s.io/v1beta1/" + (
                f"namespaces/{namespace}/pods" if namespace else "pods"
            )
            data = api.call_api(
                path,
                "GET",
                response_type="object",
                auth_settings=["BearerToken"],
                _return_http_data_only=True,
                _request_timeout=TIMEOUT,
            )
            for item in data.get("items", []):
                meta = item["metadata"]
                metrics[(meta["namespace"], meta["name"])] = item.get("containers", [])
            metric_status = "available"
        except ApiException as exc:
            metric_status = f"unavailable (HTTP {exc.status})"
        except Exception:
            metric_status = "unavailable"
        for p in pod_rows:
            p["usage"] = metrics.get((p["namespace"], p["name"]))
        return {
            "cluster_uid": next((n.metadata.uid for n in namespaces if n.metadata.name == "kube-system"), None),
            "namespaces": [scope] if scope else [n.metadata.name for n in namespaces],
            "node_count": len(nodes),
            "workloads": result,
            "pods": pod_rows,
            "services": [
                {"name": s.metadata.name, "namespace": s.metadata.namespace}
                for s in listing(core, "service")
            ],
            "events": [
                {
                    "reason": e.reason,
                    "message": e.message,
                    "namespace": e.metadata.namespace,
                    "object_uid": e.involved_object.uid if e.involved_object else None,
                    "timestamp": (
                        e.last_timestamp or e.event_time or e.metadata.creation_timestamp
                    ).timestamp()
                    if (e.last_timestamp or e.event_time or e.metadata.creation_timestamp)
                    else None,
                }
                for e in listing(core, "event")
                if e.type == "Warning"
            ],
            "metrics_status": metric_status,
            "warnings": warnings,
        }


def topology_inventory(context):
    """Read only the inventory needed to resolve trace pod UIDs."""
    from concurrent.futures import ThreadPoolExecutor

    from urllib3.exceptions import HTTPError

    from .db import settings

    if settings.kube_monitor_namespace:
        inventory = discover(context, settings.kube_monitor_namespace)
        return {"workloads": inventory["workloads"], "warnings": inventory["warnings"]}
    warnings = []
    with api_client(context) as api:
        core, apps, batch = client.CoreV1Api(api), client.AppsV1Api(api), client.BatchV1Api(api)
        groups = [
            ("Deployment", apps.list_deployment_for_all_namespaces),
            ("StatefulSet", apps.list_stateful_set_for_all_namespaces),
            ("DaemonSet", apps.list_daemon_set_for_all_namespaces),
            ("Job", batch.list_job_for_all_namespaces),
            ("CronJob", batch.list_cron_job_for_all_namespaces),
            ("ReplicaSet", apps.list_replica_set_for_all_namespaces),
            ("Pod", core.list_pod_for_all_namespaces),
        ]

        def fetch(group):
            kind, fn = group
            try:
                items, truncated = bounded_list(fn, _request_timeout=(5, 30))
                return kind, (items, truncated)
            except (ApiException, HTTPError, OSError):
                return kind, None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = dict(pool.map(fetch, groups))
        for kind, items in results.items():
            if items is None:
                warnings.append(f"{kind} inventory unavailable")
            elif items[1]:
                warnings.append(f"{kind} inventory limited to 5000 objects")
        results = {kind: value[0] if value else None for kind, value in results.items()}
        workloads = []
        objects = {}
        for kind in ("Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob"):
            for obj in results[kind] or []:
                status = obj.status
                desired = getattr(obj.spec, "replicas", None)
                available = getattr(status, "available_replicas", None)
                if kind == "StatefulSet":
                    available = getattr(status, "ready_replicas", None)
                if kind == "DaemonSet":
                    desired = getattr(status, "desired_number_scheduled", None)
                    available = getattr(status, "number_available", None)
                row = {
                    "uid": obj.metadata.uid,
                    "name": obj.metadata.name,
                    "namespace": obj.metadata.namespace,
                    "kind": kind,
                    "desired": desired,
                    "available": available,
                    "restarts": 0,
                    "pods": [],
                }
                workloads.append(row)
                objects[obj.metadata.uid] = row
        replicas = owner_map(results["ReplicaSet"] or [])
        for pod in results["Pod"] or []:
            owner = workload_owner(pod, replicas, objects)
            if owner not in objects:
                continue
            statuses = pod.status.container_statuses or []
            restarts = sum(s.restart_count or 0 for s in statuses)
            objects[owner]["restarts"] += restarts
            objects[owner]["pods"].append(
                {
                    "uid": pod.metadata.uid,
                    "name": pod.metadata.name,
                    "ready": sum(bool(s.ready) for s in statuses),
                    "restarts": restarts,
                    "usage": None,
                }
            )
        try:
            data = api.call_api(
                "/apis/metrics.k8s.io/v1beta1/pods",
                "GET",
                response_type="object",
                auth_settings=["BearerToken"],
                _return_http_data_only=True,
                _request_timeout=(5, 15),
            )
            usage = {
                (x["metadata"]["namespace"], x["metadata"]["name"]): x.get("containers")
                for x in data.get("items", [])
            }
            for workload in workloads:
                for pod in workload["pods"]:
                    pod["usage"] = usage.get((workload["namespace"], pod["name"]))
        except (ApiException, HTTPError, OSError):
            warnings.append("Kubernetes resource metrics unavailable")
    return {"workloads": workloads, "warnings": warnings}


def error_details(exc):
    """Classify transport and API failures without exposing kubeconfig credentials."""
    import ssl

    from urllib3.exceptions import HTTPError, NewConnectionError, SSLError
    from urllib3.exceptions import TimeoutError as UrllibTimeout

    chain = []
    seen = set()
    current = exc
    while isinstance(current, BaseException) and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = getattr(current, "reason", None) or current.__cause__ or current.__context__
    for error in chain:
        if isinstance(error, ApiException):
            status = error.status
            if status == 401:
                return {
                    "code": "authentication",
                    "message": "Kubernetes rejected the credentials.",
                    "action": "Refresh the kubeconfig credentials and reconnect.",
                    "status": 401,
                }
            if status == 403:
                return {
                    "code": "permission",
                    "message": "Kubernetes denied this operation.",
                    "action": "Check the context's read-only RBAC permissions.",
                    "status": 403,
                }
            if status and status > 0:
                return {
                    "code": "api_error",
                    "message": f"Kubernetes returned HTTP {status}.",
                    "action": "Check the API server and retry.",
                    "status": 502,
                }
    if any(isinstance(e, (ssl.SSLError, SSLError)) for e in chain):
        return {
            "code": "tls",
            "message": "Kubernetes TLS verification failed.",
            "action": "Check the API server CA, certificate expiry and kubeconfig endpoint.",
            "status": 502,
        }
    if any(
        isinstance(e, (TimeoutError, UrllibTimeout)) and not isinstance(e, NewConnectionError)
        for e in chain
    ):
        return {
            "code": "timeout",
            "message": "The Kubernetes API timed out.",
            "action": "Check Docker and node resource pressure, then retry.",
            "status": 504,
        }
    if any(isinstance(e, config.ConfigException) for e in chain):
        return {
            "code": "configuration",
            "message": "The selected kubeconfig could not be loaded.",
            "action": "Check the backend KUBECONFIG and select an available context.",
            "status": 503,
        }
    if any(isinstance(e, (HTTPError, OSError)) for e in chain):
        return {
            "code": "connection",
            "message": "The Kubernetes API could not be reached.",
            "action": "Check Docker, the cluster endpoint and port connectivity.",
            "status": 503,
        }
    return {
        "code": "unavailable",
        "message": "Kubernetes discovery failed.",
        "action": "Check backend logs and the selected context, then retry.",
        "status": 502,
    }


def probe(context):
    if not context:
        return {"state": "not_configured", "message": "Select a Kubernetes context in Settings."}
    try:
        with api_client(context) as api:
            from .db import settings
            core = client.CoreV1Api(api)
            if settings.kube_monitor_namespace:
                core.list_namespaced_pod(settings.kube_monitor_namespace, limit=1, _request_timeout=(3, 6))
            else:
                core.list_namespace(limit=1, _request_timeout=(3, 6))
        return {"state": "healthy", "message": "Kubernetes API is reachable."}
    except Exception as exc:
        details = error_details(exc)
        return {"state": "limited" if details["code"] == "permission" else "unavailable", **details}
