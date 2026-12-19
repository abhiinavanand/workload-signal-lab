"""Check the exact read operations used by discovery."""

from concurrent.futures import ThreadPoolExecutor

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from .kube import TIMEOUT, api_client

RESOURCES = (
    ("", "namespaces", False),
    ("", "nodes", False),
    ("", "pods", True),
    ("", "services", True),
    ("", "events", True),
    ("apps", "deployments", True),
    ("apps", "statefulsets", True),
    ("apps", "daemonsets", True),
    ("apps", "replicasets", True),
    ("batch", "jobs", True),
    ("batch", "cronjobs", True),
    ("metrics.k8s.io", "pods", True),
)


def preflight(context: str, namespace: str | None = None):
    from .db import settings

    scope = settings.kube_monitor_namespace
    if scope and namespace and namespace != scope:
        raise ValueError("Namespace is outside the configured monitoring scope")
    namespace = scope or namespace
    resources = [r for r in RESOURCES if not scope or r[2]]
    with api_client(context) as api:
        auth = client.AuthorizationV1Api(api)

        def check(entry):
            group, resource, namespaced = entry
            scope = namespace if namespaced else None
            attributes = client.V1ResourceAttributes(
                group=group, resource=resource, verb="list", namespace=scope
            )
            review = client.V1SelfSubjectAccessReview(
                spec=client.V1SelfSubjectAccessReviewSpec(resource_attributes=attributes)
            )
            try:
                response = auth.create_self_subject_access_review(review, _request_timeout=TIMEOUT)
                allowed = bool(response.status and response.status.allowed)
                state = "allowed" if allowed else "denied"
            except (ApiException, HTTPError, OSError):
                state = "unknown"
            return {
                "group": group or "core",
                "resource": resource,
                "verb": "list",
                "namespace": scope,
                "state": state,
            }

        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(check, resources))
