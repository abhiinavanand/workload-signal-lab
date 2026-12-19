# TraceMesh

Read-only Kubernetes discovery and resource monitoring foundation. The first milestone covers local kubeconfig contexts, workload ownership, pod status, warning events and Kubernetes Metrics API observations.

## Compose

Install Docker Compose and set KUBE_CONFIG_FILE to an absolute kubeconfig path. The file must reference certificates accessible inside the API container. Exec-based authentication plugins must also be installed in that container. A localhost cluster endpoint may be unreachable from Docker.

```sh
cp .env.example .env
# Generate SESSION_SECRET and BOOTSTRAP_TOKEN independently with openssl rand -hex 32.
# Set KUBE_CONFIG_FILE in .env to your kubeconfig path
docker compose up --build
```

Open http://127.0.0.1:5173, create the first administrator using the bootstrap token, and select a context in Settings. Remove the bootstrap token and restart the API after setup. Services bind to loopback. The database password is for local development only.

## Local development

Copy .env.example to .env in the project directory, generate SESSION_SECRET and BOOTSTRAP_TOKEN independently, then export the file variables in the API shell with `set -a; source .env; set +a` before starting. Use COOKIE_SECURE=false only for loopback HTTP.

Use Python 3.12, Node 22+, PostgreSQL 16 and a trusted kubeconfig. Start the database with `docker compose up -d db`, or configure DATABASE_URL for an existing database.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e './backend[dev]'
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal from the project directory

```sh
cd frontend
npm ci
npm run dev
```

The Vite server proxies /api to the local backend. Interactive API documentation is disabled. To use a different database, export DATABASE_URL before running migrations and the API. See [API monitoring](API_MONITORING.md) for endpoint contracts.

## Verification

```sh
cd backend
../.venv/bin/pytest -q
../.venv/bin/ruff check .
cd ../frontend
npm run build
```

## Access and limitations

The server uses the selected local kubeconfig. Grant only get/list access to the relevant resources in core, apps and batch API groups. Metrics require list access to metrics.k8s.io pods. Cluster-wide discovery needs cluster-wide list permissions. Denied resource lists appear as partial discovery warnings. Namespace selection filters namespaced queries and is not a security boundary.

No workload changes are performed. The API has no user authentication and must remain private. Do not expose it to untrusted networks. Kubernetes event messages may contain sensitive operational details. Only use trusted kubeconfig files, particularly when they use exec credential plugins.

Metrics are current pod/container samples from metrics.k8s.io. Missing samples are displayed as unavailable. Prometheus, tracing, topology, RCA, incident processing and SSE are outside this milestone. In-cluster service-account authentication is available when the API runs in a pod. Remote credential upload is not implemented.

## Dedicated development verification

The independent example is in `examples/web-demo.yaml`. It runs unmodified nginx with two replicas and a Service. Use a dedicated kubeconfig to keep the research context unchanged.

```sh
mkdir -p .local
kind create cluster --name tracemesh-dev --kubeconfig "$PWD/.local/dev-kubeconfig"
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply -f examples/web-demo.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev rollout status deployment/web -n ops-demo
```

For an existing dev cluster, skip creation. Install Kubernetes Metrics Server only if needed and authorized. The verified kind setup used Metrics Server v0.8.0 and the `--kubelet-insecure-tls` argument for local kind kubelet certificates. This disables kubelet certificate verification and must remain confined to the disposable dev cluster. Prefer valid kubelet certificates elsewhere.

Start PostgreSQL on host port 55432 with `docker compose up -d db`. Run the local development commands above with `KUBECONFIG="$PWD/.local/dev-kubeconfig"` exported from the project root before changing into `backend`. Select kind-tracemesh-dev in Settings. Check actual measurements with

```sh
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev top pods -n ops-demo
```

The permission panel uses SelfSubjectAccessReview for the list operations used by discovery. Unknown means the review could not be completed. A namespace selection scopes namespaced checks and queries; cluster-scoped namespace and node lists still require separate permissions.

The private demo GitHub repository is `abhiinavanand/ops-lens-demo`. No commits or pushes have been made. The existing local directory retains its original name.

## Milestone 2A — Prometheus

