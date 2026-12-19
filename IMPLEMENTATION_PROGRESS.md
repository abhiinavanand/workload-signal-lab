# Implementation progress

## Milestone 1 — verification

- FastAPI, PostgreSQL, Alembic, React, Tailwind CSS and shadcn-style button components are in place.
- Local context selection, read-only discovery, owner references, container requests and limits, readiness, restarts, warning events, and Kubernetes Metrics API samples are implemented.
- SelfSubjectAccessReview checks cover discovery list operations, with bounded concurrency and dashboard warnings for denied or unknown permissions.
- Dedicated kind context `kind-tracemesh-dev` has one Ready control-plane node. The original `kind-rca-research` context was left untouched.
- Independent namespace `ops-demo` contains Deployment `web`, Service `web`, and two ready nginx pods. API discovery returned both pods with their Deployment ownership, zero restarts, CPU request 50m / limit 200m and memory request 32Mi / limit 128Mi.
- Metrics Server v0.8.0 was installed in the dedicated cluster. At verification, kubectl top reported approximately 1m CPU per pod and 6Mi / 7Mi memory. API samples were 95987n / 7112Ki and 201571n / 7228Ki. Samples were taken at different times and CPU rounding differs.
- PostgreSQL migration completed and /ready returned ready. All 12 namespace-scoped preflight checks returned allowed. Discovery returned no permission warnings.
- Backend: 6 tests passed and Ruff passed. Frontend: 4 behavioural tests passed and production build passed.

## Remaining verification

The browser security gate denied access to the local dashboard, so visual inspection, browser console checks and manual browser interactions remain unverified. Component tests cover context selection, namespace filtering, workload details, permission warnings, missing metrics and disconnected state. The API and database were verified independently.

The local API and Vite server were started for verification. The dev cluster and database remain running. No anomaly detection, RCA or AI features have been added.

## Milestone 2A — live API verification complete

- Added persisted endpoint configuration, connectivity and mapped-series checks, workload-scoped range queries, rate/reset handling, freshness filtering, and explicit missing/error states.
- Added Settings configuration and historical workload charts with units, timestamps and time range selection. Kubernetes Metrics API remains the independent current-resource fallback.
- Added migration 002 and applied it to the local PostgreSQL database. Readiness returned ready and Alembic reported 002 (head).
- Existing kind-tracemesh-dev node remains Ready. Read-only API discovery returned web with 2 available replicas and Kubernetes Metrics API available.
- Backend: 10 tests passed and Ruff passed. Frontend: 6 tests passed, ESLint and production build passed.
- Browser access remains denied by saved browser policy. Rendering, console, network and responsive layout could not be visually verified.
- Approved Prometheus v3.5.0 deployment is running in namespace `observability-dev` on `kind-tracemesh-dev`. Target `kubelet-cadvisor` was up with no scrape error. CPU limit 500m, memory limit 512Mi, retention 6h / 512MB. Kube-state-metrics was unnecessary for the verified pod-label mapping.
- TraceMesh connected to the loopback port-forward at 9090. It discovered CPU and memory series, and mapped both `ops-demo/web` pods by namespace and pod ownership.
- Compared the final historical API sample to an instant Prometheus query at the identical timestamp. Both returned 0.004170834315482859 cores and 15,425,536 bytes. The API returned multiple historical points.
- Generated 20,000 bounded HTTP requests against the nginx Service. Five-minute CPU rate rose from approximately 0.0000342 to 0.0041682 cores during the run. Memory changed from 14,749,696 to 15,425,536 bytes. These are observations, not a performance benchmark.
- A nonexistent namespace returned no series. Evaluating the freshness filter 180 seconds in the future returned no data. Kubernetes Metrics API remained available and `kubectl top` returned live pod measurements.
- HTTP throughput, error rate and latency remained unavailable. The nginx example does not expose the supported request counters or duration histogram. No HTTP measurements were synthesized.
- Browser visual and console verification remains pending because the saved browser policy denied access.
- No commit or push was performed. Only the dedicated development cluster was modified.

