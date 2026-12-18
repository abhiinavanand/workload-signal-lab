"""Render the pinned upstream release with supported tracing settings for dev."""
import sys

import yaml

docs = list(yaml.safe_load_all(open(sys.argv[1])))
traced = {"frontend", "checkoutservice", "currencyservice", "emailservice",
          "paymentservice", "productcatalogservice", "recommendationservice", "shippingservice"}
output = []
for doc in docs:
    if not doc or doc["metadata"]["name"] == "loadgenerator":
        continue
    doc["metadata"]["namespace"] = "boutique-dev"
    if doc["kind"] == "Service" and doc["metadata"]["name"] in ("frontend", "frontend-external"):
        doc["spec"]["type"] = "ClusterIP"
        doc["spec"].pop("loadBalancerIP", None)
    if doc["kind"] == "Deployment" and doc["metadata"]["name"] in traced:
        name = doc["metadata"]["name"]
        container = doc["spec"]["template"]["spec"]["containers"][0]
        env = container.setdefault("env", [])
        env.extend([
            {"name": "ENABLE_TRACING", "value": "1"},
            {"name": "COLLECTOR_SERVICE_ADDR", "value": "jaeger:4317"},
            {"name": "OTEL_SERVICE_NAME", "value": name},
            {"name": "POD_UID", "valueFrom": {"fieldRef": {"fieldPath": "metadata.uid"}}},
            {"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}},
            {"name": "POD_NAMESPACE", "valueFrom": {"fieldRef": {"fieldPath": "metadata.namespace"}}},
            {"name": "OTEL_RESOURCE_ATTRIBUTES",
             "value": "k8s.pod.uid=$(POD_UID),k8s.pod.name=$(POD_NAME),k8s.namespace.name=$(POD_NAMESPACE)"},
        ])
    if doc["kind"] == "Deployment":
        doc["spec"]["strategy"] = {"type": "Recreate"}
        if doc["metadata"]["name"] == "adservice":
            doc["spec"]["replicas"] = 0  # Optional ads are omitted on constrained dev hosts.
        for container in doc["spec"]["template"]["spec"]["containers"]:
            for probe in ("readinessProbe", "livenessProbe"):
                if probe in container:
                    container[probe].update(timeoutSeconds=10, initialDelaySeconds=45,
                                            failureThreshold=12, periodSeconds=15)
            limits = container.get("resources", {}).get("limits", {})
            if "cpu" in limits:
                limits["cpu"] = "1"
    output.append(doc)
yaml.safe_dump_all(output, sys.stdout, sort_keys=False)