In Settings, enter the origin of an existing Prometheus server, then validate and save. The API connects from the backend host or container. Configure `PROMETHEUS_ALLOWED_HOSTS` as a comma-separated administrator-controlled list of permitted hostnames. Defaults are localhost, 127.0.0.1 and host.docker.internal. Only HTTP(S) origins without credentials, paths or query strings are accepted. Redirects are disabled. For Compose, localhost refers to the API container.

Open a workload to view CPU, memory, request throughput, 5xx error ratio and mean request latency over 15 minutes, 1 hour, 6 hours or 24 hours. Historical values are queried from Prometheus on demand. PostgreSQL stores only the endpoint configuration. Current Kubernetes Metrics API samples remain available independently.

Supported series use `namespace` and `pod` labels matching live Kubernetes pod ownership. Resource series are `container_cpu_usage_seconds_total` and `container_memory_working_set_bytes` with a `container` label. HTTP series are `http_requests_total` with an optional `status` label, and `http_request_duration_seconds_sum` / `_count`. Error ratios require status labels and nonzero traffic. Latency requires a nonzero count. Other label conventions require scrape relabeling. Historical queries cover currently discovered pods; deleted pods are not included. Counter rates use a five-minute window and handle resets through Prometheus `rate`. Samples older than 120 seconds at evaluation are excluded. Missing and nonfinite values remain unavailable.

### Dedicated development setup

`examples/prometheus-dev.yaml` provides a development-only Prometheus with kubelet cAdvisor scraping and an ephemeral TSDB. It requires a cluster administrator to approve its deployment and cluster-scoped read permissions. It disables kubelet certificate verification for kind and must never be used as a production configuration. It does not provide HTTP application instrumentation. For a fresh approved deployment in the dedicated cluster, use

```sh
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply -f examples/prometheus-dev.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev -n observability-dev rollout status deployment/prometheus
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev -n observability-dev port-forward svc/prometheus 9090:9090
```

For a locally running backend, configure `http://127.0.0.1:9090`. A containerized backend needs a reachable address and an allowlisted host. Check the Prometheus query API directly for `container_memory_working_set_bytes{namespace="ops-demo"}` and `rate(container_cpu_usage_seconds_total{namespace="ops-demo"}[5m])`. nginx in the example does not expose HTTP metrics, so HTTP charts may be empty.

Run `alembic upgrade head` after updating the backend. Tests run with `pytest`, `ruff check .`, `npm test` and `npm run build` as described above.

### Verified development instance

Prometheus is deployed in `kind-tracemesh-dev` under `observability-dev`. Its `kubelet-cadvisor` target was up and both resource series were verified against the TraceMesh API at the same timestamp. The running local port-forward uses 127.0.0.1:9090. Restart the port-forward with the command above if it stops.

The nginx demo has no HTTP metric instrumentation. To populate HTTP charts, scrape application metrics with `namespace` and `pod` labels, `http_requests_total` with a `status` label, and `http_request_duration_seconds_sum` and `_count` in seconds. The dev manifest currently scrapes only cAdvisor. See IMPLEMENTATION_PROGRESS.md for measured results and limitations.

## Milestone 2B — tracing and topology

Configure a Jaeger Query API origin in Settings. The backend uses the same administrator-controlled hostname allowlist as Prometheus. The topology page queries up to 20 traces per service for the last 15 minutes, capped at 50 services. It maps Kubernetes workloads only when the trace carries a matching live pod UID and, when supplied, namespace. Matching service names alone are insufficient.

Client/server parent-child spans provide directed edges. An unpaired client with an explicit peer attribute can produce an unresolved external/peer edge with weaker, labelled evidence. Missing parents and stale spans are excluded. Counts represent sampled observations, and latency represents observed span duration. The graph is incomplete whenever tracing or identity coverage is incomplete. Kubernetes and Prometheus monitoring operate independently.

### Boutique development setup

The dev example uses the upstream Online Boutique release manifest and supported `ENABLE_TRACING`, `COLLECTOR_SERVICE_ADDR` and `OTEL_SERVICE_NAME` settings. The preparation script adds Kubernetes identity attributes through the downward API. It omits the load generator and uses ClusterIP services. The Jaeger example includes an OpenTelemetry Collector filter for exporter self-spans. Both are development-only, with bounded resources and in-memory trace storage.

