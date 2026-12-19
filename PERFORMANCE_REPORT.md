# Milestone 9 performance and reliability

## Scope and method

The existing kind-tracemesh-test cluster was used for bounded, read-only collection. Both original control-plane containers remained stopped. No faults, workloads or infrastructure were deployed. The healthy cycle test wrote to a separate local PostgreSQL database containing copied connection settings and baseline summaries. Monitoring was paused in that database afterward.

The profile wraps HTTP sends, Kubernetes API calls, SQLAlchemy cursor execution, graph construction and RCA ranking. HTTP and database durations below are sums of individual calls and can overlap. Process CPU and peak RSS describe the profiling process, including imports and collection, and do not represent a continuously running server. Each profile is one observation. Traffic, cache state and host load were uncontrolled, so these timings are indicative.

## Live collection comparison

The baseline queried four workloads in independent-demo separately. The batched path queried the same namespace with grouped PromQL. The first two runs both observed four verified edges. The later cached run occurred after traffic had stopped and had no fresh verified edges.

| Measurement | Legacy | Batched | Cached cold | Cached warm |
| --- | ---: | ---: | ---: | ---: |
| Collection wall time, s | 1.253 | 0.485 | 0.493 | 0.105 |
| Process CPU, s | 0.685 | 0.330 | 0.310 | 0.022 |
| Peak process RSS, MiB | 138.0 | 129.9 | 131.0 | — |
| Prometheus calls | 31 | 12 | 12 | 12 |
| Prometheus aggregate call time, s | 4.762 | 0.160 | 0.236 | 0.341 |
| Jaeger calls | 9 | 9 | 9 | 0 |
| Jaeger aggregate call time, s | 1.193 | 0.382 | 0.181 | 0 |
| Kubernetes calls | 12 | 12 | 12 | 0 |
| Kubernetes aggregate call time, s | 0.293 | 0.221 | 0.245 | 0 |
| Database calls | 4 | 4 | 4 | 0 |
| Database cursor time, s | 0.0125 | 0.0044 | 0.0043 | 0 |
| Graph construction, s | 0.00415 | 0.00265 | 0.00110 | 0 |
| RCA ranking, s | 0.00053 | 0.00040 | 0.00041 | 0.00004 |

The batched sample reduced Prometheus calls by 61%. A separate comparison of 545 live values found zero mismatches. The warm sample reuses inventory and trace evidence, so it is not a full persisted cycle. Results are in [raw profiles](test-results/m9/) and [query comparison](test-results/m9/batch-comparison.json).

Three healthy persisted cycles took 0.522, 0.244 and 0.448 seconds including the test's status read. Three workloads were Healthy and one Unknown because previously baselined HTTP metrics were missing. No anomaly was reported. The cycles were invoked 15 seconds apart by the validation tool, so they do not measure scheduler jitter. The [cycle evidence](test-results/m9/healthy-cycles.json) is separate from the historical M8 run of 16 completed cycles. Fifteen historical cycles had recorded durations, with mean 2.317 s, median 1.490 s and range 0.789–9.906 s. These runs have different conditions.

A separate run of the actual monitoring worker completed three cycles. Start intervals were 14.991 and 15.004 seconds for a configured 15-second interval. Recorded cycle durations were 0.462, 0.091 and 0.441 seconds. This short run does not establish long-term scheduling reliability. See [scheduler evidence](test-results/m9/scheduler.json).

## Bottlenecks and changes

Prometheus requests dominated aggregate time in the initial profile. Queries now group by pod within a namespace, use a shared connection pool and cap concurrency at four. Results are reused within a cycle. Each query can fail independently. Complete failures back off and retry. Rate calculations retain Prometheus counter-reset handling.

Inventory is cached for 30 seconds. Trace collection refreshes every 60 seconds with overlap, deduplicates trace IDs and rebuilds the graph when evidence or workload identities change or evidence expires. The cache is bounded to 1,000 traces. Freshness distinguishes currently observed edges from historical edges inside the 900-second evidence window. Expired edges are removed. Failed refreshes suppress graph evidence. Sampling limits and delayed spans can leave gaps.

Monitoring uses the existing PostgreSQL advisory lock. Cycles do not overlap, scheduling accounts for elapsed cycle time, and failed cycles back off. A cooperative cycle budget is checked between namespace collections. In-flight calls can exceed that budget. Cycle records remain durable. Retention now applies only to monitoring-cycle records and preserves incident and experimental history.

Baseline lookup by workload now filters in SQL. Read-only PostgreSQL EXPLAIN ANALYZE on the small validation database used the baseline primary key in 0.035 ms. Active incident, history and cycle-retention queries took 0.076, 0.060 and 0.035 ms respectively. Small tables can legitimately use sequential scans. No new index was justified by these measurements. [Plans](test-results/m9/database-plans.json) include the actual operators.

SSE snapshots are shared briefly across clients, and the frontend updates individual query-cache sections. The live polling fallback is 60 seconds while connected and 15 seconds when reconnecting. Discovery polls every 30 seconds and topology every 60 seconds. These are configured intervals, not browser-measured request rates. Workload tables are paginated, and graph rendering is limited to visible elements. Incident histories are paginated. Visual verification remains pending because prior browser access was denied.

## Detection and accuracy

The validated conservative profile remains the default with a 300-second rate window and the existing persistence policy. Balanced uses 120 seconds. Fast uses 60 seconds and two distinct CPU or throttling observations. Both are experimental and require separately captured healthy baselines. Thresholds and RCA weights are unchanged. Lifecycle failures remain immediate. Missing, stale and insufficient observations cannot establish healthy recovery.

