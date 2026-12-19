# Milestone 8 · Independent application validation

## Selection and scope

Istio Bookinfo is an independent multi-service application, but its documented telemetry setup uses Envoy sidecars and the Istio control plane. Adding a mesh to this small cluster would increase infrastructure and resource use. See [Bookinfo](https://istio.io/latest/docs/examples/bookinfo/).

The full [OpenTelemetry Demo Kubernetes installation](https://opentelemetry.io/docs/demo/kubernetes-deployment/) recommends 6 GB of free RAM. We used a subset of its upstream Helm chart 0.35.1, application 1.12.0, with frontend, product catalog, recommendation and flagd. The subset uses upstream application images and instrumentation without application source changes. The [architecture](https://opentelemetry.io/docs/demo/architecture/) describes the expected service relationships independently of TraceMesh. The selected older version uses gRPC between services and an in-memory catalog.

Only kind-tracemesh-test / independent-demo was deployed. Docker reported 8 CPUs and approximately 3.83 GiB VM memory; the node and database used roughly 2.3 GiB combined during validation. Both original cluster containers remained stopped and preserved. The existing demo, Prometheus, Jaeger and Metrics Server were retained. No fault was injected. [Milestone 7 partial report](test-results/m7/PARTIAL_REPORT.md) records deferred work and preserves its raw evidence.

## Deployment and instrumentation

[Values](examples/independent-demo/values.yaml) pin the upstream subset. [The renderer](examples/independent-demo/prepare.py) removes chart cluster-scoped resources and adds a resource-limited OpenTelemetry Collector sidecar to the frontend pod. The collector receives OTLP, forwards traces to existing Jaeger, and exports Prometheus metrics. Downward API environment variables supply namespace, pod name and pod UID. A standard spanmetrics connector derives HTTP server counters and durations from the Node frontend's outer HTTP method spans. Its filter avoids counting nested server spans twice. This is a configuration specific to this instrumentation, kept with the example. It does not supply HTTP metrics for gRPC services.

The [scrape job](examples/independent-demo/prometheus-scrape.yaml) maps exported Kubernetes resource labels to namespace and pod. The [configuration helper](examples/independent-demo/configure-scrape.py) preserves existing jobs and checks the test context. After changing the ConfigMap, wait for the projected file to update and send SIGHUP to the Prometheus process. The validation did not restart Prometheus or erase its storage.

For a reviewed deployment, first verify the context and resources, then render locally with Helm and PyYAML. These commands change the dedicated cluster and require appropriate approval.

```sh
kubectl config current-context
kubectl --context kind-tracemesh-test get nodes
.venv/bin/python examples/independent-demo/prepare.py > .local/independent-ready.yaml
kubectl --context kind-tracemesh-test create namespace independent-demo
kubectl --context kind-tracemesh-test apply -f .local/independent-ready.yaml
.venv/bin/python examples/independent-demo/configure-scrape.py
kubectl --context kind-tracemesh-test -n observability-test exec deploy/prometheus -- \
  /bin/sh -c 'grep independent-otel /etc/prometheus/prometheus.yml'
# After verifying the projected configuration:
kubectl --context kind-tracemesh-test -n observability-test exec deploy/prometheus -- \
  /bin/sh -c 'kill -HUP 1'
```

## Healthy verification

The onboarding API discovered four ready deployments and four pods. All four had verified pod UID mappings and sufficient resource baselines. Frontend had five sufficient baselines and each other workload had two, for 11 total. CPU and memory were available for all four. HTTP throughput, 5xx ratio and mean latency were available for frontend. Downstream gRPC request metrics remain unavailable in the HTTP fields. Missing metrics were left missing. Baselines include startup samples, especially frontend memory, and should be reviewed for steady-state suitability before faults.

Bounded traffic used the Kubernetes API service proxy, at most one request every two seconds. The combined traffic log contains 259 responses, 257 HTTP 200 and two HTTP 503 during the frontend rollout. All four pods were healthy afterward. The final monitoring snapshot reported no_anomalies and zero incidents, with 16 completed cycles recorded. Monitoring was paused after traffic stopped to avoid interpreting an idle test as an incident.

The final sampled 33 distinct traces with matching workload identities contained four verified directed relationships. The raw client/server parent-span counts matched the graph exactly.

| Caller | Callee | Raw / discovered observations |
| --- | --- | ---: |
| frontend | productcatalogservice | 54 / 54 |
| frontend | recommendationservice | 11 / 11 |
| recommendationservice | productcatalogservice | 11 / 11 |
| recommendationservice | flagd | 11 / 11 |

These are bounded Jaeger query counts, not total lifetime counts. The architecture documentation agrees with these relationships. TraceMesh received no expected graph or fault labels.

Prometheus targets were up for kubelet-cadvisor, independent-otel and the three existing demo-pods targets. Eleven historical metric values matched direct Prometheus queries at identical timestamps. Nine HTTP metric/workload combinations were unavailable. The [evidence](test-results/m8/) includes raw relevant Jaeger spans, queries, readiness, cycle records and traffic. The span export excludes unrelated process attributes.

## Generalization audit

Discovery uses Kubernetes ownership and UIDs. Metric queries use namespace/pod labels and standard series. Trace mapping requires pod UID and namespace agreement. Baselines, detection, ranking, incident correlation and graph rendering use discovered identities. No Gateway, Orders or Payments names were found in the production engines. Demo names remain in fixtures and experimental tools. The preview-only lab previously fixed its scope to demo-app; its context and namespace are now explicit administrator configuration, disabled unless both are set. Tests cover a different namespace. No ranking or detector algorithms changed.

## Fault proposals · approval required

[CPU proposal](examples/independent-demo/proposed/cpu.yaml) targets one productcatalogservice container, with one worker at 50% for 120 seconds and a 300m CPU limit. [Network proposal](examples/independent-demo/proposed/network.yaml) delays frontend egress to one recommendationservice pod by 200 ms for 120 seconds. Both manifests passed server-side dry run only. No namespace injection annotation or fault resource was created.

The network experiment tests the observed frontend → recommendation link. Direct gRPC latency baselines are unavailable, so RCA may rank the frontend symptom or abstain. The network fault is a link fault and cannot establish a uniquely correct workload root without additional evidence. Recheck pod identities, traffic, headroom and baseline readiness before any separately approved trial.

## Checks and limitations

All 87 backend tests passed against a disposable migrated PostgreSQL database. Frontend tests passed 22. Ruff, ESLint, frontend production build and backend wheel build passed. Migration upgrade/downgrade/upgrade passed on a disposable database. Research parity reported zero JavaScript mismatches over 36 complete trials. The frontend build warns about a roughly 624 kB chunk.

Browser access was declined by the browser security gate. Visual verification remains pending. No fault trials were executed and no commits or pushes were made.