Next, verify browser rendering when access is permitted. A future milestone can address topology discovery after explicit direction. Advanced RCA and remediation remain out of scope.

## Milestone 2B — implementation complete, live edge validation pending

- Verified context `kind-tracemesh-dev` before applying the Boutique and Jaeger manifests. The node initially had 8 allocatable CPUs and approximately 3.8 GiB allocatable memory. At that point existing requests used 1.25 CPU and 682 MiB.
- Applied the upstream Boutique v0.10.7 release in `boutique-dev`, excluding the load generator. Deployed frontend, checkout, cart, currency, email, payment, product catalog, recommendation, shipping, ad service, Redis and Jaeger. Initial readiness probes timed out and several pods restarted. Dev-only probes and CPU limits were relaxed. The ad, checkout, shipping, payment, email and recommendation deployments were subsequently scaled to zero to reduce pressure. Currency and cart probe-removal patches were submitted.
- Jaeger initially accepted OTLP gRPC and returned actual traces. A later collector-filter sidecar and bounded Jaeger memory configuration were applied, but the rollout did not finish. The local Docker VM and dev node became unresponsive during rollout. No changes were made to the research cluster.
- Added Jaeger configuration and health, bounded trace ingestion, NetworkX graph construction, UID-based identity verification, cycle-safe layout, deduplication, stale filtering, explicit unresolved peers, and React Flow topology and settings views.
- A live API sample returned 133 distinct recent traces, 8 nodes, 7 verified workload identities and 1 unresolved identity. **It returned zero edges.** No cross-service client/server edge was verified. Earlier samples returned 118 traces and zero edges. Exporter spans dominated the initial data. The query filters server spans and the applied collector configuration filters exporter spans.
- Controlled frontend requests were attempted. Responses included HTTP 500 and timeouts, so successful end-to-end application traffic remains unverified. The last Jaeger health check was unavailable during the stalled rollout.
- Existing nginx discovery still returned `web` with 2 available replicas during the last check. Kubernetes Metrics API and Prometheus returned unavailable during the host slowdown. Their deployments were left unchanged.
- Verification passed 15 backend tests, 8 frontend tests, Ruff, ESLint, frontend production build and migration 003. The build emitted a bundle-size warning. Browser access remains denied by saved policy, so visual verification is pending.

### Remaining work

Recover capacity and the dedicated dev node without disrupting the original research cluster. Confirm the Jaeger/collector rollout and a ready Boutique subset, then generate successful application requests and compare actual parent/child spans against graph edges. Recheck Prometheus and Kubernetes Metrics API health. The current evidence does not establish live dependency edge correctness. No anomaly detection, RCA, LLM or remediation work was started.

## Milestone 2B blocker recovery

- Dev node: 8 CPUs, 4,012,528 KiB allocatable memory. Docker VM: 4,108,828,672 bytes shared with the research node. Before scale-down, Kubernetes requested 3,034 MiB and allowed limits of 5,680 MiB. Docker reported approximately 1.8 GiB dev and 1.6 GiB research usage. Host has 8 GiB RAM. No OOMKilled events or last-state OOMKilled containers were reported. Probe failures, API TLS timeouts and controller restarts were observed.
- All Boutique application deployments were scaled to zero and their pods were requested to terminate, excluding Jaeger. The dedicated dev node was restarted after its lease stopped advancing. The research node was untouched.
- Prepared the three-service HTTP chain in `examples/http-chain`. Its combined requests are 75m CPU / 96 MiB, with limits 900m CPU / 768 MiB. Jaeger plus collector requests are 150m / 176 MiB and limits 800m / 640 MiB. Runtime dependencies were preloaded on the ARM64 dev node after in-pod pip installs stalled.
- Standalone real Jaeger verification succeeded with 10 HTTP requests and 10 complete traces. Trace `2040740753be9a82c0d75ae3d98b7825` contained Gateway server span `62a00cca680c5456`, Gateway client `7db29735a4fdab10`, Orders server `451581f69e614004`, Orders client `7d1f06ccf1adcce7`, and Payments server `b0d16f53abe2d256`. The parent chain matched the raw Jaeger response. The graph returned exactly two edges, each with 10 observations. These local processes have no Kubernetes resource attributes.
- The dedicated Kubernetes deployments were submitted and scheduled, but the node and API remained intermittently unresponsive. The three service readiness checks and UID-to-workload mapping could not yet be verified in-cluster. Jaeger health and Prometheus health were also intermittent. Existing nginx discovery returned two available replicas in the last successful check.
- Remaining acceptance work is to confirm the three pods are ready, generate traffic through the Kubernetes gateway, compare real Jaeger span UIDs and both edges with the TraceMesh API, and recheck Prometheus and Metrics API health after the node stabilizes. No anomaly detection or RCA was started.

