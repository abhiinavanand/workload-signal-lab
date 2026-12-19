# Milestone 11 — Release readiness

## Status

**Local demonstration** — API-level installation checks passed. Visual acceptance remains pending because browser access was denied.

**Private cloud** — Not ready for acceptance. Verify HTTPS and proxy trust, PostgreSQL TLS, production RBAC, fresh baselines and real notification delivery in the target environment.

**Public distribution** — Not ready. The API container scan reports high-severity OS findings, and historical artifacts contain private infrastructure addresses. The existing GitHub repository was already public; no visibility change was made. Review artifacts and release policy before publishing. No packages or releases were published.

The previous browser-unavailable issue was caused by a stale backend lacking authentication endpoints, an outdated schema and a missing session secret. The local stabilization pass resolved those API-level causes. The new Compose and Helm checks exercised administrator setup and readiness. Browser permission remains denied.

See [Installation validation](INSTALLATION_VALIDATION.md), [Release checklist](RELEASE_CHECKLIST.md), [Deployment](DEPLOYMENT.md) and [Security](SECURITY.md).

---

## Earlier Milestone 10 record

# Milestone 10 production readiness

## Status

The self-hosted MVP has local security controls and automated verification. Production release remains conditional on the checks below. No public deployment was performed.

## Implemented

- Local administrator setup, password hashing, revocable sessions, CSRF protection, rate limits and backend role enforcement, including SSE.
- Production startup checks for secure cookies, explicit hosts and integration origins, PostgreSQL TLS, in-cluster Kubernetes credentials and disabled development features.
- Read-only Kubernetes RBAC manifest and permission preflight. The only create operation is a self-subject access review.
- Operator-controlled integration credentials, bounded requests, structured logs, request IDs and independent health checks.
- PostgreSQL-backed notification delivery with deduplication, cooldown, bounded retries and history. Retention maintenance protects active incidents.
- Account, notification and retention settings in the existing dark dashboard. Existing RCA algorithms and conservative detection defaults are unchanged.

## Verification

| Check | Result |
| --- | --- |
| Backend | 112 tests passed with disposable PostgreSQL integration database |
| Frontend | 26 tests passed |
| Lint | Ruff and ESLint passed |
| Builds | Backend wheel and frontend production build passed |
| Migration | PostgreSQL 009 upgrade, downgrade to 008 and re-upgrade passed |
| Backup | Custom-format dump restored into a new database, revision 009 and a fixture audit row verified |
| Restart | API restarted, session persisted, monitoring leader lock reacquired and released on shutdown with monitoring paused |
| Dependencies | npm audit reported 0 vulnerabilities, pip-audit reported no known vulnerabilities across 50 installed packages after updating the local pip |
| Research parity | 36 complete trials, 0 JavaScript comparison mismatches |
| Metric agreement | 517 comparisons across 3 demo workloads, 0 mismatches |

The frontend build reports a chunk-size warning. The backend test run reports a Starlette TestClient deprecation warning. Dependency audits cover the installed versions at verification time. Backend dependency ranges are not a reproducible lockfile.

## Bounded live check

On kind-tracemesh-test, the API discovered gateway, orders and payments in demo-app. Kubernetes, Prometheus and Jaeger health probes succeeded. Permission preflight reported 12 allowed checks for the existing test credentials. One scoped monitoring cycle completed in 0.354 seconds and found resource telemetry for all three workloads. Topology was incomplete.

The copied database had 11 baseline rows and **zero** matched the current workload UIDs. The cycle returned no_anomalies, but numeric baseline readiness and a healthy diagnosis were not established. Monitoring was restored to paused in the disposable validation database. No faults or traffic were generated.

## Remaining release gates

- Browser permission was denied. Visual, responsive, keyboard and end-to-end browser acceptance remains pending.
- Apply the read-only role in the intended deployment and verify effective permissions with the actual service account. The manifest was reviewed and tested statically; it was not installed on the cluster. Test credentials have broader permissions.
- Configure and verify HTTPS, trusted proxy IPs, verified PostgreSQL TLS, a secret manager, restricted egress and controlled DNS. Host allowlists alone do not prevent DNS rebinding.
- Verify actual SMTP and webhook delivery only with operator approval. Tests used mock destinations.
- Establish fresh workload baselines before relying on anomaly detection. Investigate incomplete trace topology in the test environment.
- Run a deployment-specific security review and penetration test. Pin and reproduce dependency versions for release. Define backup encryption and restore ownership.
- Verify monitoring resumes against real workloads after a production restart. The restart test checked persistence and leader recovery with monitoring paused.

See [Security](SECURITY.md), [Operations](OPERATIONS.md) and [Notifications](NOTIFICATIONS.md) for procedures and limitations.

## Stabilization and local acceptance

The frontend at [http://localhost:5174](http://localhost:5174) proxied /api to port 8001. That process was running an older backend with no /auth/me or /auth/setup-status routes. Both returned 404, which the authentication gate presented as a generic unavailable screen. The default database was still at revision 006, and the running process had no session secret configured. Health alone returned 200 and did not reveal the incompatibility.

A protected PostgreSQL dump was taken before upgrading the existing database to 009. Its two incident records and 15 baseline summaries were preserved. The stale local API processes using this database were stopped. Updated APIs on ports 8001 and 8000 use a persistent local session secret and the dedicated test kubeconfig. HTTP cookies are non-Secure only for this loopback development configuration. Production still requires Secure cookies and HTTPS. The bootstrap token was removed after setup.

The initial administrator was created through the bootstrap-protected setup API, then login and logout were verified. The generated local credentials are in `.local/stabilization-admin.env` with owner-only permissions. Retrieve them locally and keep the file private. The session configuration is in `.local/stabilization.env`. These files are ignored by Git. Use one hostname consistently when signing in because localhost and 127.0.0.1 have separate cookies.

The gate now treats 401 as an authentication requirement and distinguishes an incompatible API, unavailable backend, database failure and invalid authentication configuration. Database errors are sanitized. A fresh configured installation presents setup, while an existing installation presents login. Setup and role restrictions were also tested against isolated fixtures.

### Actual API verification

- Both localhost and 127.0.0.1 on port 5174 passed readiness, unauthenticated 401, login, session checks and logout.
- The live API returned 200 for discovery, topology, RCA algorithms and investigation, incidents, integrations, notifications, retention, users and onboarding readiness.
- kind-tracemesh-test discovered three ready demo-app workloads. Kubernetes, Prometheus and Jaeger probes were healthy. CPU, memory and throughput were available for all three. Current latency and error-rate measurements were unavailable.
- All 15 stored baseline summaries matched the current workload UIDs. Each workload had five ready baseline summaries and three currently healthy metric observations. Trace queries returned 20 fresh traces across queried services, with zero verified edges for the scoped workloads. Topology remains incomplete.
- Monitoring was resumed through the administrator API for the existing demo-app scope. A cycle completed with no reported anomalies and monitoring health became healthy. SSE returned authenticated monitoring updates.

113 backend tests and 31 frontend tests passed. Ruff, ESLint, migration, wheel build and frontend production build passed. Two distinct monitoring updates were received over SSE. Research parity remained at zero mismatches across 36 complete trials. Evidence is in `test-results/stabilization-*`.

### Browser acceptance remains pending

The browser permission request was declined again. No visual, responsive-layout, browser-console or browser-network verification could be performed. API contracts and automated UI tests were verified separately. Browser checks for all pages, account flows, viewer navigation and live updates remain a release gate. Production RBAC, TLS and external notification delivery also remain deployment-specific checks.
