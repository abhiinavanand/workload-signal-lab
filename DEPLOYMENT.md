# Installation and deployment

TraceMesh v0.1.0 can run from local source using Compose or inside Kubernetes using Helm. The versioned GHCR locations below are **planned**. The release packages have not been published. Build from source until a release owner approves publication.

## Compose for an existing cluster

Install Docker with Compose v2. Obtain a trusted, read-only kubeconfig whose API endpoint and certificate authority are reachable from the API container. The mounted file must contain embedded certificate data or paths available inside the container. Exec authentication requires the corresponding plugin inside the container. Prefer a dedicated least-privilege identity. Do not use a personal administrator kubeconfig.

```sh
cp .env.example .env
chmod 600 .env
# Edit .env. Generate independent random values for POSTGRES_PASSWORD,
# SESSION_SECRET and BOOTSTRAP_TOKEN with openssl rand -hex 32.
# Set KUBE_CONFIG_FILE to an absolute path to the trusted kubeconfig.
docker compose up -d --build
docker compose ps
```

Open [http://localhost:8080](http://localhost:8080). Enter the bootstrap token to create the first administrator, then remove it from .env and recreate the API with `docker compose up -d --force-recreate api`. Existing users sign in normally. The database is kept in a named volume. The UI binds to loopback only. Local HTTP uses development mode and non-Secure cookies. For an HTTPS deployment set production mode, secure cookies, the exact trusted hostname and integration origins, a trusted reverse proxy, and a PostgreSQL URL with `sslmode=verify-full`. The bundled Compose database is a local demonstration service and does not provide TLS by default. Use an independently secured PostgreSQL service and a mounted trusted CA for production. Use the production overlay below to mount the CA into the API and migration services, and configure `sslrootcert` in DATABASE_URL.

In Settings, choose the context, configure reachable Prometheus and Jaeger origins and start monitoring after reviewing readiness. Container addresses differ from host addresses. On Docker Desktop, `host.docker.internal` can reach a host-bound service. Add exact origins to `INTEGRATION_ALLOWED_ORIGINS` and permitted hostnames to `PROMETHEUS_ALLOWED_HOSTS`, then recreate the API. Never expose telemetry services publicly to make them reachable. Use port forwarding or private networking. Baselines require real healthy observations and explicit capture confirmation.

### HTTPS Compose deployment

Use `compose.production.yml` with a separately managed TLS reverse proxy and an external PostgreSQL server. This overlay disables the bundled database and mounts the CA into the API and migration containers. It requires a recent Compose version supporting `!reset`.

Set `DATABASE_URL` to a `postgresql+psycopg://` URL with `sslmode=verify-full&sslrootcert=/etc/tracemesh/ca/ca.crt`. Set `DATABASE_CA_FILE` to the absolute CA path, `DASHBOARD_HOST` to the HTTPS hostname, `FORWARDED_ALLOW_IPS` to the trusted frontend and proxy addresses, and the integration allowlists to exact approved endpoints. Supply session and bootstrap secrets as above. The reverse proxy must preserve Host, set the original HTTPS scheme and client forwarding chain, and disable buffering for SSE. Restrict access to the loopback UI port and verify certificate trust and login before exposing the dashboard.

```sh
docker compose -f docker-compose.yml -f compose.production.yml config --quiet
docker compose -f docker-compose.yml -f compose.production.yml up -d --build
```

The overlay's configuration was rendered locally. Actual HTTPS and external database TLS require validation in the target environment.

## Helm in Kubernetes

Install Helm 3 and kubectl. Configure an existing PostgreSQL server with verified TLS for production. The optional bundled PostgreSQL deployment is for demonstrations and keeps its PVC on uninstall. Supply a Kubernetes Secret named in `security.existingSecret` with the following keys.

| Key | Purpose |
| --- | --- |
| `database-url` | SQLAlchemy PostgreSQL URL, with URL-encoded credentials and `sslmode=verify-full` in production |
| `session-secret` | Independent random secret of at least 32 characters |
| `bootstrap-token` | Initial setup token of at least 32 characters, optional after setup |
| `postgres-password` | Required only for bundled demonstration PostgreSQL |
| `prometheus-token`, `jaeger-token` | Optional integration bearer tokens |

For an external CA, create a separate Secret with a `ca.crt` key and set `security.databaseCaSecret`. Use `sslrootcert=/etc/tracemesh/ca/ca.crt` in the database URL. The chart mounts it into both migration and API containers. Create Secrets through your secret manager or protected files, never by putting credentials into shell history or values files.

```sh
kubectl config get-contexts
kubectl --context "$CONTEXT" get nodes
kubectl --context "$CONTEXT" create namespace tracemesh
kubectl --context "$CONTEXT" -n tracemesh create secret generic tracemesh-secrets --from-env-file=/secure/path/tracemesh.env
kubectl --context "$CONTEXT" -n tracemesh create secret generic tracemesh-db-ca --from-file=ca.crt=/secure/path/ca.crt
cp examples/helm/values.yaml values.yaml
# Edit hostname, trusted proxy CIDRs, endpoints, image references and TLS settings.
helm lint charts/tracemesh -f values.yaml
helm template tracemesh charts/tracemesh -n tracemesh -f values.yaml
helm --kube-context "$CONTEXT" upgrade --install tracemesh charts/tracemesh -n tracemesh -f values.yaml --wait
```

The chart uses the pod ServiceAccount, with read-only discovery permissions and self-subject access reviews. `security.monitorNamespace` restricts RBAC and discovery to one namespace. An empty value allows cluster-wide inventory. No Secret reads, pod exec or workload writes are granted. The installer needs permission to create the relevant RBAC resources. The chart runs one API replica with a single monitoring worker. NetworkPolicy enforcement depends on the CNI. Review its ingress rules and restrict outbound traffic with your platform's network controls. Optional Ingress requires a TLS Secret, a real hostname, secure cookies and trusted frontend proxy addresses. Configure DNS and your ingress controller first.

For a local HTTP demonstration, use an explicit development values file with `environment: development`, `security.cookieSecure: false`, trusted localhost hosts, and Ingress disabled. The production values require HTTPS and a verified database connection. Port forwarding does not make Secure cookies work reliably over plain HTTP.

```sh
kubectl --context "$CONTEXT" -n tracemesh port-forward svc/tracemesh-tracemesh-ui 8080:8080
```

After publication and approval, the intended installation command is

```sh
helm install tracemesh oci://ghcr.io/abhiinavanand/charts/tracemesh --version 0.1.0 --namespace tracemesh --create-namespace -f values.yaml
```

Use immutable version tags or image digests. For private GHCR packages, configure `imagePullSecrets` and registry access. No package is claimed available today.

### Local Helm demonstration from source

For an existing approved kind cluster, build and load local images. Set `CONTEXT`, `KIND_NAME` and `MONITOR_NAMESPACE` to the intended existing context, kind cluster name and workload namespace. Verify the context before making changes. Use a new installation namespace.

```sh
kubectl config get-contexts
kubectl --context "$CONTEXT" get nodes
docker build -t tracemesh-api:0.1.0 backend
docker build -t tracemesh-ui:0.1.0 frontend
kind load docker-image tracemesh-api:0.1.0 tracemesh-ui:0.1.0 --name "$KIND_NAME"
kubectl --context "$CONTEXT" create namespace tracemesh
SECRET_FILE=$(mktemp)
chmod 600 "$SECRET_FILE"
python3 - "$SECRET_FILE" <<'PY'
import secrets, sys
password = secrets.token_hex(24)
with open(sys.argv[1], "w") as f:
    f.write("database-url=postgresql+psycopg://tracemesh:" + password +
            "@tracemesh-tracemesh-postgres:5432/tracemesh\n")
    f.write("postgres-password=" + password + "\n")
    f.write("session-secret=" + secrets.token_hex(32) + "\n")
    f.write("bootstrap-token=" + secrets.token_hex(32) + "\n")
PY
kubectl --context "$CONTEXT" -n tracemesh create secret generic tracemesh-secrets --from-env-file="$SECRET_FILE"
# Store the bootstrap token in a protected secret manager, then remove the temporary file.
helm --kube-context "$CONTEXT" upgrade --install tracemesh charts/tracemesh -n tracemesh \
  -f examples/helm/local-values.yaml --set security.monitorNamespace="$MONITOR_NAMESPACE" --wait
kubectl --context "$CONTEXT" -n tracemesh port-forward svc/tracemesh-tracemesh-ui 8080:8080
```

Open [http://localhost:8080](http://localhost:8080) and initialize the administrator with the bootstrap token. Remove the bootstrap key from the Secret after setup and restart the API. The demonstration database uses local persistent storage. Configure integration origins for your environment before connecting telemetry.

## Upgrades and rollback

Back up PostgreSQL and verify a restore before upgrading. Review migration compatibility and release notes. The API uses a migration init container and Recreate strategy.

```sh
helm --kube-context "$CONTEXT" -n tracemesh history tracemesh
helm --kube-context "$CONTEXT" upgrade tracemesh charts/tracemesh -n tracemesh -f values.yaml --wait
helm --kube-context "$CONTEXT" rollback tracemesh "$REVISION" -n tracemesh --wait
```

Helm rollback restores manifests, not database schema. Check compatibility before rolling back an image. Do not downgrade a live database. Restore a tested backup into a new database if a migration is incompatible. `helm uninstall` retains the chart's PostgreSQL PVC. Preserve the Secret and volume separately. To reinstall using it, set `postgresql.existingClaim` to the retained claim name.

For Compose, back up first, then rebuild and start the desired version. `docker compose down` retains volumes. Avoid `down -v` unless intentionally removing data. See [Operations](OPERATIONS.md) for backup and recovery.

## Optional demonstration

See [the separate demo configuration](examples/release-demo/README.md). It uses standard Prometheus and OpenTelemetry instrumentation. Production installation never bundles Chaos Mesh or fault injection.
