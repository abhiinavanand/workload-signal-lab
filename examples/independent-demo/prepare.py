"""Render the pinned upstream chart locally, retaining only namespaced resources."""
import hashlib
import subprocess
import sys
from pathlib import Path

import yaml

here = Path(__file__).resolve().parent
render = subprocess.check_output([
    "helm", "template", "independent", "opentelemetry-demo", "--repo",
    "https://open-telemetry.github.io/opentelemetry-helm-charts",
    "--version", "0.35.1", "--namespace", "independent-demo",
    "-f", str(here / "values.yaml"),
], text=True)
objects = []
for obj in yaml.safe_load_all(render):
    if not obj:
        continue
    kind, name = obj["kind"], obj["metadata"]["name"]
    if kind in ("ClusterRole", "ClusterRoleBinding") or name == "otelcol":
        continue
    if kind not in ("Deployment", "Service", "ConfigMap", "ServiceAccount"):
        raise ValueError((kind, name))
    obj["metadata"]["namespace"] = "independent-demo"
    if kind == "Deployment":
        pod = obj["spec"]["template"]["spec"]
        for container in pod["containers"]:
            env = container.get("env", [])
            # Keep the last override and place the collector name before its use.
            by_name = {e["name"]: e for e in env}
            first = ["OTEL_SERVICE_NAME", "OTEL_COLLECTOR_NAME", "POD_NAMESPACE", "POD_NAME", "POD_UID"]
            container["env"] = [by_name[k] for k in first if k in by_name] + [
                e for k, e in by_name.items() if k not in first]
        if name == "frontend":
            obj["spec"]["template"]["metadata"].setdefault("annotations", {})["tracemesh.dev/exporter-config"] = hashlib.sha256((here / "collector.yaml").read_bytes()).hexdigest()
            pod["containers"].append({
                "name": "otel-exporter",
                "image": "otel/opentelemetry-collector-contrib:0.114.0",
                "args": ["--config=/etc/otel/collector.yaml"],
                "ports": [{"name": "otlp-grpc", "containerPort": 4317},
                          {"name": "otlp-http", "containerPort": 4318},
                          {"name": "prometheus", "containerPort": 9464}],
                "resources": {"requests": {"cpu": "25m", "memory": "64Mi"},
                              "limits": {"cpu": "250m", "memory": "128Mi"}},
                "volumeMounts": [{"name": "otel-config", "mountPath": "/etc/otel", "readOnly": True}],
            })
            pod["volumes"] = pod.get("volumes") or []
            pod["volumes"].append({
                "name": "otel-config", "configMap": {"name": "independent-otel-config"}})
    objects.append(obj)
objects.extend([
    {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {
        "name": "independent-otel-config", "namespace": "independent-demo"},
     "data": {"collector.yaml": (here / "collector.yaml").read_text()}},
    {"apiVersion": "v1", "kind": "Service", "metadata": {
        "name": "independent-otel", "namespace": "independent-demo"},
     "spec": {"selector": {"app.kubernetes.io/component": "frontend"},
              "ports": [{"name": "otlp-grpc", "port": 4317}, {"name": "otlp-http", "port": 4318},
                        {"name": "prometheus", "port": 9464}]}},
])
yaml.safe_dump_all(objects, sys.stdout, sort_keys=False)