### Final check

The scale-down and pod termination requests were accepted, but the API became unresponsive again before all terminations could be confirmed. The three trace-demo pods were created and scheduled, then entered container startup. A read-only preloaded dependency mount was applied after the initial pip startup stalled. The latest wait timed out. Jaeger, Prometheus and Kubernetes Metrics API health were unavailable during the last checks, and nginx discovery returned HTTP 502. Their deployments were preserved. The dedicated node restart briefly interrupted dev services; no research-node operation was performed.

The standalone test establishes real W3C propagation and correct edge extraction for the sampled HTTP chain. Kubernetes UID mapping, healthy in-cluster services, and sustained cluster health remain unverified. The observed resource allocations are configured budgets, not a measured minimum for Docker Desktop. Freeing VM capacity or using a larger dedicated VM is needed before retrying the live cluster check.

## Milestone 2B — live Kubernetes acceptance check

- Context explicitly checked as `kind-tracemesh-dev`. The node reported Ready, no MemoryPressure/DiskPressure/PIDPressure, and API `/readyz` passed at one check. This did not establish sustained health. The API server, controller manager and scheduler pods reported unready or error in a subsequent pod listing; Metrics Server was in CrashLoopBackOff (15 restarts). `kubectl top` reported Metrics API unavailable.
- Host has 8 GiB RAM and 8 CPUs. Docker reports 8 CPUs and 3.827 GiB VM memory shared by the dev and research nodes. One sample showed dev at 177.73% CPU / 1.715 GiB and research at 429.22% / 1.561 GiB. Dev cgroup pressure averages over 10 seconds were CPU some 64.37% / full 42.08%, I/O some 46.92% / full 15.04%, and memory some 11.20% / full 2.11%. Memory events showed 659 max events and zero OOM kills. These measurements indicate severe contention; they do not establish disk corruption or an OOM cause.
- Boutique deployments were scaled down for the minimal environment. Several old Boutique pods remained terminating or running despite desired replicas of zero, and reconciliation was inconsistent. Jaeger, Prometheus and nginx were preserved. The original research cluster was untouched.
- Gateway, Orders and Payments deployments each reported 1/1 ready, with zero restarts in the observed topology snapshot. A direct Jaeger query returned 17 complete gateway traces. One trace, `7a70ff62c4f931b2f020fb659dfc4089`, showed Gateway server `c6ef3aff407c3c91` → Gateway client `cc777514c5f5f298` → Orders server `77134d6dd9c9323e` → Orders client `6759c7100d022c97` → Payments server `9b2bcc95eb34f712`. All carried namespace `trace-demo` and pod UID attributes.
- TraceMesh returned exactly two edges, Gateway → Orders and Orders → Payments, each with 15 observations. Independently counting matching client/server parent pairs in the raw Jaeger response within each edge's first/last timestamps also gave 15. Pod UIDs mapped to Deployment UIDs through Kubernetes ownership. The later raw query contained 17 complete traces because it was a different snapshot. Other historical Boutique identities were present as isolated nodes; no extra edges were returned.
- Read-only TraceMesh discovery returned nginx Deployment `ops-demo/web` with two available replicas.
- Prometheus's `kubelet-cadvisor` target reported down with `context deadline exceeded` at `https://172.20.0.3:10250/metrics/cadvisor`. CPU and memory queries for `trace-demo` returned empty results. Kubernetes Metrics API was unavailable. Thus sustained monitoring and resource telemetry acceptance remain blocked despite successful trace/edge mapping. Repeated cluster restarts were avoided.
- Verification passed: 15 backend tests, Ruff, 8 frontend tests, ESLint and frontend production build. The build warned about a JavaScript chunk over 500 kB. Browser visual verification remains pending due to the previous access denial.
- Next action is to free Docker VM capacity or move the dedicated dev workload to a larger host/VM, then repeat readiness, scrape, Metrics API and discovery checks over multiple scrape intervals. No minimum VM size was established by measurement. If the dev node still fails after capacity is available, preserve its manifests/configuration and request approval to recreate only `kind-tracemesh-dev`. Milestone 2B acceptance remains open until stable monitoring is verified. No RCA work, commit or push was performed.

