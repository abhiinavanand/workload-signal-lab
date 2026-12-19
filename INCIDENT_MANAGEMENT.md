# Monitoring and incident management

## Architecture

The FastAPI lifespan starts a cooperative worker. A PostgreSQL session advisory lock elects one worker across API processes. A separate transaction advisory lock protects each cycle from overlap, including during leader failover. The worker checks the leader connection before each cycle and releases its lock on shutdown. Monitoring starts paused on first use and the enabled setting survives restart.

Each cycle refreshes Kubernetes inventory and observed Jaeger topology, then uses the existing Prometheus history, statistical detector and RCA ranking modules. Collection uses bounded thread pools and existing request timeouts. The interval is the delay after a completed cycle, so a slow cycle increases the effective period. Select namespaces in Settings to limit load. Empty selection monitors all discovered namespaces, up to 100. Each namespace uses the existing investigation limit of 30 relevant workloads; coverage reports the limit. Metrics and traces remain in their source systems.

## Lifecycle and correlation

Persistent detector evidence or a strong Kubernetes lifecycle signal creates a Detected incident. Automatic RCA moves it through Investigating to Ongoing. A ranking may abstain from identifying a probable cause. Incidents correlate by workload UID or a directly observed, verified dependency within 15 minutes of the last observation. Shared UIDs continue an unresolved incident. Unrelated workloads remain separate, including within one namespace. Cross-namespace links require verified trace evidence. Existing incidents are not merged retroactively.

Repeated observations with unchanged anomaly evidence are deduplicated. Ranking changes are stored separately. Incident timestamps use server detection time and the latest observed metric timestamp where available. Cluster context and the kube-system namespace UID identify the cluster when that UID is readable.

Recovery requires fresh healthy measurements for each affected workload and each metric that triggered the incident. Repeated scrape timestamps do not advance the count. Missing, stale, pending or anomalous evidence resets the count. The default is three distinct healthy observations. Deleted or replaced workload UIDs cannot resolve an incident automatically. A recurrence during recovery returns the incident to Ongoing; a recurrence after resolution creates a new incident. Recovery means observed application health, not confirmation that a fault injector stopped.

## Persistence

PostgreSQL stores the singleton monitoring configuration and latest compact snapshot, incident records, anomaly evidence, ranking changes and transition history. It does not store raw Prometheus time series or Jaeger traces. Baseline summaries remain in the existing baseline table. The worker does not learn or replace baselines. Explicit healthy-window capture retains its existing contamination checks.

Resolved incidents older than the configured retention period are removed during successful cycles, with their dependent history. Unresolved incidents are retained. Historical charts query the current Prometheus source and may no longer be available after retention or reconfiguration.

## Live events

`GET /events` is an SSE stream. It emits initial snapshots and subsequent changes using named events:

| Event | Data |
| --- | --- |
| monitoring | Configuration, last cycle, error and coverage summary |
| workloads | Workload UID to current evidence snapshot |
| anomalies | Workload UID to pending or confirmed anomaly snapshot |
| incidents | Recent incident summaries |
| rankings | Incident ID to current candidate list |
| recovery | Incident ID to recovery status and count |
| unavailable | Empty object when the stream cannot read the database |

Heartbeat comments keep the connection active. EventSource reconnects automatically and receives fresh snapshots on reconnect. The UI also polls every 15 seconds. Streams only read persisted state and never start workers. There is no durable event replay.

## Configuration

The interval is 15–300 seconds, recovery count 1–20, and resolved retention 1–365 days. Namespace names are validated as Kubernetes DNS labels. Start, pause and resume affect monitoring only. A cycle already in progress may finish after pausing. The anomaly policy is read-only in the UI and retains existing backend settings. No fault-injection or remediation interface exists.

## Limitations

Coverage depends on Kubernetes permissions, Prometheus scrape freshness, baseline readiness and verified Jaeger identities. A healthy observation is limited to instrumented metrics. Missing metrics with an established baseline prevent recovery. A deleted workload requires operator review. Context names alone cannot prove cluster identity when the kube-system UID is unavailable. Cycles are serialized and may take longer than the configured interval. RCA scores are heuristics and dependency paths do not establish causation. The API exposes the latest 200 incidents in the dashboard snapshot; the list endpoint returns up to 500.

## Live acceptance evidence

The [approved Payments CPU trial](LIVE_VALIDATION.md#milestone-5--approved-automatic-incident-cpu-trial) verified automatic incident creation, ranking, SSE updates, sustained recovery and persistence after restart. The trial included a long recording gap. Stale observations left the incident open until fresh healthy samples arrived. Visual acceptance remains pending.
