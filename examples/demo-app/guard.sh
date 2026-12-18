#!/bin/sh
# Source this before any operation on the test cluster.
: "${KUBECONFIG:?Set KUBECONFIG to the dedicated test kubeconfig file}"
[ "$(kubectl config current-context)" = kind-tracemesh-test ] || { echo 'Wrong context' >&2; return 1 2>/dev/null || exit 1; }
[ "$(docker inspect -f '{{ index .Config.Labels "io.x-k8s.kind.cluster" }}' tracemesh-test-control-plane)" = tracemesh-test ] || { echo 'Wrong kind container' >&2; return 1 2>/dev/null || exit 1; }
kubectl --context kind-tracemesh-test get node tracemesh-test-control-plane >/dev/null || { return 1 2>/dev/null || exit 1; }
[ "$(kubectl --context kind-tracemesh-test get --raw /readyz)" = ok ] || { echo 'API not ready' >&2; return 1 2>/dev/null || exit 1; }
