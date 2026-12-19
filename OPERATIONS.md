# Operations

## Start and stop

Use Python 3.12, Node 22 and PostgreSQL 16. Configure secrets before starting. Apply migrations using a dedicated migration role and take a backup first. Run one API process initially. The monitoring worker uses PostgreSQL advisory locks for leadership and recovers after process restart. Notification delivery uses a durable PostgreSQL queue. Shutdown signals stop the workers and allow in-flight work to finish.

```sh
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

For self-hosting, serve the built frontend from a trusted HTTPS reverse proxy and proxy /api/ to the API with that prefix removed. Preserve the original Host and configure trusted forwarded headers only for the actual proxy IPs. Set ENVIRONMENT=production, TRUSTED_HOSTS to the public hostname, COOKIE_SECURE=true and KUBE_IN_CLUSTER_ONLY=true. Configure the exact INTEGRATION_ALLOWED_ORIGINS and use a PostgreSQL psycopg URL with sslmode=verify-full and a trusted CA. Disable proxy buffering for /api/events SSE. Set DASHBOARD_URL to the external dashboard origin. Build the frontend with `npm ci && npm run build` and serve `frontend/dist` with SPA fallback. The provided Compose configuration serves a production-built frontend through nginx on loopback HTTP for demonstrations. Configure HTTPS and secure cookies for production as described in [Deployment](DEPLOYMENT.md).

## Health and monitoring

GET /health is process liveness. GET /ready checks the database and required schema and returns 503 when unavailable. GET /monitoring/health requires a session and reports paused, healthy or degraded based on cycle freshness and errors. GET /integrations independently checks Kubernetes, Prometheus and Jaeger. An unavailable telemetry backend degrades the relevant capability; it does not fail application liveness. Inspect monitoring cycle history and structured logs for errors. LOG_LEVEL controls JSON log verbosity. Responses carry X-Request-ID. Do not enable access logs that include sensitive query strings.

## Back up and restore

Use a protected directory and a PostgreSQL connection string in standard `postgresql://` form, or PGHOST, PGUSER and PGPASSFILE. Avoid putting passwords in shell history. Encrypt backups and test restores periodically.

```sh
pg_dump --format=custom --no-owner --no-privileges --file=tracemesh.dump "$PGDATABASE"
# Restore into a NEW empty database, never over the live database.
pg_restore --exit-on-error --no-owner --no-privileges --dbname="$RESTORE_DATABASE" tracemesh.dump
```

Verify `alembic current`, readiness, account access and representative incident and baseline records against the restored database. Stop writers before switching the application to a restored database. Back up deployment configuration, secret references, kubeconfig or service-account configuration and reverse-proxy settings separately in an encrypted access-controlled store. Never place raw credentials in repository files.

## Migrations and rollback

Check `alembic current` and `alembic heads` before upgrading. Migrate once before starting API replicas. Migration 009 adds authentication, audit, notification and retention tables. Downgrading to 008 drops those tables and their contents. Stop the API and workers, back up first, and prefer restoring a tested backup into a new database for rollback. If explicitly accepting the data loss, use `alembic downgrade 008` with the migration role. Never downgrade a running instance.

## Retention

Monitoring settings control cycle retention. Administrators can configure observation and ranking retention, delivery retention and audit retention in Settings or through /retention. Zero days for observation/ranking means unlimited. Pruning only removes observations and rankings belonging to sufficiently old resolved incidents; active incidents are preserved. Terminal notification deliveries and old audit entries are pruned by age. Pending deliveries are retained. The delivery worker runs this maintenance hourly, including while monitoring is paused. It also runs with completed monitoring cycles or through POST /retention/prune. Monitoring-cycle pruning runs after completed cycles. Research and experimental files are never pruned by these policies.

## Packaged installations

Use the Compose or Helm procedures in [Deployment](DEPLOYMENT.md). Monitor readiness, worker cycle age, database capacity and integration health. Helm retains the demonstration PostgreSQL PVC on uninstall. Back up before upgrades and check migration compatibility before rollback. Do not remove volumes or Secrets until recovery requirements have been met.
