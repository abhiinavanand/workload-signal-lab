# Fresh-cluster live validation

## Healthy monitoring

The dedicated `kind-tracemesh-test` node is Ready. All three application deployments and the Metrics Server, Prometheus and Jaeger deployments rolled out. The Prometheus targets `kubelet-cadvisor` and all three `demo-pods` were up. `kubectl top` reported Gateway 6m / 39Mi, Orders 10m / 39Mi, Payments 7m / 40Mi at the final check. These snapshots use a different window from Prometheus rates.

The TraceMesh discovery API returned three deployments, their owned pods and matching workload UIDs. Jaeger spans carried Kubernetes pod UID and namespace attributes. The topology API returned three verified nodes, zero unresolved nodes and exactly two directed edges. Each edge had 20 observations in the sampled query window, with timestamps and Jaeger client/server evidence. Ten of ten sampled Gateway traces contained all three services.

| Workload | Deployment UID |
| --- | --- |
| Gateway | a45fee2d-ffc1-47b9-8e43-a9d58873cc20 |
| Orders | 39779fbb-124f-4b40-bd47-d06c917073f4 |
| Payments | 0510d278-578c-4272-8f2f-82765e6aff45 |

TraceMesh's latest history point was compared with the corresponding direct Prometheus instant query at the same timestamp. All 15 comparisons passed across CPU, memory, throughput, error ratio and latency for the three workloads. Units are cores, bytes, requests/s, ratio and seconds respectively. See [comparisons](test-results/metric-comparison.json), [topology](test-results/topology-final.json), [discovery](test-results/discovery-initial.json), [targets](test-results/prometheus-targets.json) and [trace sample summary](test-results/jaeger-trace-summary.json).

## Healthy baseline capture

The bounded driver completed 341 successful requests over at most 360 seconds, checking pressure every 15 seconds. No failures were recorded. The healthy window was explicitly attested through the baseline API. All five metrics became sufficient for each workload. The table shows mean, raw standard deviation and effective standard deviation after the variance floor.

| Metric | Gateway | Orders | Payments | Floor |
| --- | --- | --- | --- | --- |
| CPU mCPU | 9.442 / 4.625 / 15 (n=29) | 8.622 / 4.312 / 15 (n=28) | 6.986 / 3.641 / 15 (n=26) | 15 |
| Memory MiB | 40.800 / 1.200 / 10 (n=29) | 40.654 / 1.248 / 10 (n=29) | 41.381 / 1.189 / 10 (n=27) | 10 |
| Latency ms | 20.958 / 1.813 / 10 (n=29) | 10.257 / 0.916 / 10 (n=29) | 0.383 / 0.032 / 10 (n=29) | 10 |
| Error ratio | 0 / 0 / 0.02 (n=29) | 0 / 0 / 0.02 (n=29) | 0 / 0 / 0.02 (n=29) | 0.02 |
| Requests/s | 0.595 / 0.310 / 0.5 (n=30) | 0.596 / 0.318 / 0.5 (n=30) | 0.596 / 0.308 / 0.5 (n=30) | 0.5 |

The detector requires three consecutive observations and a Z threshold of 3. All three workloads reported healthy for the five captured metrics and no anomalies. Throttling, restarts and availability time series were missing. A namespace-scoped RCA run returned `no_anomalies`, no suspected roots, three observed workloads and two verified edges. The five-minute rate window includes startup ramp-up, which lowers the throughput mean. These baselines represent this small test workload.

Raw [baseline summaries](test-results/baseline-capture.json), [anomaly evidence](test-results/anomalies-after-baseline.json) and [healthy RCA](test-results/healthy-rca.json) are saved separately from experiment ground truth.

## Checks and limitations

57 backend tests and 15 frontend tests passed. Ruff, ESLint and the production build passed. The build warns about a chunk over 500 kB. PostgreSQL was reachable, Alembic reported `004 (head)` and `alembic check` found no changes. The offline research replay compared 36 complete trials against JavaScript with zero mismatches. See [test results](test-results/README.md).

Browser visual and console verification remains pending due to the previously denied browser access. API verification was performed directly. The healthy validation above predates the CPU trial below. Chaos Mesh is installed. Each disruptive experiment requires separate approval. Original clusters remain stopped until manually restored.