With a healthy dedicated cluster and adequate capacity, obtain the upstream release and render it as follows from the project root

```sh
git clone --depth 1 https://github.com/GoogleCloudPlatform/microservices-demo.git .local/online-boutique
.venv/bin/python examples/prepare-boutique.py .local/online-boutique/release/kubernetes-manifests.yaml > .local/boutique-dev.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply -f examples/jaeger-dev.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply -f .local/boutique-dev.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev -n boutique-dev port-forward svc/jaeger 16686:16686
```

The local checkout used commit `fd0795a`. Use the matching upstream revision for reproducibility. Configure `http://127.0.0.1:16686` for a local backend. Where port-forward streams fail, `examples/jaeger-service-proxy.py` is a loopback-only development bridge exposing read-only Jaeger query routes via the dedicated Kubernetes service proxy. Run it from the project root and configure port 16687. It uses the selected dev kubeconfig, which must have service proxy permission.

The local host also runs the original research cluster. The Boutique rollout exceeded practical local capacity and remains incomplete. See IMPLEMENTATION_PROGRESS.md before retrying. Do not restart or alter the research cluster to recover the dev cluster without separate approval.

### Lightweight tracing verification

The independent HTTP chain in `examples/http-chain` uses Flask and standard OpenTelemetry Flask/Requests instrumentation with W3C Trace Context. Its application calls are Gateway → Orders → Payments. TraceMesh has no special middleware in these services.

For a normal kind setup, build `trace-demo-http:dev` from the Dockerfile, load it into the dedicated kind cluster, and adapt the deployment image and command to use the built image. The current generated development manifests instead use `python:3.12-slim` and install requirements at startup. If the node cannot reach PyPI, `render.py --preloaded` mounts a read-only, node-local dependency directory at `/var/local/trace-demo/deps`. This mode is specific to the prepared ARM64 dev node and requires administrator setup. Do not use hostPath in production.

```sh
.venv/bin/python examples/http-chain/render.py > examples/http-chain/deployment.yaml
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev -n trace-demo create configmap http-chain --from-file=examples/http-chain/app.py --from-file=examples/http-chain/requirements.txt --dry-run=client -o yaml | kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply --validate=false -f -
kubectl --kubeconfig .local/dev-kubeconfig --context kind-tracemesh-dev apply --validate=false -f examples/http-chain/deployment.yaml
```

Create the namespace first if needed. The preloaded variant used for this host is `deployment-preloaded.yaml`. Build ARM64 CPython 3.12 compatible wheels with `pip download --only-binary=:all: --platform manylinux_2_28_aarch64 --platform manylinux2014_aarch64 --python-version 312 --implementation cp --abi cp312`, unpack them into the node directory above, and apply the preloaded manifest. This requires access to the dedicated kind node container.

For a standalone propagation check, install the chain requirements in `.local/chain-venv`, obtain the official Jaeger 1.68.0 Darwin ARM64 binary under `.local/jaeger-1.68.0-darwin-arm64`, and run `.venv/bin/python examples/http-chain/verify-local.py`. This starts and stops local processes, queries real Jaeger traces and prints span parent IDs and discovered edges. Local processes have no Kubernetes identities, so this check cannot validate workload mapping.

## Milestone 3 — statistical anomaly detection

Workload details compare fresh Prometheus observations against explicitly captured, workload-specific healthy baselines. Kubernetes lifecycle failures can alert immediately, even without a numeric baseline. Missing telemetry, stale samples and insufficient baselines are displayed separately.

The statistical rules are ported from the research harness's `anomalyDetector.js` and `baselineManager.js`. They use sample standard deviation, metric-specific standard-deviation floors and meaningful deltas, directional Z-scores, and bounded severity. Throughput detects changes in both directions. Numeric alerts require consecutive distinct timestamped observations of the same metric. No default baseline is substituted for missing data.

### Baselines and evidence

Open a workload and confirm that the entire preceding hour was healthy before selecting **Capture healthy baseline**. This explicitly saves statistical summaries in PostgreSQL, scoped by cluster context, workload UID and metric. Raw Prometheus samples are never stored. Captures with current strong lifecycle failures or observations anomalous against an existing baseline are rejected. Initial capture relies on the operator's healthy-window attestation. Missing or insufficient metrics are not saved. Baselines remain frozen between explicit captures.