## Milestone 3 — statistical anomaly detection

- Read the original research harness `anomalyDetector.js` and `baselineManager.js` without modifying the research repository. Ported metric directions, standard-deviation floors, meaningful deltas, sample statistics, Z-score severity and categorical lifecycle evidence.
- Added per-context, workload UID and metric baseline summaries in PostgreSQL migration 004. Capture requires explicit healthy-window confirmation, rejects current strong lifecycle failures and rejects anomalous samples against existing baselines. Summaries remain frozen between captures.
- Added read-only anomaly evidence and explicit baseline capture API endpoints, plus workload-detail indicators and baseline comparisons. Missing, stale and insufficient observations remain distinct. Numeric alerts require consecutive timestamped observations of the same metric.
- Live integration uses existing Prometheus CPU, memory and supported HTTP history. CPU throttling, restart and availability statistical rules are available to the detector, but their historical collection is not wired into the current live source. Kubernetes current failure reasons and recent termination reasons provide immediate evidence.
- Verification uses deterministic offline fixtures for normal behavior, CPU and memory spikes, latency and error increases, throughput drops, missing/stale data, persistence and lifecycle signals. Migration 004 applied to local PostgreSQL and a transactional summary roundtrip succeeded with rollback.
- No live anomaly validation is claimed. Milestone 2B Kubernetes acceptance remains pending due to the previously recorded monitoring instability. No cluster recovery, topology changes, RCA, agents or self-healing work was performed.
- Persistence uses distinct Prometheus scrape timestamps, so repeated query evaluations cannot inflate the streak.

## Milestone 4 — topology-aware RCA

- Reviewed the research engine, anomaly detector, dependency graph, evaluator, experiment configuration and methodology in the separate Kubernetes-RCA checkout at `7ea7e26`. Read the saved Kubernetes trial files without modifying them.
- Implemented all five scoring variants, verified-edge filtering, cycle-safe upstream/downstream traversal, evidence paths, starvation discounts, deterministic tie-breaking, multiple suspected causes and abstention. The default is anomaly + propagation. Live scoring requires fresh verified edges and captured baselines.
- Added read-only on-demand investigation endpoints and a dashboard page with algorithm selection, candidate evidence, metric charts, Kubernetes events and highlighted paths. Snapshots are bounded and expire in memory. No background incident management, fault injection, LLM or healing was added.
- Offline replay used 36 complete saved trials, including 30 fault trials and 6 controls. Python scores and ordering matched the original JavaScript engine across all five variants with zero comparison mismatches. The replay uses the original research topology and fallback behavior, not live TraceMesh evidence.
- Fault-only replay results, in Top-1 / Top-3 / MRR order, were anomaly-only 83.3% / 100% / 0.9000, anomaly + propagation 86.7% / 100% / 0.9333, anomaly + temporal 73.3% / 100% / 0.8444, combined 76.7% / 100% / 0.8833, and evidence-aware 76.7% / 100% / 0.8556. These are dataset-specific results, with shared infrastructure and limited trials.
- 53 backend tests and Ruff passed. 12 frontend tests, ESLint and production build passed. The build retains a chunk-size warning. PostgreSQL connectivity passed with migration 004 at head. The local database contained zero baseline summaries at the check.
- Live RCA integration was not validated. Milestone 2B Kubernetes acceptance remains pending due to the previously documented infrastructure contention. Both clusters and the research checkout and results were left untouched.

