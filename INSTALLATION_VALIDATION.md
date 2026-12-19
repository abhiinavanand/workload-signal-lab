# Milestone 11 installation validation

## Scope

All checks used local images and isolated installation resources. Kubernetes validation used the existing `kind-tracemesh-test` context and a separate `tracemesh-m11-check` namespace with a separate PostgreSQL volume. The original development and research control-plane containers remained stopped. No fault experiments, public deployments, commits or pushes were performed.

The existing [local dashboard](http://localhost:5174) returned HTML and its health, readiness and setup-status endpoints returned 200. Its existing installation required login, and unauthenticated session access returned 401. This was an HTTP check, with visual browser acceptance still pending.

## Installation results

| Check | Result |
| --- | --- |
| Compose clean installation | Passed with an isolated project and database volume |
| Setup and authentication | Setup, login, logout and session access returned 200; unauthenticated access returned 401 |
| Dashboard | Static HTML and API proxy returned 200; visual acceptance remains pending |
| Discovery | Three demo workloads discovered with no warnings |
| Integrations | Kubernetes, Prometheus and Jaeger healthy through the API |
| Baselines | Three captures succeeded; nine persisted summaries |
| Monitoring | Start accepted and a successful cycle recorded |
| Compose backup and restore | Revision 009, one user and nine baseline summaries restored into a separate database |
| Compose restart | Persisted account and baseline data retained; final Alpine API and nginx image passed readiness |
| Production Compose overlay | Configuration rendered with external PostgreSQL and without the bundled database; HTTPS and external database TLS remain untested |
| Helm | Install, upgrade, rollback, uninstall and reinstall passed |
| Helm persistence | Retained 1 GiB PVC; reinstall retained one user, nine baseline summaries, revision 009 and enabled monitoring |
| Helm permissions | Scoped reader could list demo pods and could not read Secrets, exec in pods, update deployments or list pods in another namespace |
| Helm validation | Lint, template rendering and Kubernetes server-side dry runs passed |
| Final cleanup | Helm release uninstalled; validation namespace, Secret and retained PVC remain. Compose stopped with its isolated volume retained. |

The Helm install used development-mode HTTP settings and a namespace-scoped ServiceAccount. Cluster-wide templates were rendered and server-dry-run validated. Production HTTPS, verified database TLS, effective production permissions, notification delivery, and visual interaction were not validated. The isolated database had no incidents; populated incident-history restoration was not demonstrated in this installation check. Existing automated authorization tests cover viewer restrictions.

Evidence is in `test-results/m11-compose-*`, `test-results/m11-helm-*` and `test-results/m11-final-container-gates.json`. The retained database resources contain test credentials and should be managed as sensitive. Delete them only after reviewing retention requirements and authorizing cleanup.

## Builds and resource planning

Docker reports the following local image sizes in bytes. These are local image sizes, not compressed registry transfer sizes.

| Image | ARM64 | AMD64 |
| --- | ---: | ---: |
| API | 58,981,565 | 60,339,803 |
| UI | 33,014,792 | 32,296,296 |

Both architectures built locally. The API and UI run as non-root users. Frontend assets are built for production and served by nginx. Helm defaults request 125 mCPU and 224 MiB for the API and UI together, with limits of 1.25 CPU and 896 MiB. The optional demo PostgreSQL adds requests of 100 mCPU and 128 MiB, limits of 1 CPU and 512 MiB, and a 5 GiB PVC. These are configured budgets, not load-tested minimums. Database, telemetry, storage growth and cluster overhead are additional.

## Regression results

- Backend: 117 tests passed, one Starlette TestClient deprecation warning.
- Frontend: 31 tests passed. Ruff, ESLint and production build passed. Vite reports a large JavaScript chunk warning.
- PostgreSQL migration 009 upgrade, downgrade to 008 and re-upgrade passed on a disposable database.
- Original research replay compared 36 complete trials with zero JavaScript mismatches. CI uses a stored golden fixture; the full replay requires the separate research checkout.
- Python and npm dependency audits reported zero known vulnerabilities at verification time.
- The previous 517 metric comparisons and 1.253 s to 0.485 s collection profile are historical evidence. No new performance benchmark or fault experiment was run.

## Container security gate

Trivy 0.65.0 scanned the local images using its downloaded vulnerability database. The ARM64 API image has four HIGH package findings across two CVE IDs, with zero CRITICAL findings in the filtered report. The findings concern BusyBox-related packages and sqlite-libs. The scanner reports fixed versions not available in the configured ARM64 Alpine repositories at verification time. The AMD64 API and both UI images had zero fixable HIGH/CRITICAL findings. See the architecture-specific gate results in `test-results/m11-final-container-gates.json`.

The release workflow blocks on fixable HIGH/CRITICAL findings. Update the base and rescan when patched packages are available. An earlier Debian runtime had substantially more findings and was replaced with the smaller Alpine runtime. No scanner exceptions were added to bypass the gate.

## Repository and release review

The existing `abhiinavanand/workload-signal-lab` repository was already public. Its visibility was not changed. The intended GHCR namespace matches the repository owner, but no image or chart was published. The release workflow is manual and requires typed confirmation and the release environment.

A pattern scan of 155 historical Git blobs found no matches for the checked private-key, GitHub-token, AWS-key, JWT or kubeconfig-key formats. Eight blobs contained private IP addresses, including historical test evidence. This is a limited scan. Review historical artifacts for sensitive infrastructure and other secrets before publishing. Raw test results are excluded from source archives by `.gitattributes`; existing Git history is unchanged.

## Acceptance limitations

Browser permission was denied, so visual and responsive acceptance remains pending. Production TLS, real external notification delivery, target-cluster RBAC and fresh baseline readiness require deployment-specific verification. Public distribution is blocked by container findings and historical artifact review. See [Release checklist](RELEASE_CHECKLIST.md).