The earlier CPU trials reported 111.6 and 127.8 seconds. No new fault was injected. Scrape interval, five-minute rate smoothing, distinct-sample persistence and scheduling all contribute to delay. A 30–60 second CPU target has not been demonstrated.

A persistence-only sensitivity analysis reuses valid M7 snapshots. It keeps the original five-minute observations and changes only the CPU persistence count. It does not simulate the 60-second rate window or account for new collection scheduling. The sample comprises 15 valid fault trials and 3 controls, with workload-trial units.

| Metric | Conservative | Fast persistence only |
| --- | ---: | ---: |
| TP / FP / FN / TN | 15 / 7 / 0 / 32 | 15 / 7 / 0 / 32 |
| Precision | 0.682 | 0.682 |
| Recall | 1.000 | 1.000 |
| F1 | 0.811 | 0.811 |
| Control false-positive rate | 0 | 0 |
| Target latency mean, s | 64.68 | 60.41 |
| Target latency median, s | 52.59 | 52.59 |
| Target latency range, s | 26.13–114.21 | 26.13–114.21 |

The seven false positives include affected non-target workloads. Control sample size is small. This is exploratory reuse, not held-out validation. No profile was selected from these results. See [sensitivity evidence](test-results/m9/accuracy-sensitivity.json).

Replaying 3,400 archived rankings across all five algorithms on identical evidence produced zero mismatches. This confirms scoring parity for the recorded inputs, not accuracy of new metric windows. Original research replay also produced zero JS/Python mismatches across 36 complete trials. Incident lifecycle outcomes for faster profiles remain unmeasured. The original M7 results and failures remain in [the partial report](test-results/m7/PARTIAL_REPORT.md).

## Telemetry coverage

Supplemental read-only evidence includes throttled CPU periods, usage relative to complete container limits, readiness, restarts and last recorded OOM terminations. gRPC queries support standard seconds and legacy OpenTelemetry milliseconds histograms. The independent application exposed legacy rpc_server_duration_milliseconds series with Kubernetes labels. At a recorded active-traffic timestamp, productcatalogservice had mean latency 0.000784 s, throughput 0.17639 requests/s and error ratio 0. The other three workloads had no matching gRPC measurements. At idle, zero throughput can be valid while latency and error ratios are unavailable. Fifteen available query values matched direct Prometheus re-queries. [Historical evidence](test-results/m9/extended-historical.json) and [comparison](test-results/m9/extended-comparison.json) retain the queries and values.

Supplemental signals do not change RCA scoring. HTTP instrumentation and status labels remain prerequisites. Trace-derived dependency latency remains limited to sampled spans. CPU throttling can be opted into anomaly detection with separate healthy capture as appropriate.

The historical gRPC status breakdown contained code 0 at 0.17639 requests/s for productcatalogservice. Restart-rate series were unavailable for all four workloads in the current scrape. Pod readiness and restart totals were available from Kubernetes. See [additional telemetry](test-results/m9/extended-additional.json) and [historical status codes](test-results/m9/extended-status-historical.json).

## Synthetic scalability

The bounded benchmark uses synthetic chain graphs with one anomalous workload. It times detection, graph construction, ranking and one SQLite cycle write. It excludes Kubernetes, Prometheus, Jaeger and PostgreSQL. Memory is peak Python allocation measured by tracemalloc. API latency is the median of ten in-process snapshot serialization requests. These figures do not establish production throughput.

| Workloads | Cycle ms | Graph ms | RCA ms | SQLite write ms | Peak Python MiB | API median ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 23.35 | 1.02 | 3.85 | 15.92 | 0.42 | 1.26 |
| 50 | 17.37 | 1.45 | 0.61 | 3.46 | 0.32 | 1.58 |
| 100 | 28.70 | 3.02 | 0.77 | 3.40 | 0.63 | 1.27 |
| 250 | 67.12 | 7.48 | 1.25 | 3.64 | 1.55 | 1.36 |
| 500 | 138.38 | 16.54 | 2.57 | 3.89 | 3.13 | 1.59 |

## Verification and limitations

All 97 backend tests and 23 frontend tests passed. Backend tests used a disposable PostgreSQL database, including advisory locks and restart persistence. Migration 008 was upgraded, downgraded to 007 and upgraded again. Backend lint and wheel build passed. Frontend lint, tests and production build passed. The production bundle still produces a chunk-size warning. The API probe returned HTTP 200 for readiness, policy, monitoring, discovery and SSE. One short-lived API process used approximately 141 MiB RSS after the probe and 1.39 seconds of CPU including startup. [API probe](test-results/m9/api-probe.json) records individual response times.

One frontend run timed out in the guided-setup test under concurrent load. The isolated test and subsequent full suites passed. The test remains sensitive to local scheduling load.

No live fault detection latency or recovery improvement was measured. Faster profiles need independent healthy controls and held-out fault validation before production adoption. Browser visual acceptance remains pending after the earlier permission denial. Multi-worker load, large PostgreSQL histories, extended outages and high-cardinality traces remain untested. The bounded synthetic benchmark does not cover those conditions.

## Reproduction

See [monitoring configuration](MONITORING_CONFIGURATION.md). The tools in `tools/` include read-only profiling, recorded-ranking replay, persistence sensitivity and synthetic benchmarking. The healthy-cycle tool requires a database named `tracemesh_m9_validation_*` and writes only there. Never point validation tools at a production database.