## Integration and frontend stabilization

- Reproduced the Overview failure. Cluster-wide discovery attempted `list_deployment` and other namespaced client methods without the required `_for_all_namespaces` suffix. Namespace-scoped discovery worked. Corrected method selection and added a regression test. The updated API returned 22 workloads, 21 pods and available Metrics API data in the dev context.
- Docker daemon was reachable. The backend used the dedicated dev kubeconfig and `kind-tracemesh-dev`; the host's default context pointed elsewhere. TLS verification was enabled. The CA expires in 2036 and the client certificate in 2027. Dev API readiness, node readiness and read-only pod-list permission passed. Earlier resource contention was documented previously; current samples did not establish a need for manual recovery.
- Separated Kubernetes authentication, permission, TLS, timeout and connection errors. Kubernetes client retries are bounded. Added independent integration probes, actionable diagnostics, retry controls and last-success timestamps.
- Inspected raw Jaeger traces. Idle application services had no recent traces, while `jaeger-all-in-one` exporter traffic dominated the trace sample. A normal gateway request produced a complete trace with pod UID attributes and parent-linked client/server spans. The updated topology API returned Gateway → Orders and Orders → Payments, three observations each. The default view excludes known observability infrastructure and offers an explicit inclusion toggle.
- The topology canvas now uses a compact layout, fits observed paths, styles controls and supports a viewport-filling view. Isolated services remain inspectable. Dashboard styling, loading, stale-data and disconnected states were tightened.
- Direct API checks covered overview/workloads, workload history and anomaly evidence, topology, RCA and settings integrations. Prometheus CPU and memory were available; HTTP series were unavailable. RCA returned insufficient baseline data, as the local baseline table was empty.
- Backend: 57 tests passed. Frontend: 15 tests passed. Ruff, ESLint and production build passed. The build retains a chunk-size warning. The research replay still matched JavaScript scores and ordering with zero mismatches.
- Browser access was denied by the saved browser security policy. Visual layout, browser console and browser network verification remain pending. Allow the local dashboard origin in the browser permission settings if visual verification is desired. No cluster or research-repository changes, commits or pushes were made.

## Milestone 4 live validation attempt

- Stopped before generating traffic or injecting faults. The Docker VM exposed 8 CPUs and 3.827 GiB memory and is shared with the research node. Pre-test `docker stats` showed dev at 354.33% CPU and research at 435.40% CPU. Dev cgroup CPU pressure averaged 42.49% some / 21.68% full over 10 seconds. Memory showed no OOM kills and host disk had 89 GiB free.
- The dev Kubernetes API readiness check returned `ok`, the single node was Ready and the Gateway, Orders and Payments pods were each 1/1 Running with zero restarts. Read-only checks only. No traffic or fault operations were performed.
- Severe CPU contention met the requested stop condition. Prometheus and Jaeger were reachable in the preceding stabilization pass but were not re-probed after contention was observed. No healthy baseline, new live anomaly, fault trial or RCA accuracy result was produced.
- See LIVE_VALIDATION.md for the observations and required manual action. Resume only when more CPU headroom is available. The original research cluster was left unchanged. No commit or push.

## Fresh-cluster validation preparation