- `GET /workloads/{uid}/anomalies?namespace=...` returns metric evidence, units, baseline, Z-score, severity, streak, timestamps and lifecycle signals.
- `POST /workloads/{uid}/baselines?namespace=...` accepts `{"healthy_window_confirmed":true,"range_seconds":3600}`. Supported windows are 900, 3600, 21600 and 86400 seconds.
- Configure `ANOMALY_Z_THRESHOLD`, `ANOMALY_MIN_SAMPLES`, `ANOMALY_CONSECUTIVE`, `ANOMALY_MAX_AGE` and `ANOMALY_MAX_GAP` on the backend. Optional JSON objects `ANOMALY_FLOORS` and `ANOMALY_DELTAS` override per-metric defaults in research units.

Prometheus supplies CPU, memory and, when instrumented, HTTP metrics. CPU throttling, restart counts and availability have statistical rules but no historical baseline source in the current live integration. Current Kubernetes failure reasons provide immediate categorical evidence. Persistence uses distinct Prometheus scrape timestamps, deduplicating repeated range evaluations. Source queries apply their existing freshness filters. HTTP metrics require supported request counters and duration histograms.

Run `alembic upgrade head` before starting the updated API. Milestone 3's deterministic tests and database smoke test are offline verification. Live Kubernetes monitoring and Milestone 2B acceptance remain pending until infrastructure is stable. No RCA ranking, agents or remediation are implemented.

## Milestone 4 — topology-aware RCA

Open **RCA** and run an investigation. Choose a namespace or leave it blank for cluster scope. All methods use the same 15-minute window. The default is Anomaly + Propagation (`anomaly_topology`), selected from the saved research experiment. Its performance is specific to that dataset.

Available methods are anomaly-only, anomaly + propagation, anomaly + temporal, combined topology-aware, and evidence-aware topology ranking. The combined score is `0.5 A + 0.3 P + 0.2 T`. The two ablations use weights `(0.625, 0.375, 0)` and `(0.7143, 0, 0.2857)`. Scores are bounded heuristics and are not probabilities.

Caller → callee edges come from fresh paired client/server spans with verified Kubernetes workload identities. A downstream candidate receives propagation credit from anomalous upstream callers. Temporal scoring favors earlier onset within the observed anomalous set. The evidence-aware variant discounts throughput-only starvation (0.12 with an active upstream cause, otherwise 0.4) and dependency-explained symptoms (0.72). It checks onset consistency with the research tolerances of 0.5, 1 and 1.5 seconds. Ties sort by score, anomaly score, propagation score, fewer transitive dependencies, then stable workload UID. Observed paths are hypotheses and do not establish causation.

Without verified edges the investigation falls back to anomaly-only ranking. Missing baselines, stale evidence and passive starvation can produce abstention. Intrinsic resource or lifecycle evidence supports a suspected cause; local symptoms alone require corroborating upstream propagation. Separate anomalous components and independently supported intrinsic failures can yield multiple suspected causes.

### Investigation API

- `GET /rca/algorithms` lists methods and weights.
- `POST /rca/investigations` accepts `{"namespace":"demo","algorithm":"anomaly_topology"}`. Omit the namespace or use null for cluster scope.
- `GET /rca/investigations/{id}/candidates` returns the snapshot ranking.
- `GET /rca/investigations/{id}/candidates/{uid}` returns evidence, metric points, events and paths.

Runs perform read-only queries. Up to 30 workloads are sampled per investigation, prioritizing the requested namespace. Coverage and limits are reported. Snapshots are process-local, bounded to 20, and expire after 10 minutes. There is no background incident management or remediation.

### Offline research replay

With a separate read-only checkout of Kubernetes-RCA and its Node dependencies installed, run from this project

```sh
.venv/bin/python tools/replay_rca.py /path/to/Kubernetes-RCA --compare-js
```

The adapter reads saved frames, baseline summaries and the research topology. Ground-truth labels are used only for evaluation. It compares Python scores and ordering against the original JavaScript engine and reports fault-only Top-1, Top-3 and MRR. Research compatibility uses the original fallback baselines and includes healthy candidates in rankings. Live analysis uses captured baselines, fresh verified edges, persistence and stricter abstention. Offline results therefore do not establish live performance.

