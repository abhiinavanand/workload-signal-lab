# Guided setup and readiness

Open **Guided setup** in the sidebar. The ten steps connect a local kubeconfig context, inspect permissions, show discovery, select monitoring namespaces, configure Prometheus and Jaeger, review coverage, capture healthy baselines, enable monitoring and open the dashboard. Prometheus and Jaeger can be skipped. Monitoring starts paused; choose a narrow namespace scope for local use. An empty scope means all namespaces.

The API uses the server's trusted kubeconfig. Discovery and access reviews require appropriate read-only permissions. Metrics Server provides current pod metrics; Prometheus provides historical resource and instrumented HTTP metrics. Jaeger must receive recent spans with verifiable Kubernetes identities for topology-aware ranking. Connectivity alone does not establish telemetry coverage. Configure trusted endpoints in Settings and arrange exporters separately.

## Readiness and baselines

**Telemetry** shows integration health, metric freshness, verified identities and dependency coverage. **Baselines** shows sample counts, mean, standard deviation, the configured floor, effective deviation, latest observations and rejected captures. The readiness endpoint limits results to 30 workloads; select a namespace for larger installations. Missing metrics remain unavailable. A sufficient stored baseline does not imply a fresh observation.

Baseline capture is explicit and requires confirmation that the entire selected window was healthy. The wizard uses one hour. Existing contamination checks reject lifecycle failures and observations anomalous against prior baselines. Initial capture relies on the operator's attestation. The API records accepted and rejected capture decisions; older attempts before revision 007 cannot be recovered. No automatic learning occurs during monitoring.

Read-only endpoints include `GET /onboarding/readiness?namespace=...` and `GET /monitoring/cycles?limit=50`. The latter records wall-clock start/end, monotonic elapsed duration, worker identity and status. An unfinished cycle can be marked interrupted by a subsequent worker; its completion time remains unknown. Disabled workers and lock contention do not create cycle records. External recorder gaps alone cannot establish whether monitoring stopped.

## Development lab

The lab is disabled by default. Set `CHAOS_LAB_PREVIEW_ENABLED=true`, `CHAOS_LAB_CONTEXT` and `CHAOS_LAB_NAMESPACE` on a private local API and restart to enable preview only. Both scope settings must be explicit. The server accepts only the configured context and namespace, validates the discovered workload/pod/container, and bounds duration to 10–120 seconds and intensity to 1–50 (CPU percent or memory MB). Only CPU and memory StressChaos manifests are supported. The lab has no Kubernetes write endpoints. Preview is separate from monitoring and RCA.

A local operator must obtain independent approval, verify the context and pod, save the preview as a manifest and explicitly execute it with their own authorized credentials. The operator must inspect and remove only the named experiment using the configured context and namespace. Check for an existing resource of that name before creating one. Do not enable the lab on a shared or public API.

## Recording gap

The Milestone 5 external recording gap of 833.7 seconds cannot be attributed conclusively to a recorder failure or a monitoring outage from the retained evidence. Earlier cycle summaries were overwritten, and missing timestamps cannot be reconstructed. New durable cycle records and recorder wall/monotonic timestamps provide independent evidence for future investigations. They cannot prove what happened during the historical gap.
