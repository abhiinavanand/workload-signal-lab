# Monitoring configuration

Run `alembic upgrade head` from `backend` before starting the API. Monitoring remains paused until explicitly enabled in the dashboard. Select a limited namespace scope for local use.

## Detection profiles

Set `DETECTION_PROFILE` in the backend environment and restart the backend to change profiles.

| Profile | Counter rate window | Persistence | Status |
| --- | --- | --- | --- |
| conservative | 300 seconds | Existing configured count, default 3 | Validated default |
| balanced | 120 seconds | Existing configured count | Experimental |
| fast | 60 seconds | 2 for CPU and throttling, existing count for other metrics | Experimental |

Prometheus `rate` handles counter resets. Persistence counts distinct source scrape timestamps, with the existing freshness and maximum-gap checks. A faster profile has separate baseline storage and requires a new, explicitly attested healthy capture. No historical data is silently copied between profiles. Window selection and persistence settings have not been validated by new fault trials. The 30–60 second CPU detection target remains unverified.

`ANOMALY_EXTENDED_METRICS=true` enables CPU throttled-period ratio collection for detection and baseline capture. It defaults to false. Existing RCA weights are unchanged. `ANOMALY_MIN_REQUESTS` defaults to 0 (disabled). A positive value requires enough estimated requests in the selected rate window before latency or error rate can contribute. Missing throughput then makes those signals unavailable.

The existing `ANOMALY_Z_THRESHOLD`, `ANOMALY_MIN_SAMPLES`, `ANOMALY_CONSECUTIVE`, `ANOMALY_MAX_AGE`, `ANOMALY_MAX_GAP`, `ANOMALY_FLOORS` and `ANOMALY_DELTAS` settings remain available. Threshold changes require independent validation.

## Telemetry and collection

The default Prometheus labels are `namespace` and `pod`. Set `PROMETHEUS_NAMESPACE_LABEL` and `PROMETHEUS_POD_LABEL` to alternate valid label names, such as `k8s_namespace_name` and `k8s_pod_name`, when needed. Values must correspond to actual Kubernetes names. Trace identity still requires a verified pod UID, from `k8s.pod.uid` or `k8s_pod_uid`. Service names alone never establish identity.

Monitoring batches queries by namespace with at most four concurrent Prometheus requests per collector and an 8-second request timeout. A complete endpoint failure backs off for 15–120 seconds. Partial failures remain explicitly missing or erroneous. Kubernetes discovery is cached for 30 seconds. Jaeger refreshes every 60 seconds with a 15-second overlap and a 900-second evidence window. The process-local cache holds at most 1,000 traces. Query limits and delayed spans can reduce coverage. Edges within the evidence window but older than twice the refresh interval are labelled historical in the cycle freshness summary. Expired edges are removed. A failed trace refresh disables graph evidence until a successful refresh.

The database advisory lock permits one monitoring leader per database. Cycles do not overlap. Scheduling targets the configured start interval, with exponential backoff after cycle failures. `MONITORING_CYCLE_BUDGET` defaults to 120 seconds and is checked between namespace collections. It is a cooperative budget, so an in-flight request can exceed it. Shutdown waits for the current bounded work to finish. Kubernetes failures stop a cycle without resolving incidents. Missing or stale telemetry cannot establish recovery.

The retention setting applies only to completed, failed and interrupted monitoring-cycle records. Active and resolved incidents, their history and research evidence are retained. Size storage for long-running installations.

## Supplemental metrics

Workload details show read-only CPU throttling, resource-to-limit ratios, pod readiness, restarts, last recorded OOM terminations and available gRPC metrics. Restart rate requires the kube-state-metrics restart counter. The gRPC queries support standard seconds histograms and legacy OpenTelemetry millisecond histograms. Rates require compatible Kubernetes labels and enough counter samples. Mean latency and error ratios require a nonzero denominator. An idle rate of zero is distinct from missing data. OOM records describe the last termination, not a complete event history. Supplemental evidence does not alter RCA scoring.

Prometheus must scrape cAdvisor and the relevant application or OpenTelemetry exporter. HTTP metrics currently require the documented HTTP series and status labels. Dependency latency comes from observed client/server spans in Jaeger. No application instrumentation is installed by TraceMesh.

Downgrading migration 008 removes the experimental profile baseline table. Export those summaries first if they are needed. Conservative baseline storage is unaffected.

## Production security configuration

Set SESSION_SECRET to a random value of at least 32 characters. Supply a separate BOOTSTRAP_TOKEN of at least 32 characters only during initial administrator setup. COOKIE_SECURE defaults to true. Set TRUSTED_HOSTS to the actual dashboard hostname and KUBE_IN_CLUSTER_ONLY=true for service-account deployments. CHAOS_LAB_PREVIEW_ENABLED defaults to false.

PROMETHEUS_ALLOWED_HOSTS is a comma-separated hostname allowlist for both Prometheus and Jaeger. INTEGRATION_ALLOWED_ORIGINS restricts these integrations to exact origins, including ports, and is required in production. Production DATABASE_URL must use the psycopg driver and sslmode=verify-full. PROMETHEUS_CREDENTIAL_ORIGIN and JAEGER_CREDENTIAL_ORIGIN bind optional PROMETHEUS_BEARER_TOKEN and JAEGER_BEARER_TOKEN to exact HTTPS origins. ALLOW_INSECURE_INTEGRATION_AUTH defaults to false. Use network egress restrictions in addition to host allowlists.

See [Notifications](NOTIFICATIONS.md) for SMTP and webhook settings and [Operations](OPERATIONS.md) for backup, restore and retention.
