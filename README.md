# TraceMesh

TraceMesh is a self-hosted Kubernetes observability and root cause analysis platform. It brings workload inventory, resource telemetry, distributed traces, statistical anomaly evidence and incident history into one read-only monitoring interface.

## Capabilities

- Kubernetes workload discovery with permission preflight and namespace scoping.
- Prometheus historical resource and application metrics, with Kubernetes Metrics API fallback.
- Jaeger trace ingestion and observed service dependency topology.
- Healthy baselines, directional statistical detection and five RCA ranking methods.
- Continuous monitoring, incident lifecycle, notifications and guided onboarding.
- Administrator and viewer accounts, session security and audit history.

## Architecture

```mermaid
flowchart LR
  U[Operator] --> UI[React dashboard / nginx]
  UI --> API[FastAPI / single monitoring worker]
  API --> DB[(PostgreSQL)]
  API --> K[Kubernetes read-only API]
  API --> P[Prometheus]
  API --> J[Jaeger]
```

The stack uses React, TypeScript, Tailwind CSS, React Flow, FastAPI, NetworkX, PostgreSQL and Alembic. Prometheus and Jaeger are external integrations.

## Install

For a local demonstration, install Docker Compose v2 and prepare a trusted read-only kubeconfig.

```sh
cp .env.example .env
chmod 600 .env
# Set KUBE_CONFIG_FILE and generate independent POSTGRES_PASSWORD,
# SESSION_SECRET and BOOTSTRAP_TOKEN values with openssl rand -hex 32.
docker compose up -d --build
```

Open [http://localhost:8080](http://localhost:8080), create the first administrator, remove the bootstrap token and recreate the API. Configure integrations in Settings and start monitoring after verifying healthy telemetry. The default Compose configuration is loopback HTTP for local demonstrations.

For Kubernetes, use the local chart and [example values](examples/helm/values.yaml). Configure an external TLS-enabled PostgreSQL database, Secrets and HTTPS ingress first.

```sh
helm lint charts/tracemesh -f values.yaml
helm --kube-context "$CONTEXT" upgrade --install tracemesh charts/tracemesh \
  --namespace tracemesh --create-namespace -f values.yaml --wait
```

See [Deployment](DEPLOYMENT.md) for setup, upgrade and rollback, [K3s deployment](CLOUD_DEPLOYMENT.md) for VPS planning, and the [optional demo](examples/release-demo/README.md) for a separate instrumented application. Published registry packages are not yet available.

## Evidence and performance

| Evidence | Result |
| --- | --- |
| Original research replay | 36 complete trials, zero JavaScript/Python mismatches |
| Interrupted live demo matrix | 15 valid fault trials and 3 controls; anomaly_topology top-1 86.7% |
| Independent application | Four directed dependencies verified against 33 sampled traces |
| Historical metric agreement | 517 comparisons matched in the Milestone 10 verification |
| Collection profiling | 1.253 s to 0.485 s in one measured comparison; 31 to 12 Prometheus calls |

These are separate experiments with different protocols. The live CPU trials recorded 111.6 s and 127.8 s detection latencies. The 30–60 s target has not been established. Results do not establish universal RCA accuracy. See [Evaluation](EVALUATION_REPORT.md) and [Performance](PERFORMANCE_REPORT.md).

## Security and limitations

Production monitoring is read-only. The Kubernetes reader cannot read Secrets, execute commands in pods or modify workloads. The API runs one monitoring replica. Use HTTPS, verified PostgreSQL TLS, narrow integration allowlists and restricted network access. Missing or stale telemetry limits diagnosis. Baselines need real healthy observations. See [Security](SECURITY.md) and [Operations](OPERATIONS.md).

Browser acceptance remains pending because browser access was denied. Production TLS, target-cluster RBAC, external notification delivery and release image scanning require environment-specific verification. See [Production readiness](PRODUCTION_READINESS.md) and [Installation validation](INSTALLATION_VALIDATION.md).

## Development and contributions

Use Python 3.12 and Node 22. Install backend development dependencies with `pip install -e './backend[dev]'`, run `pytest` and `ruff check .` in backend, and run `npm ci && npm run lint && npm test && npm run build` in frontend. See [Contributing](CONTRIBUTING.md).

The roadmap prioritizes deployment-specific acceptance, independent held-out validation and operational hardening. [Milestone history](docs/MILESTONE_HISTORY.md) preserves earlier implementation notes. See [Third-party notices](THIRD_PARTY_NOTICES.md) for licensing review.
