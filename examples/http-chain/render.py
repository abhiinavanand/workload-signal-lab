"""Render the three independent test workloads as Kubernetes YAML."""
import sys
import yaml

docs = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "trace-demo"}}]
for name in ("gateway", "orders", "payments"):
    labels = {"app": name}
    docs.extend([
        {"apiVersion": "apps/v1", "kind": "Deployment",
         "metadata": {"name": name, "namespace": "trace-demo"},
         "spec": {"replicas": 1, "selector": {"matchLabels": labels},
                  "template": {"metadata": {"labels": labels}, "spec": {
                      "volumes": [{"name": "source", "configMap": {"name": "http-chain"}}],
                      "containers": [{
                      "name": "app", "image": "python:3.12-slim", "imagePullPolicy": "IfNotPresent",
                      "command": ["/bin/sh", "-c"],
                      "args": ["pip install --no-cache-dir --target /tmp/deps -r /config/requirements.txt && PYTHONPATH=/tmp/deps python /config/app.py"],
                      "volumeMounts": [{"name": "source", "mountPath": "/config", "readOnly": True}],
                      "ports": [{"containerPort": 8080}],
                      "env": [{"name": "SERVICE_NAME", "value": name},
                              {"name": "OTEL_EXPORTER_OTLP_ENDPOINT",
                               "value": "http://jaeger.boutique-dev.svc:4317"},
                              {"name": "POD_UID", "valueFrom": {"fieldRef": {"fieldPath": "metadata.uid"}}},
                              {"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}},
                              {"name": "POD_NAMESPACE", "valueFrom": {"fieldRef": {"fieldPath": "metadata.namespace"}}},
                              {"name": "OTEL_RESOURCE_ATTRIBUTES",
                               "value": "k8s.pod.uid=$(POD_UID),k8s.pod.name=$(POD_NAME),k8s.namespace.name=$(POD_NAMESPACE)"}],
                      "resources": {"requests": {"cpu": "25m", "memory": "32Mi"},
                                    "limits": {"cpu": "300m", "memory": "256Mi"}},
                      "readinessProbe": {"httpGet": {"path": "/health", "port": 8080},
                                         "initialDelaySeconds": 5, "timeoutSeconds": 3},
                  }]}}}},
        {"apiVersion": "v1", "kind": "Service",
         "metadata": {"name": name, "namespace": "trace-demo"},
         "spec": {"selector": labels, "ports": [{"port": 8080, "targetPort": 8080}]}},
    ])
if "--preloaded" in sys.argv:
    for doc in docs:
        if doc["kind"] != "Deployment":
            continue
        spec = doc["spec"]["template"]["spec"]
        spec["volumes"].append({"name": "deps", "hostPath": {
            "path": "/var/local/trace-demo/deps", "type": "Directory"}})
        container = spec["containers"][0]
        container["command"] = ["python", "/config/app.py"]
        container.pop("args", None)
        container["volumeMounts"].append({"name": "deps", "mountPath": "/deps", "readOnly": True})
        container["env"].append({"name": "PYTHONPATH", "value": "/deps"})
yaml.safe_dump_all(docs, sys.stdout, sort_keys=False)
