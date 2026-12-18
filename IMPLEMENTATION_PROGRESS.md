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
