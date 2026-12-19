# Monitoring API

FastAPI also publishes the complete OpenAPI schema at `/openapi.json` and interactive documentation at `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /monitoring | Configuration, latest snapshot and recent incidents |
| PUT | /monitoring | Replace interval, namespaces, recovery_count and retention_days |
| POST | /monitoring/start | Enable monitoring |
| POST | /monitoring/pause | Pause future cycles |
| POST | /monitoring/resume | Enable monitoring again |
| GET | /monitoring/policy | Read current statistical policy and metric floors |
| GET | /incidents | List incidents, optionally filter by status=active or resolved and search |
| GET | /incidents/{id} | Incident evidence, transitions and ranking history |
| GET | /events | Server-sent monitoring, workload, anomaly, incident, ranking and recovery snapshots |

Example settings body

```json
{"interval":15,"namespaces":["demo-app"],"recovery_count":3,"retention_days":30}
```

Times are Unix seconds in UTC. Metric values retain the units in their evidence entries. Missing observations are null or have an explicit missing/stale status. A `no_anomalies` result describes available evidence within the monitored scope. Check coverage and limitations before interpreting it as application health.

Invalid settings return HTTP 422. Unknown actions and incident IDs return HTTP 404. Monitoring requires a selected context and configured telemetry for useful coverage. See [INCIDENT_MANAGEMENT.md](INCIDENT_MANAGEMENT.md) for event contracts and lifecycle rules.

## Milestone 9

`GET /monitoring/policy` also reports the active profile, rate window and per-metric persistence counts. Profiles are configured in the backend environment. See [monitoring configuration](MONITORING_CONFIGURATION.md).

`GET /monitoring` includes `cycle_summary.collection_freshness` after a completed cycle. It reports inventory and trace refresh times, cached trace count, current and historical edge counts and the evidence window. The summary does not imply continuous traffic.

`GET /workloads/{uid}/telemetry?namespace=...` returns supplemental read-only evidence with source, unit, state and value. Prometheus results include their query and evaluation timestamp. This timestamp is the query evaluation time, not necessarily a scrape time. Missing data has a null value and an unavailable or error state.

`GET /incidents/{id}?limit=100&offset=0` pages observations, rankings and transitions independently in timestamp order. The limit must be between 1 and 500. `history_page.has_more` indicates whether another page exists for any of the three lists.

## Authentication and production controls

All routes require a session except GET /health, GET /ready, GET /auth/setup-status, POST /auth/setup and POST /auth/login. Mutating requests require the X-CSRF-Token header from the tm_csrf cookie. The session cookie is HttpOnly. The API returns 401 for missing or expired sessions and 403 for denied roles or CSRF failures. SSE at /events rechecks session validity.

- POST /auth/setup accepts username, password and the operator bootstrap token.
- POST /auth/login accepts username and password. POST /auth/logout revokes the session.
- GET /auth/me returns the current account.
- Administrators use GET/POST /auth/users, PUT /auth/users/{id} and POST /auth/users/{id}/password.
- Administrators use GET/POST /notifications, PUT/DELETE /notifications/{id} and GET /notifications/deliveries.
- Administrators use GET/PUT /retention, POST /retention/prune and GET /security/audit.
- GET /monitoring/health reports monitoring status independently of /health and /ready.

See [Security](SECURITY.md) for role and credential boundaries.
