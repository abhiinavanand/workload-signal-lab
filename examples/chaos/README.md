# External fault experiments

**Approval is required before installing Chaos Mesh and before each disruptive experiment.** These files are prepared only. See the live validation report for server-side dry-run results. The approved CPU trial is documented in the live validation report. Never run them against another cluster. Chaos Mesh runs a privileged daemon; namespace scoping is an additional guard, not a security boundary.

The chart is 2.8.10. The [supported releases](https://chaos-mesh.org/supported-releases/) list Kubernetes 1.35–1.37 for 2.8. Check the actual server version, kernel netem support, containerd socket and available capacity first. The [official Helm guide](https://chaos-mesh.org/docs/production-installation-using-helm/) describes installation. Resource limits below are estimates, and stress processes consume additional target-container resources. Reserve headroom for Kubernetes, the chart and image pulls.

After separate approval, with the dedicated kubeconfig exported and the guard passing, inspect the chart before installation.

```sh
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test version
docker exec tracemesh-test-control-plane ls -l /run/containerd/containerd.sock
helm show values chaos-mesh --repo https://charts.chaos-mesh.org --version 2.8.10
helm upgrade --install chaos-mesh chaos-mesh --repo https://charts.chaos-mesh.org \
  --version 2.8.10 --kube-context kind-tracemesh-test --namespace chaos-mesh \
  --create-namespace -f examples/chaos/values.yaml
kubectl --context kind-tracemesh-test -n chaos-mesh get pods
```

The install procedure is recorded here for reproducibility. Check rendered RBAC and chart support for namespace-scoped mode before installation. Check the CRDs and server-side dry-run each manifest after installation. The HTTP experiment assumes plaintext HTTP on port 8080. The network experiments select Orders traffic to Payments; DNS, routing and netem support may affect results.

Namespace filtering is enabled. The test namespace is deliberately unannotated until an experiment is separately approved. Immediately before an approved trial, annotate only `demo-app` with `chaos-mesh.org/inject=enabled`, and remove that annotation after cleanup with `kubectl --context kind-tracemesh-test annotate ns demo-app chaos-mesh.org/inject-`. Verify the guard before either operation.

Run **one** approved experiment at a time after checking all three pods, scrape health, baseline readiness and resource pressure. Use the dedicated kubeconfig. Repeat the guard immediately before each apply and delete. Example for an approved CPU trial

```sh
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test -n demo-app get pods
kubectl --context kind-tracemesh-test apply --dry-run=server -f examples/chaos/cpu-stress.yaml
# Only after explicit approval
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test apply -f examples/chaos/cpu-stress.yaml
# Cleanup immediately on contention, or after the trial
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test delete -f examples/chaos/cpu-stress.yaml --ignore-not-found
kubectl --context kind-tracemesh-test -n demo-app get pods
```

The CPU trial is bounded to 120 seconds; the other manifests use 45 seconds. Substitute only the approved file in the example for memory stress, pod failure, network latency, packet loss or HTTP errors. For pod failure verify the deployment returns to Ready. For network and HTTP faults verify traffic and measured error/latency changes; a successful CR creation alone does not prove injection. Memory stress may be too small to trigger a statistical anomaly. Do not increase it without checking limits and headroom. Stop on severe pressure, delete the experiment, and verify recovery before another trial.

After all experiments are removed, uninstall only the test release if approved. Chaos Mesh CRDs may remain; do not delete CRDs or namespaces indiscriminately.

Official schemas and constraints are described in the [stress](https://chaos-mesh.org/docs/simulate-heavy-stress-on-kubernetes/), [pod](https://chaos-mesh.org/docs/simulate-pod-chaos-on-kubernetes/), [network](https://chaos-mesh.org/docs/simulate-network-chaos-on-kubernetes/) and [HTTP](https://chaos-mesh.org/docs/simulate-http-chaos-on-kubernetes/) guides.

## Controller namespace permission

In the tested 2.8.10 namespace-scoped chart, namespace filtering required read access to namespaces that the installed controller role lacked. If the controller logs a forbidden namespace list, verify the context and patch the chart's controller ClusterRole as follows before any approved experiment

```sh
. ./examples/demo-app/guard.sh || exit 1
kubectl --context kind-tracemesh-test auth can-i list namespaces \
  --as=system:serviceaccount:chaos-mesh:chaos-controller-manager
# Only if permission is missing and the role's first rule matches the chart:
kubectl --context kind-tracemesh-test get clusterrole chaos-mesh-chaos-controller-manager-cluster-level -o yaml
kubectl --context kind-tracemesh-test patch clusterrole chaos-mesh-chaos-controller-manager-cluster-level \
  --type=json -p='[{"op":"add","path":"/rules/0/resources/-","value":"namespaces"}]'
```

This grants get/list/watch on namespaces. Helm upgrades can overwrite the patch. Check permissions and controller logs after each upgrade. See the [CPU trial report](../../LIVE_VALIDATION.md#approved-cpu-stress-trial) for the observed failure and cleanup.
