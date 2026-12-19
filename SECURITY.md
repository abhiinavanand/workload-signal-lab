# Security

## Authentication and authorization

The self-hosted API uses local accounts and PostgreSQL-backed, revocable sessions. Generate independent random SESSION_SECRET and BOOTSTRAP_TOKEN values with `openssl rand -hex 32`. Both must be at least 32 characters. There are no default accounts. The first administrator submits the bootstrap token on the setup page. Remove BOOTSTRAP_TOKEN after setup and restart the API. Setup is serialized and cannot create another first administrator.

Passwords use salted scrypt (N=32768, r=8, p=1). Passwords must be 12–128 characters. Session and CSRF tokens are random and only keyed digests are stored. The session cookie is HttpOnly, SameSite=Strict and Secure by default. The separate readable CSRF cookie is sent in the X-CSRF-Token header for mutations. Origin checks also apply to browser mutations. Sessions expire after SESSION_SECONDS (default 8 hours). Logout, role changes and administrator password resets revoke sessions. Rotating SESSION_SECRET invalidates existing sessions. Login and setup failures are rate limited per client address in PostgreSQL. Configure trusted proxy addresses correctly so clients cannot spoof that address.

Administrators manage users, integrations, monitoring, notifications and retention. Viewers can read dashboards, workloads, topology, incidents, RCA evidence and monitoring status, and request a read-only RCA investigation. The API enforces authorization and CSRF independently of the UI. SSE requires a session and rechecks revocation while connected. Health and readiness return only minimal public status. Setup status exposes whether setup is available.

## Kubernetes permissions

Apply [the reader manifest](deploy/kubernetes-readonly-rbac.yaml) through an administrator-controlled deployment process. It creates a service account in the existing `tracemesh-system` namespace, a ClusterRole and a binding. Run the API with that service account and KUBE_IN_CLUSTER_ONLY=true. The manifest does not deploy the API.

The reader lists core namespaces, nodes, pods, services and events, apps deployments, statefulsets, daemonsets and replicasets, batch jobs and cronjobs, and metrics.k8s.io pods. It creates selfsubjectaccessreviews solely to ask the API server about permissions. It has no workload mutation, secrets, pod exec, attach, restart or Chaos Mesh permissions. The optional Chaos Lab is disabled by default and only generates a scoped manifest preview. The effective permissions of a service account include every other binding and must be checked in the target cluster.

For example, an operator with impersonation rights can check:

```sh
kubectl --context YOUR_CONTEXT auth can-i --as=system:serviceaccount:tracemesh-system:tracemesh-reader list pods --all-namespaces
kubectl --context YOUR_CONTEXT auth can-i --as=system:serviceaccount:tracemesh-system:tracemesh-reader get secrets --all-namespaces
kubectl --context YOUR_CONTEXT auth can-i --as=system:serviceaccount:tracemesh-system:tracemesh-reader create pods/exec -n default
kubectl --context YOUR_CONTEXT auth can-i --as=system:serviceaccount:tracemesh-system:tracemesh-reader delete deployments --all-namespaces
```

Expect yes, no, no, no. Repeat for create/update/patch workload resources, configmaps, secrets and chaos resources. The isolated Helm validation applied namespace-scoped RBAC in kind-tracemesh-test and checked that Secrets, pod exec and workload updates were denied. Verify effective permissions again in the target cluster. For local development use a trusted kubeconfig with read-only credentials. Kubeconfig exec plugins run on the API host, so never accept untrusted kubeconfigs.

## Secrets and network boundaries

Set ENVIRONMENT=production for startup checks. This requires secure cookies, explicit trusted hostnames, explicit Kubernetes access, a non-default PostgreSQL URL using the psycopg driver, an explicit integration-origin allowlist, PostgreSQL TLS with `sslmode=verify-full`, and disabled development features.

Supply DATABASE_URL, SESSION_SECRET, SMTP_PASSWORD, bearer tokens and notification destinations through the process environment or a secret manager that injects environment variables. Do not commit them. Use TLS for PostgreSQL and HTTPS for the dashboard. Use a distinct least-privilege runtime database role and a migration role. Protect backups as secrets.

Integration URLs are restricted to operator-approved hostnames in PROMETHEUS_ALLOWED_HOSTS. In production set INTEGRATION_ALLOWED_ORIGINS to the exact comma-separated origins, including ports where applicable. Both allowlists must match. URLs must be HTTP(S) origins without credentials, query strings or paths. Link-local, multicast and unspecified IP literals are rejected. Redirects and environment proxies are disabled. PROMETHEUS_BEARER_TOKEN and JAEGER_BEARER_TOKEN are bound to their respective exact configured credential origins and require HTTPS by default. ALLOW_INSECURE_INTEGRATION_AUTH is for isolated development only. Webhooks require HTTPS and a separate host allowlist. TLS verification stays enabled.

Host allowlisting alone does not prevent DNS rebinding or access to other ports on an approved host. Use controlled DNS and network egress rules restricted to the intended endpoints. Local development defaults allow loopback hosts. In production explicitly set narrow allowlists and restrict access to the API and database. Do not expose the development Vite server.

## Review limits

Requests have a 64 KiB body limit, bounded inventory pagination and bounded query concurrency. SQL uses SQLAlchemy parameters. React renders text by default. Validation errors omit submitted values. Logs omit request bodies and URLs. Audit records contain actor IDs, action, outcome, timestamp and request ID. Configuration audit writes are best effort if PostgreSQL fails. Review logs and backups for retention and access controls.

Automated tests and dependency audits do not replace a penetration test. Distributed rate limiting depends on correct proxy configuration. The application does not implement MFA, external identity, account recovery, a tamper-evident audit store or automated secret rotation. Restrict access to the self-hosted MVP accordingly.

## Release packaging

The Helm chart creates a dedicated ServiceAccount and supports namespace-scoped or cluster-wide discovery. Compose requires a trusted kubeconfig mounted read-only. In-cluster installations use the ServiceAccount token. Keep database and telemetry services private and configure restricted egress at the network layer.

The chart supports a separate CA Secret for verified database TLS. The default Compose HTTP settings are suitable only for loopback demonstrations. Production needs an HTTPS reverse proxy, trusted proxy IPs, secure cookies and PostgreSQL TLS.

The release container scan found high-severity Alpine OS package findings in the API image. Review the current scanner results in [Installation validation](INSTALLATION_VALIDATION.md) and update the base before publishing. Historical Git objects contain private infrastructure addresses. Pattern-based credential scanning found no matches for the checked key and token formats, which cannot establish absence of all secrets. Review the historical artifacts and repository visibility before any publication. Raw test results are excluded from source archives through .gitattributes, which does not remove them from Git history.
