# Fresh test cluster report

## Outcome

Healthy monitoring verified on the new single-node `kind-tracemesh-test` cluster, Kubernetes v1.37.0. Gateway, Orders, Payments, Prometheus, Jaeger and Metrics Server are Ready. Chaos Mesh 2.8.10 is installed with approval. The subsequent approved CPU trial is documented in [LIVE_VALIDATION.md](LIVE_VALIDATION.md#approved-cpu-stress-trial). See [installation validation](LIVE_VALIDATION.md#chaos-mesh-installation).

## Existing clusters

With explicit approval, `tracemesh-dev-control-plane` and `rca-research-control-plane` were stopped and left stopped. Both had running workloads, no Jobs or CronJobs and no matching chaos, experiment or fault CRDs. No active load or fault tooling was identified in the process check. This inspection cannot rule out an external experiment invisible to Kubernetes.

The [pre-stop state](test-results/pre-stop-container-state.json.txt) records container IDs, state, restart policies and mounts. Both containers exited 137 after the stop timeout; the research container already reported an OOMKilled flag before stopping. No containers or volumes were removed, and no cluster configuration was changed. Check node and application health after restoration.

Before stopping, the Docker VM exposed 8 CPUs and 3.827 GiB RAM. Afterwards, recent CPU pressure fell to 0.98% some and 0% full. During the traffic trial 23 pressure samples peaked at 0.81% CPU some, 0% CPU full, 0.14% memory full and 0.02% I/O full. See [traffic evidence](test-results/healthy-traffic.jsonl). No severe pressure was observed during the trial.

## Test environment

The [setup guide](examples/demo-app/README.md) describes the manifests. The test kubeconfig is isolated at `.local/tracemesh-test.kubeconfig`. TraceMesh's existing PostgreSQL settings now select the test context and local Prometheus and Jaeger forwards. The test UI is at http://127.0.0.1:5174, with API at http://127.0.0.1:8001. These depend on the running local processes and port forwards.

## Restore the original containers later

When testing is finished, stop the traffic and local test port forwards. To avoid returning to contention, stop the test node first if it is no longer needed. This preserves its container and volumes.

```sh
docker stop --timeout 90 tracemesh-test-control-plane
docker start tracemesh-dev-control-plane
# Wait for the dev API and node to become Ready before starting research.
docker start rca-research-control-plane
```

Verify both nodes and application health using their existing kubeconfigs. The dev inspection kubeconfig is `.local/dev-inspection.kubeconfig`; use `kubectl --kubeconfig .local/dev-inspection.kubeconfig --context kind-tracemesh-dev get nodes` and `kubectl --context kind-rca-research get nodes`. If health fails, inspect logs without deleting or recreating anything.

TraceMesh's shared database connection settings were changed for this test. After restoring dev, select `kind-tracemesh-dev` and reconnect the prior Prometheus and Jaeger endpoints in Settings. The earlier endpoint values were not recorded before switching. Do not restart both clusters alongside the test node unless capacity permits.