Live Kubernetes acceptance remains pending. No fault injection is required to run an investigation.

## Fresh-cluster validation

The [dedicated test setup](examples/demo-app/README.md) is running on `kind-tracemesh-test`. See [TEST_CLUSTER_REPORT.md](TEST_CLUSTER_REPORT.md) for connection and restoration details and [LIVE_VALIDATION.md](LIVE_VALIDATION.md) for verified telemetry and healthy baselines. [External fault experiments](examples/chaos/README.md) are prepared. Chaos Mesh is installed in the test cluster; fault execution requires separate approval.

## Milestone 5 · Continuous monitoring

TraceMesh can automatically collect read-only observations, detect persistent anomalies, rank probable causes and maintain incident history. Monitoring starts paused. Select the intended cluster and namespaces in Settings, establish healthy baselines, then start monitoring from Overview. The Incidents page provides evidence and lifecycle history. The manual RCA page remains available.

Run database migrations before starting the updated backend. Monitoring requires PostgreSQL and uses its advisory locks for worker coordination. Select a limited namespace scope for local testing. No fault injection or remediation is performed by TraceMesh.

See [Incident management](INCIDENT_MANAGEMENT.md), [Monitoring API](API_MONITORING.md) and [Database migrations](DATABASE_MIGRATIONS.md). Live acceptance status is recorded in [LIVE_VALIDATION.md](LIVE_VALIDATION.md).

## Milestone 6 · Guided onboarding

Use **Guided setup** for the ten-step setup flow, **Telemetry** for integration and capability coverage, and **Baselines** to inspect readiness and capture decisions. Optional integrations can be skipped. **Chaos lab** is disabled by default and supports local manifest preview only. No faults are executed by the API.

Apply `alembic upgrade head` before starting the updated backend. See [Onboarding and readiness](ONBOARDING.md) for permissions, configuration, preview restrictions and recording reliability, and [Milestone progress](IMPLEMENTATION_PROGRESS.md) for verification results.

## Milestone 7 · Experimental validation

The guarded local experiment runner and offline comparison tools are described in [Fault validation](FAULT_VALIDATION.md). See [live validation](LIVE_VALIDATION.md) and [experimental results](test-results/m7/) for actual outcomes. Fault execution requires explicit approval and the dedicated test context.

## Milestone 8 · Independent application validation

A resource-limited OpenTelemetry Demo subset was deployed in the dedicated test cluster. Four workloads were discovered, four directed dependencies were verified against raw spans, and 11 historical metric values matched Prometheus. HTTP metrics cover the frontend only. Monitoring is paused after the bounded traffic run. Fault plans are prepared for separate approval and have not been executed.

See [independent validation](INDEPENDENT_APP_VALIDATION.md), [raw evidence](test-results/m8/) and the [deferred Milestone 7 report](test-results/m7/PARTIAL_REPORT.md).

## Milestone 9 · Performance and reliability

Monitoring batches Prometheus queries, caches inventory and trace evidence, and preserves the conservative detection profile by default. Experimental profiles require separate healthy baseline capture. Supplemental telemetry is read-only and does not change RCA scoring.

See [performance report](PERFORMANCE_REPORT.md), [monitoring configuration](MONITORING_CONFIGURATION.md), [monitoring API](API_MONITORING.md) and [evaluation](EVALUATION_REPORT.md). Run database migrations before starting the backend. Visual acceptance remains pending after browser access was denied.

## Production readiness

See [Security](SECURITY.md), [Operations](OPERATIONS.md), [Notifications](NOTIFICATIONS.md) and [Release checklist](PRODUCTION_READINESS.md). The Compose setup is for loopback development. For self-hosting, use HTTPS, restricted network access, operator-managed secrets and the read-only Kubernetes role.

### Local stabilization instance

The current local instance is available at [http://localhost:5174](http://localhost:5174). Sign in with the local administrator credentials stored in the owner-readable `.local/stabilization-admin.env`. Do not commit or share that file. The backend uses `.local/stabilization.env` and the frontend proxies to `http://127.0.0.1:8001`. See [Production readiness](PRODUCTION_READINESS.md) for the stabilization findings and browser acceptance limitation.