- Read-only Docker inspection found severe CPU pressure in the shared VM. The latest dev cgroup sample showed 67.05% CPU some and 35.63% full over 10 seconds. See [TEST_CLUSTER_REPORT.md](TEST_CLUSTER_REPORT.md).
- Requested approval to temporarily stop only the dev container. No cluster was created or modified, and no traffic, fault experiments or live RCA evaluations were performed.
- Prepared an independent instrumented demo application, test-only telemetry manifests, scoped Chaos Mesh manifests and installation/recovery instructions. YAML and Python syntax parsed offline. Live admission and runtime compatibility remain unverified.
- [LIVE_VALIDATION.md](LIVE_VALIDATION.md) records unavailable evaluation metrics and the stop condition. Existing test results and research parity results remain historical until a fresh full run is safe.

## Fresh-cluster healthy validation

- With approval stopped the dev and research node containers, preserving their volumes. No active Jobs, CronJobs or chaos CRDs were identified before stopping. Both remain stopped. Restoration commands are in [TEST_CLUSTER_REPORT.md](TEST_CLUSTER_REPORT.md).
- Created single-node `kind-tracemesh-test` and deployed the independent three-service application, Metrics Server, Prometheus and Jaeger. The test context is selected in TraceMesh.
- Verified three workload UID mappings, two trace-derived edges and all three application scrape targets plus cAdvisor up. Fifteen history points matched direct Prometheus queries. Ten sampled Gateway traces contained all three services.
- Completed 341 bounded requests with low pressure. Captured five sufficient metric baselines per workload from real telemetry. All three reported healthy and RCA returned no anomalies. See [LIVE_VALIDATION.md](LIVE_VALIDATION.md).
- 57 backend and 15 frontend tests passed, as did Ruff, ESLint, build, PostgreSQL migration checks and research parity with zero mismatches. Browser verification remains pending. No Chaos Mesh installation or fault injection occurred. Separate installation approval was requested.

## Chaos Mesh installation

- With approval installed Chaos Mesh 2.8.10 exclusively in kind-tracemesh-test. The single controller and privileged daemon are Ready. Namespace filtering and mTLS remain enabled.
- Verified app and telemetry health, 15 sufficient baselines and RCA no_anomalies. All six fault manifests passed server-side dry-run. No fault resources were created.
- Prepared a 120-second, one-worker, 50% CPU StressChaos trial for one Payments pod. Separate execution approval requested. See [live validation](LIVE_VALIDATION.md).

## Approved CPU trial

- Completed one actual Payments CPU stress injection. The first setup attempt failed namespace selection before injection; read-only namespace RBAC was added to the test controller and cleanup completed.
- Observed CPU near the 250m limit and throttling. Persistent detection occurred 111.6 seconds after Apply. All five algorithms ranked Payments first on the identical snapshot.
- All 496 requests succeeded. The first healthy RCA snapshot arrived 258.9 seconds after deletion confirmation. Stored baselines remained unchanged and the read-only contamination guard rejected the incident window.
- No other faults were executed. See [live validation](LIVE_VALIDATION.md) and [raw evidence](test-results/cpu-trial-live/).

## Milestone 5 · Automated monitoring and incidents

- Added a PostgreSQL-coordinated FastAPI worker, start/pause/resume controls, bounded collection, persisted cycle summaries and incident lifecycle history.
- Reused the existing detector and RCA ranking modules. Correlation uses workload UIDs and verified trace edges. Recovery requires distinct fresh healthy observations and preserves missing telemetry as unknown.
- Added SSE updates with polling fallback, monitoring settings, incident list and detail views, workload evidence and topology highlighting.
- Verified four healthy live cycles on kind-tracemesh-test with 15 sufficient baselines and no incidents. Monitoring resumed after a local backend restart. Browser access was declined, so visual acceptance remains pending.
- Backend tests passed 71 with the disposable PostgreSQL integration test enabled. Frontend tests passed 19. Ruff, ESLint and the production build passed. Research parity reported zero mismatches across 36 trials. Migration upgrade/downgrade checks passed on a disposable database and the local database is at revision 006.
- Separate CPU trial approval requested. Live incident creation and recovery remain pending. No fault was injected, and no commit or push was made.

