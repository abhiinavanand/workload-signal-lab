# Dedicated test environment

These manifests are **prepared, not deployed or live-validated**. Proceed only after checking host and Docker headroom. Preserve all existing clusters. If capacity is inadequate, obtain approval before stopping any existing container, or use a larger host. Stop on severe CPU, memory or I/O pressure.

## Create the isolated cluster

From the TraceMesh repository root, check `docker info`, `docker stats --no-stream`, `kind get clusters`, host memory and disk. Confirm `tracemesh-test` does not already exist. Set a dedicated kubeconfig so the default research context stays untouched.

```sh
export KUBECONFIG="$PWD/.tracemesh-test.kubeconfig"
kind create cluster --name tracemesh-test --kubeconfig "$KUBECONFIG" --config examples/demo-app/kind.yaml
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test get nodes
```

Check the server version against Chaos Mesh compatibility before requesting installation approval. Do not reuse an existing cluster of the same name without investigating it.

## Deploy telemetry and application

Only after the guard passes and capacity is sufficient

```sh
docker build -t tracemesh-demo:local examples/demo-app
kind load docker-image tracemesh-demo:local --name tracemesh-test
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.8.0/components.yaml
# Local kind only, when kubelet serving certificate validation fails
kubectl --context kind-tracemesh-test -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl --context kind-tracemesh-test apply -f examples/demo-app/jaeger.yaml
kubectl --context kind-tracemesh-test apply -f examples/demo-app/prometheus.yaml
kubectl --context kind-tracemesh-test apply -f examples/demo-app/deployment.yaml
kubectl --context kind-tracemesh-test -n demo-app get pods
kubectl --context kind-tracemesh-test -n observability-test get pods
kubectl --context kind-tracemesh-test top pods -n demo-app
```

The Prometheus config scrapes kubelet cAdvisor and annotated demo pods. Kubelet TLS verification is disabled for local kind only. Jaeger accepts OTLP directly, so no collector is required. Its in-memory storage and Prometheus emptyDir are ephemeral. Verify target health at `/targets` and verify actual series with `container_cpu_usage_seconds_total{namespace="demo-app"}`, `container_memory_working_set_bytes{namespace="demo-app"}`, and `http_requests_total{namespace="demo-app"}`. Verify Jaeger traces contain all three services and linked parent spans.

## Connect TraceMesh

Run the existing backend and frontend against the existing PostgreSQL database. Ensure the backend's kubeconfig includes the test context. Prefer a dedicated backend kubeconfig and keep any existing context intact. A backend running in a container needs a reachable kind API address and readable certificate paths. Forward the test services in separate terminals

```sh
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test -n observability-test port-forward svc/prometheus 9090:9090
kubectl --context kind-tracemesh-test -n observability-test port-forward svc/jaeger 16686:16686
kubectl --context kind-tracemesh-test -n demo-app port-forward svc/gateway 18080:8080
```

In Settings select `kind-tracemesh-test`, connect Prometheus at `http://127.0.0.1:9090` and Jaeger at `http://127.0.0.1:16686` for a host backend. For a Docker backend use `http://host.docker.internal:9090` and `http://host.docker.internal:16686` if reachable, with the configured host allowlists. Check workload ownership and pod UID mapping, topology and namespace filtering. TraceMesh discovers relationships from traces.

## Healthy observations

After confirming resource headroom, send bounded traffic, for example

```sh
for i in $(seq 1 180); do curl --max-time 5 -fsS http://127.0.0.1:18080/ >/dev/null || break; sleep 1; done
```

Wait for a fresh healthy Prometheus window with enough distinct scrapes. In workload details explicitly attest the healthy window before capturing each baseline. Inspect sample count, mean, standard deviation, variance floor and readiness. Do not seed summaries. The baseline capture API is `POST /workloads/{uid}/baselines?namespace=demo-app` with JSON `{"range_seconds":900,"healthy_window_confirmed":true}`. Confirm healthy anomaly and RCA results. Only request Chaos Mesh and experiment approval after these checks. See [external experiments](../chaos/README.md).

## Cleanup

Stop port forwards and traffic. Remove approved experiments first and confirm recovery. If the entire test cluster should be removed, obtain approval and verify the guard before `kind delete cluster --name tracemesh-test`. Do not delete any other cluster or the shared database.
