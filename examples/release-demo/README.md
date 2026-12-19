# Optional local demonstration

These manifests reuse the lightweight application source in ../demo-app. They deploy Gateway → Orders → Payments with Prometheus metrics and OpenTelemetry traces. They are independent of the production chart. No fault injection or Chaos Mesh is installed.

Use a disposable kind environment or an explicitly approved development context with spare resources. The Prometheus manifest uses kind-compatible kubelet TLS verification settings and ephemeral storage. It is unsuitable for production. The Jaeger all-in-one instance also uses ephemeral memory storage. The manifests create a uniquely named ClusterRole and binding for scraping; review them before applying.

For an existing approved kind cluster, replace CONTEXT and KIND_NAME with its names. Verify the context before every change.

```sh
kubectl config get-contexts
kubectl --context "$CONTEXT" get nodes
docker build -t tracemesh-demo:local examples/demo-app
kind load docker-image tracemesh-demo:local --name "$KIND_NAME"
kubectl --context "$CONTEXT" apply -f examples/release-demo/jaeger.yaml
kubectl --context "$CONTEXT" apply -f examples/release-demo/prometheus.yaml
kubectl --context "$CONTEXT" apply -f examples/release-demo/deployment.yaml
kubectl --context "$CONTEXT" -n tracemesh-release-demo rollout status deployment/gateway
kubectl --context "$CONTEXT" -n tracemesh-release-demo port-forward svc/gateway 18088:8080
```

In another terminal run `python3 examples/release-demo/traffic.py --seconds 60`. Traffic is limited to one local request per second, for at most 180 seconds. Forward the observability services separately if needed:

```sh
kubectl --context "$CONTEXT" -n tracemesh-demo-observability port-forward svc/prometheus 19090:9090
kubectl --context "$CONTEXT" -n tracemesh-demo-observability port-forward svc/jaeger 16686:16686
```

Configure TraceMesh with the service DNS endpoints if it runs in-cluster, or with container-reachable addresses for Compose. Select the demo namespace and initialize healthy baselines only after checking real telemetry. Default endpoints are `http://prometheus.tracemesh-demo-observability.svc:9090` and `http://jaeger.tracemesh-demo-observability.svc:16686`. Review ownership before removing the example resources. Optional fault experiments are described in ../../FAULT_VALIDATION.md and require separate authorization. No faults were run for this release.