See [incident management](INCIDENT_MANAGEMENT.md), [API](API_MONITORING.md), [migrations](DATABASE_MIGRATIONS.md) and [live validation](LIVE_VALIDATION.md).

## Milestone 5 · Approved CPU acceptance

- Ran the single approved Payments CPU trial on kind-tracemesh-test. Automatic detection created one incident and ranked Payments first after 127.8 seconds, compared with 111.6 seconds in the earlier trial.
- Verified SSE updates, persisted evidence and rankings, stale-data protection, three-observation recovery, baseline hash preservation and incident history after backend restart.
- A recording gap of 833.7 seconds limits recovery-latency interpretation. Browser verification remains pending.
- Docker Desktop startup briefly restarted the original containers. Both were stopped again before injection and remain preserved. No other faults, commits or pushes occurred.
- See [live validation](LIVE_VALIDATION.md) and [raw evidence](test-results/m5-cpu-acceptance/).

## Milestone 6 · Guided onboarding

- Added the ten-step setup wizard, telemetry and capability readiness, baseline inspection and capture decision records. Refined navigation, responsive layout and status presentation.
- Added a disabled-by-default development lab with server-validated, bounded CPU/memory manifest previews only. No write credentials or injection endpoints were added. Existing RCA algorithms remain unchanged.
- Added durable cycle start/end records and recorder timing evidence. The historical 833.7-second gap remains unattributed because the prior evidence cannot distinguish recorder interruption from monitoring interruption.
- Read-only verification on kind-tracemesh-test found Gateway, Orders and Payments, Metrics Server and reachable Prometheus/Jaeger. CPU, memory and throughput were fresh for all three; latency and error rate were unavailable. All 15 stored baselines were sufficient. The queried 20 fresh traces yielded zero verified workload identities or edges, so topology-aware coverage was limited. See [readiness evidence](test-results/m6-readiness-final.json).
- Exercised configuration, monitoring start/pause, a completed cycle, existing incident history, lab preview and SSE reconnection against a disposable database copy. No live baseline was recaptured or fault injected. Migration 007 upgrade/downgrade/upgrade was tested on the copy; the shared database was left unchanged.
- Backend: 77 tests passed with disposable PostgreSQL integration enabled. Frontend: 22 passed. Ruff, ESLint, production frontend build and backend wheel build passed. Research replay: 36 complete trials, zero JS mismatches. The frontend build reports a 624 kB JavaScript chunk warning.
- Browser access was denied. Visual acceptance remains pending. Original cluster containers remained stopped and preserved. No cluster changes, commits or pushes were made.

See [onboarding architecture](ONBOARDING.md) and [live API evidence](test-results/m6-live-onboarding.json).

## Milestone 8 · Independent application validation

- Evaluated Bookinfo and selected a limited OpenTelemetry Demo deployment to avoid installing an Istio mesh. Deployed four upstream workloads in independent-demo with a bounded collector sidecar. Existing clusters and observability services were preserved.
- Verified four workload UID mappings, four directed edges against 33 sampled traces, and 11 matching historical Prometheus values. All four workloads had CPU and memory baselines. Frontend also had HTTP baselines. Downstream gRPC HTTP metrics remain unavailable.
- Bounded traffic recorded 257 successes and two rollout-time 503 responses. Monitoring recorded 16 completed cycles in total and no incidents. Monitoring was paused after traffic stopped.
- Removed the hardcoded preview-lab namespace and context in favor of explicit, disabled-by-default configuration. Core detection and ranking algorithms remain unchanged.
- All 87 backend tests and 22 frontend tests passed. Ruff, ESLint, production builds, disposable migration round-trip and research parity passed. Research parity reported zero mismatches across 36 trials.
- Browser access was declined. Visual acceptance remains pending. Two fault proposals passed server dry-run only and require separate approval. No faults, commits or pushes were performed.

See [independent validation](INDEPENDENT_APP_VALIDATION.md) and [Milestone 7 partial report](test-results/m7/PARTIAL_REPORT.md).