## Chaos Mesh installation

Installed Helm chart 2.8.10 in `kind-tracemesh-test` only. Kubernetes v1.37.0 is within the [supported 2.8 range](https://chaos-mesh.org/supported-releases/). The node reports containerd 2.3.4 and the socket at `/run/containerd/containerd.sock` exists, matching the [official Helm instructions](https://chaos-mesh.org/docs/production-installation-using-helm/).

The release is deployed with one controller replica and one privileged daemon. Dashboard, DNS server and bundled Prometheus are disabled. Namespace filtering is enabled and the controller targets `demo-app`. The namespace remains unannotated, so injection is not enabled. The controller can read demo-app pods and cannot read kube-system pods in the checked authorization tests. Daemon mTLS remains enabled.

| Component | Ready | CPU / memory snapshot | Limits |
| --- | --- | --- | --- |
| Controller | 1/1 | 8m / 31Mi | 250m / 512Mi |
| Daemon | 1/1 | 0m / 8Mi | 250m / 256Mi |

The test node used 359m CPU and 1901Mi memory in the final Metrics API snapshot. Docker reported 1.855 GiB for the test node. CPU full, memory full and I/O full pressure were all 0% over 10 seconds at the final check. These are snapshots. Both original containers remain stopped. [Installation evidence](test-results/chaos-install-verification.txt) includes the release, permissions and resource checks.

Gateway, Orders and Payments remained 1/1 Ready with zero restarts. Prometheus and Jaeger reported healthy. All 15 captured baselines remained sufficient, and all three workloads reported no anomalies. RCA returned `no_anomalies` with three observed workloads and two verified edges. [Anomaly evidence](test-results/chaos-healthy-anomalies.json) and [RCA evidence](test-results/chaos-healthy-rca.json) are saved.

All six manifests passed Kubernetes server-side dry-run against the installed CRDs. No fault resources exist. Dry-run establishes API acceptance, and runtime injection and recovery remain untested. See [dry-run results](test-results/chaos-server-dry-run.txt).

## Proposed first trial

Pending separate approval, use `examples/chaos/cpu-stress.yaml` with `StressChaos`, namespace `demo-app`, selector `app=payments`, `mode: one`, container `app`, one CPU worker, load 50 and duration 120 seconds. Payments has a 250m CPU limit and 128Mi memory limit. The worker requests approximately half a core of load; observed usage is subject to the container quota. The longer bounded duration allows for the five-minute rate window and three-observation persistence, without guaranteeing detection.

Immediately before an approved trial, recheck headroom and healthy baselines, verify the context, and annotate only demo-app with `chaos-mesh.org/inject=enabled`. Remove the annotation and experiment after cleanup. Stop immediately on severe contention. No experiment has been executed.

## Approved CPU stress trial

One actual injection completed on `kind-tracemesh-test`. The first resource creation failed before injection because the controller could not list namespaces. Its status never selected or injected a pod. Cleanup initially waited on a finalizer. I removed the namespace opt-in and added read-only namespace access to the controller's cluster role, allowing deletion to finish. The same approved trial then ran once. Helm upgrades may overwrite that RBAC adjustment.

The successful trial targeted `demo-app/payments-6f777dc988-2nqlz/app` with one CPU worker at load 50 for 120 seconds, under a 250m CPU limit. Chaos Mesh recorded Apply at 12:14:40 UTC and Recovered at 12:16:39 UTC on 2026-12-18. No chaos resources or stress processes remained, and the namespace opt-in was removed. The original containers remained stopped.

### Measured telemetry

The following ranges use direct one-minute Prometheus rates sampled during the injection. CPU is in cores, latency in milliseconds, and throughput in requests/s.

| Workload | CPU | Throughput | Latency | Error ratio |
| --- | --- | --- | --- | --- |
| Gateway | 0.0077–0.0100 | 0.778–1.000 | 10.95–33.31 | 0 |
| Orders | 0.0053–0.0097 | 0.933–1.000 | 5.02–27.33 | 0 |
| Payments | 0.0038–0.2503 | 0.822–1.000 | 0.17–1.40 | 0 |

Payments reached 96.94% throttled CPU periods and 0.504 throttled seconds per second in the sampled one-minute rates. All 496 bounded Gateway requests, including preflight and recovery, returned HTTP 200. All three pods remained Ready with zero restarts. Peak sampled Docker pressure was 20.91% CPU some, 0% CPU full, 0.39% memory full and 0% I/O full.

### Detection and ranking

The first recorded persistent anomaly was Payments CPU, 111.6 seconds after the Apply event. It had 89.32 mCPU, Z=5.49, severity 0.6196 and three consecutive observations. The detector's five-minute rate window delayed the signal. Earlier snapshots returned no anomaly or insufficient persistence evidence.

All five variants ranked Payments first using identical captured observations and graph inputs. Scores below are at the first localized snapshot.

| Algorithm | Top score | True rank | Top-1 | Top-3 | MRR |
| --- | --- | --- | --- | --- | --- |
| anomaly_only | 0.6196 | 1 | 1 | 1 | 1 |
| anomaly_topology | 0.3873 | 1 | 1 | 1 | 1 |
| anomaly_temporal | 0.7283 | 1 | 1 | 1 | 1 |
| topology_aware | 0.5098 | 1 | 1 | 1 | 1 |
| evidence_topology_aware | 0.5098 | 1 | 1 | 1 | 1 |

There was one valid injection, one pre-injection failure, zero missed valid trials and zero incorrect top rankings. Seven in-fault snapshots before localization had no candidate, including two with insufficient evidence. Each variant localized in 17 snapshots, including the smoothing tail after recovery. No upstream workload crossed the persistence threshold, so this trial does not demonstrate a topology-ranking advantage. One preflight control and one fault trial cannot establish general accuracy or false-positive rates.

### Recovery and baseline protection

Chaos Mesh confirmed recovery at TimeUp. The first recorded `no_anomalies` snapshot occurred 258.9 seconds after deletion confirmation, and three successive sampled healthy snapshots were available by 291.2 seconds. The detector clears when its latest evidence stops qualifying; it has no separate three-healthy-observation clearing rule. Application requests had no observed outage.

All 15 stored baseline summaries were unchanged. A read-only invocation of the existing baseline preparation guard on actual historical Prometheus observations rejected replacement with `Incident-like observations prevent replacing cpuMillicores baseline`. No baseline values, thresholds or weights were changed.

Raw observations, event timestamps, rankings, pressure, traffic, baseline comparisons and evaluation are in [CPU trial evidence](test-results/cpu-trial-live/). The unsuccessful setup attempt is retained in [separate evidence](test-results/cpu-trial/). No other fault was executed.

## Milestone 5 · Continuous monitoring control

The dedicated `kind-tracemesh-test` context was verified. Both original node containers remained stopped. Gateway, Orders and Payments were Ready with zero restarts. Prometheus and Jaeger were reachable. The existing StressChaos resource reported `AllRecovered=True`, `AllInjected=False` and desired phase Stop. No fault was injected for this milestone.

The updated local API ran on port 8002 and the frontend development server on 5175. Browser access to 5175 was declined. Visual acceptance and starting monitoring through the interface remain pending. Monitoring was started and resumed through the API instead.

A bounded healthy control sent 145 successful Gateway requests at no more than one per second. Four distinct recorded monitoring cycles between 14:19:10 and 14:19:54 UTC reported `no_anomalies`, three healthy workloads, two verified edges, and zero incidents. All 15 existing baseline summaries were sufficient. The recorded pressure samples showed CPU some up to 0.35%, memory full up to 0.09%, and I/O full 0%. The three workload UIDs were mapped from Kubernetes discovery.

The backend was restarted with monitoring enabled. The persisted enabled setting survived, a new cycle completed, and the incident list remained accessible with zero records. PostgreSQL lock exclusion and incident history persistence were also tested using deterministic fixtures in a disposable database. Live incident creation, ranking, recovery and post-restart history require the separately approved CPU trial.

Evidence is in [recorded cycles](test-results/m5-monitor-cycles.jsonl), [healthy traffic](test-results/m5-healthy-control.jsonl), [before restart](test-results/m5-before-restart.json), [after restart](test-results/m5-after-restart.json) and [SSE sample](test-results/m5-sse-sample.txt). The SSE sample contains all six snapshot event types. No fault ground truth was supplied to TraceMesh.

A separate approval was requested for the repeat CPU trial targeting one Payments pod, one worker, 50% load, 120 seconds and a 250m limit. The trial has not been executed.

## Milestone 5 · Approved automatic incident CPU trial

The [raw evidence](test-results/m5-cpu-acceptance/) contains the approved manifest, preflight, Chaos Mesh events, monitoring cycles, direct Prometheus queries, traffic, pressure, SSE events and persisted incident history. [Summary](test-results/m5-cpu-acceptance/summary.json) contains the calculated timings.

### Preflight and safety

The selected context was `kind-tracemesh-test`. All three application pods, Prometheus, Jaeger and Chaos Mesh were Ready. The Payments CPU limit was 250m. Fifteen baselines were sufficient, continuous monitoring was enabled, and no active incidents existed. The previous stopped StressChaos was recorded and removed before creating the approved trial. No other fault was run.

Docker Desktop had stopped before the trial. Starting it automatically restarted both original node containers. They were promptly stopped again without changing their configuration or removing data. Both were confirmed stopped before injection and after validation. The test cluster and its local database and port forwards were restored. The node restart caused one restart of each application pod before preflight.

### Automatic lifecycle

| Event | UTC, 2026-12-18 |
| --- | --- |
| Chaos Mesh Apply | 15:29:11 |
| First qualifying CPU source sample | 15:30:14.845 |
| First completed pending-anomaly cycle | 15:30:32.996 |
| Last qualifying source sample at confirmation | 15:31:01.856 |
| Incident detected and Investigating recorded | 15:31:18.837 |
| First ranking persisted | 15:31:18.837 |
| Incident and ranking received over SSE | 15:31:20.855 |
| Chaos Mesh Recover | 15:31:11 |
| Recovery detected | 15:48:38.013 |
| Incident resolved | 15:49:08.916 |

Incident `c7d1ffe5-022e-4f64-a9ba-3f7913c540ec` ranked Payments first. Its initial persistent CPU evidence was 101.36 mCPU, Z=6.29 and three consecutive observations. Repeated observations retained one incident ID. The final history contained nine evidence observations, ten ranking entries and all five lifecycle transitions. SSE carried workload, anomaly, incident, ranking and recovery updates.

The RCA execution timestamp is represented by the persisted Investigating transition and first ranking timestamp. The implementation stamps these with the cycle start time, so execution duration is not independently measured. The first SSE receipt is a separate observed time.

Detection took 127.8 seconds from Apply, 16.2 seconds longer than the previous 111.6-second trial. The first qualifying source sample appeared 63.8 seconds after Apply. The qualifying source samples spanned 47.0 seconds, and the last sample preceded the recorded detection time by 17.0 seconds. That final interval includes scrape/query alignment and monitoring scheduling. Collection and execution completed before the first SSE receipt at 129.9 seconds.

Direct one-minute Prometheus rates reached 0.25003 CPU cores and a throttled-period ratio of 1.0 for Payments. All 592 bounded Gateway requests returned HTTP 200. Sampled CPU pressure peaked at 22.68% some and 0% full; memory full was 0% and I/O full peaked at 0.18%. Nonfinite HTTP rate/latency samples were retained as source evidence and excluded from numeric ranges.

### Recovery and limitations

There was an 833.7-second gap across monitoring, traffic and pressure recordings between 15:33:44 and 15:47:38. The cause was not established. After the gap, stale telemetry left the incident Ongoing until fresh healthy evidence arrived. The reported 1,047.0 seconds from fault recovery to incident recovery detection includes this gap and cannot be treated as application recovery latency. Three healthy observations resolved the incident 30.9 seconds after recovery detection. Missing/stale recovery behavior also passed deterministic tests.

All 15 baseline summaries retained the same hash. A read-only baseline preparation against the real one-hour Prometheus window rejected replacement with `Incident-like observations prevent replacing cpuMillicores baseline`. No baseline values, thresholds, windows, persistence settings or weights changed.

After resolution the local backend was restarted. The same resolved incident, five transitions, nine observations and ten rankings remained accessible. A fresh SSE connection returned all event types. The recorder stopped on the expected API disconnect during this restart. Browser access remains denied, so visual acceptance is pending. No manual RCA endpoint was invoked.