## Milestone 9 · Performance and reliability

- Profiled live read-only collection on kind-tracemesh-test. Batched Prometheus queries reduced calls from 31 to 12 for four workloads. All 545 compared values matched. Single-run collection wall time was 1.253 s before and 0.485 s after.
- Added bounded incremental trace and inventory caching, freshness reporting, outage backoff, cooperative cycle budgets and interval-aware scheduling. Incident history is retained when old cycle records are pruned.
- Added experimental balanced and fast profiles with separate baseline storage. Conservative remains the default. Supplemental CPU throttling, limit ratios, Kubernetes lifecycle and standard gRPC evidence are available without changing RCA scoring.
- Verified three persisted healthy cycles and three scheduled worker cycles on a disposable database. Start intervals were 14.991 and 15.004 seconds for a 15-second setting. Three workloads were healthy and one was unknown due to missing previously baselined HTTP data. No new fault was injected.
- Replayed 3,400 recorded algorithm rankings without mismatches. Original research parity remained at zero mismatches over 36 complete trials. Offline persistence sensitivity does not validate shorter rate windows.
- Backend 97 tests and frontend 23 tests passed. Lint, production builds and migration round-trip passed. Browser visual verification remains pending after the earlier denial.
- Original clusters remained stopped and preserved. No commits or pushes were made.

See [performance report](PERFORMANCE_REPORT.md), [monitoring configuration](MONITORING_CONFIGURATION.md) and [raw evidence](test-results/m9/).

## Milestone 10 — Production readiness

Implemented local authentication and backend RBAC, secure session and CSRF controls, read-only Kubernetes RBAC documentation, integration origin and credential restrictions, notification delivery, retention, audit logging, health checks and dashboard settings. Production startup validates security configuration. Existing RCA scoring and conservative detection defaults remain unchanged.

Verification passed with 112 backend tests, 26 frontend tests, Ruff, ESLint, the frontend production build and backend wheel build. PostgreSQL migration round-trip and disposable backup/restore passed. A process restart preserved the session and reacquired the monitoring leader lock while monitoring was paused. Mock notification channels passed. Dependency audits reported no known vulnerabilities for the checked environment. Research parity had zero mismatches across 36 complete trials.

A bounded kind-tracemesh-test cycle discovered gateway, orders and payments with healthy integration probes. All 12 permission checks were allowed for the test credentials. Metric agreement had 517 comparisons and zero mismatches. Topology was incomplete and none of the 11 copied baseline rows matched the three current workload UIDs. The reported no_anomalies status does not establish numeric baseline readiness.

Browser access was denied, so visual acceptance remains pending. Production RBAC has not been applied or verified with the intended production service account. TLS, network controls, external notification delivery and a deployment-specific security review remain release gates. Both original cluster containers remained stopped and preserved. No faults, public deployments, commits or pushes were performed. See [Production readiness](PRODUCTION_READINESS.md) for details.

## Milestone 11 — Packaging and release preparation

Prepared versioned multi-stage non-root images, a same-origin Compose installation, a read-only Helm chart, CI and a manually authorized release workflow. Added deployment, cloud, security and release documentation, plus an optional independent demo configuration. Existing detection and RCA weights remain unchanged.

Isolated Compose and kind-tracemesh-test Helm installs exercised setup, discovery, integration health and baseline initialization. Helm upgrade, rollback, reinstall and PVC retention passed. The scoped service account was denied Secret reads, pod exec, workload updates and other-namespace lists. Regression results were 117 backend and 31 frontend tests, passing lint and builds, PostgreSQL migration round-trip and 36-trial research replay with zero JavaScript mismatches.

Browser access was denied. HTTPS, target-environment production RBAC, external notification delivery and fresh healthy baselines remain acceptance gates. Container scanning and historical artifact review are documented in [Installation validation](INSTALLATION_VALIDATION.md). No faults, commits, pushes, tags or publication were performed.
