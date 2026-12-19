"""PostgreSQL-coordinated monitoring and incident lifecycle."""
import asyncio
import logging
import time
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from . import anomalies, investigation, rca
from .db import (
    Connection,
    Incident,
    IncidentObservation,
    IncidentRanking,
    IncidentTransition,
    MonitoringConfig,
    MonitoringCycle,
    PrometheusConfig,
    Session,
    TracingConfig,
    baseline_rows,
    engine,
    settings,
)

log = logging.getLogger(__name__)
LOCK = 734916052
ACTIVE = ("Detected", "Investigating", "Ongoing", "Recovering")
CORRELATION_WINDOW = 900


def config(session):
    existing = session.get(MonitoringConfig, 1)
    if existing is not None:
        return existing
    session.execute(insert(MonitoringConfig).values(
        id=1, enabled=False, interval=settings.monitoring_default_interval,
        namespaces=[settings.kube_monitor_namespace] if settings.kube_monitor_namespace else [], recovery_count=3,
        retention_days=30, snapshot={}, cycle_summary={}).on_conflict_do_nothing(index_elements=["id"]))
    return session.get(MonitoringConfig, 1)


def transition(session, incident, status, now, reason):
    previous = incident.status
    if previous != status:
        incident.status = status
        session.add(IncidentTransition(incident_id=incident.id, timestamp=now,
                                       previous=previous, status=status, reason=reason))


def correlate(uid, incident, edges, now):
    if now - incident.last_seen > CORRELATION_WINDOW:
        return uid in incident.payload.get("members", [])
    members = set(incident.payload.get("members", []))
    return uid in members or any((a == uid and b in members) or (b == uid and a in members)
                                 for a, b in edges)


def health(evidence):
    if not evidence:
        return "Unknown"
    metrics = list(evidence["metrics"].values())
    if evidence["is_anomalous"]:
        return "Anomalous"
    if any(m["status"] == "anomalous" for m in metrics):
        return "Pending anomaly"
    if any(m["status"] == "stale" for m in metrics):
        return "Unknown"
    if any(m["status"] == "insufficient_baseline" for m in metrics):
        return "Insufficient baseline"
    if not any(m["status"] == "healthy" for m in metrics):
        return "Unknown"
    # A missing metric with an established baseline is unknown.
    if any(m["status"] == "missing" and (m.get("baseline") or {}).get("sufficient")
           for m in metrics):
        return "Unknown"
    return "Healthy"


def recover(session, incident, evidence, cfg, now):
    payload = dict(incident.payload)
    stamps = {}
    for uid in payload.get("members", []):
        e = evidence.get(uid)
        if health(e) != "Healthy":
            incident.healthy_count = 0
            return
        required = payload.get("required_metrics", {}).get(uid, [])
        metrics = e["metrics"]
        names = required or [k for k, m in metrics.items() if m["status"] == "healthy"]
        for name in names:
            m = metrics.get(name, {})
            ts = m.get("timestamp")
            if m.get("status") != "healthy" or not ts or not 0 <= now - ts <= anomalies.configured_policy().max_age:
                incident.healthy_count = 0
                return
            stamps[uid + "/" + name] = ts
    if not stamps:
        incident.healthy_count = 0
        return
    previous = payload.get("healthy_stamps", {})
    if any(ts <= previous.get(key, 0) for key, ts in stamps.items()):
        return
    payload["healthy_stamps"] = stamps
    incident.payload = payload
    incident.healthy_count += 1
    if incident.recovery_at is None:
        incident.recovery_at = now
        transition(session, incident, "Recovering", now, "Fresh healthy observations")
    if incident.healthy_count >= cfg.recovery_count:
        incident.resolved_at = now
        transition(session, incident, "Resolved", now, "Sustained healthy observations")


def apply_observation(session, context, result, cfg, now):
    """Correlate shared identities and directly observed edges within a time window."""
    evidence = result["observations"]
    nodes = {n["uid"]: n for n in result["nodes"]}
    edges = result["verified_edges"]
    states = {u: health(e) for u, e in evidence.items()}
    active = list(session.scalars(select(Incident).where(
        Incident.context == context, Incident.status.in_(ACTIVE)).order_by(Incident.detected_at)))
    cluster_uid = result.get("cluster_uid")
    active = [i for i in active if not cluster_uid or not i.payload.get("cluster_uid")
              or i.payload["cluster_uid"] == cluster_uid]
    anomalous = {u for u, state in states.items() if state == "Anomalous"}
    groups = []
    remaining = set(anomalous)
    while remaining:
        group = {min(remaining)}
        remaining.difference_update(group)
        while True:
            adjacent = {u for u in remaining if any(
                (a == u and b in group) or (b == u and a in group) for a, b in edges)}
            if not adjacent:
                break
            group.update(adjacent)
            remaining.difference_update(adjacent)
        groups.append(group)
    # Preserve an existing incident if its previously connected members remain anomalous
    # while trace coverage is temporarily incomplete.
    for incident in active:
        matched = [g for g in groups if any(correlate(u, incident, edges, now) for u in g)]
        if len(matched) > 1:
            groups = [g for g in groups if g not in matched] + [set().union(*matched)]
    touched = set()
    for group in groups:
        match = next((i for i in active if any(correlate(u, i, edges, now) for u in group)), None)
        if match is None:
            namespace = nodes[min(group)]["namespace"]
            match = Incident(id=str(uuid4()), context=context, namespace=namespace,
                             status="Detected", detected_at=now, last_seen=now,
                             healthy_count=0, payload={"members": sorted(group)})
            session.add(match)
            session.flush()
            session.add(IncidentTransition(incident_id=match.id, timestamp=now,
                        previous=None, status="Detected", reason="Persistent anomaly"))
            active.append(match)
            transition(session, match, "Investigating", now, "Automatic RCA started")
        old = match.payload
        members = sorted(set(old.get("members", [])) | group)
        candidates = sorted(
            [{k: c.get(k) for k in ("uid", "name", "namespace", "score", "rank", "role", "paths")}
             for c in result["candidates"] if c["uid"] in members],
            key=lambda c: (-c["score"], c["uid"]))
        for rank, candidate in enumerate(candidates, 1):
            candidate["rank"] = rank
        roots = set(result.get("suspected_roots", []))
        root = next((c["uid"] for c in candidates if c["uid"] in roots), None)
        onset = min((m["onset"] for u in group for m in evidence[u]["metrics"].values()
                     if m.get("persistent") and m.get("onset") is not None), default=now)
        observed = max((m["timestamp"] for u in group for m in evidence[u]["metrics"].values()
                        if m.get("persistent") and m.get("timestamp") is not None), default=now)
        required = dict(old.get("required_metrics", {}))
        for u in group:
            required[u] = sorted(set(required.get(u, [])) | {
                k for k, m in evidence[u]["metrics"].items() if m["persistent"]})
        compact = {u: {"state": states[u], "severity": evidence[u]["severity"],
                   "metrics": {k: {f: m.get(f) for f in (
                       "status", "observed", "unit", "z_score", "severity", "consecutive",
                       "persistent", "timestamp", "baseline")}
                       for k, m in evidence[u]["metrics"].items()
                       if m["status"] == "anomalous" or m["persistent"]},
                   "lifecycle": evidence[u]["lifecycle"]} for u in sorted(group)}
        fingerprint = {u: {k: [m["status"], m["timestamp"]] for k, m in e["metrics"].items()}
                       for u, e in compact.items()}
        fingerprint["lifecycle"] = {u: e["lifecycle"] for u, e in compact.items()}
        payload = {"members": members, "cluster_uid": cluster_uid or old.get("cluster_uid"),
                   "workload_namespaces": {**old.get("workload_namespaces", {}),
                       **{u: nodes[u]["namespace"] for u in members if u in nodes}},
                   "workloads": {u: nodes.get(u, {}).get("name", old.get("workloads", {}).get(u, u))
                                 for u in members}, "candidates": candidates, "required_metrics": required,
                   "root": root, "onset_at": min(old.get("onset_at", onset), onset),
                   "severity": max(evidence[u]["severity"] for u in group),
                   "types": sorted(set(old.get("types", [])) | {
                       k for u in group for k, m in evidence[u]["metrics"].items() if m["persistent"]}
                       | {s["reason"] for u in group for s in evidence[u]["lifecycle"]}),
                   "edges": [list(e) for e in edges if e[0] in members or e[1] in members],
                   "node_names": {u: n["name"] for u, n in nodes.items()},
                   "coverage": result["coverage"], "limitations": result["limitations"],
                   "fingerprint": fingerprint}
        if old.get("candidates") != candidates:
            session.add(IncidentRanking(incident_id=match.id, timestamp=now,
                                        ranking={"candidates": candidates}))
        if old.get("fingerprint") != fingerprint:
            session.add(IncidentObservation(incident_id=match.id, timestamp=now, evidence=compact))
        match.payload = payload
        match.last_seen = max(match.last_seen, observed) if old.get("fingerprint") else observed
        match.healthy_count = 0
        match.recovery_at = None
        transition(session, match, "Ongoing", now, "Persistent anomaly observed")
        touched.add(match.id)
    for incident in active:
        if incident.id not in touched:
            count_before = incident.healthy_count
            recover(session, incident, evidence, cfg, now)
            if count_before and not incident.healthy_count and incident.status == "Recovering":
                incident.recovery_at = None
                transition(session, incident, "Ongoing", now, "Recovery evidence interrupted")


def cycle():
    deadline = time.monotonic() + settings.monitoring_cycle_budget
    with Session.begin() as session:
        if not session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK}):
            return
        cfg = config(session)
        if not cfg.enabled:
            return
        context = session.scalar(select(Connection.context).limit(1))
        if not context:
            raise RuntimeError("Select a cluster context")
        prom = session.get(PrometheusConfig, 1)
        trace = session.get(TracingConfig, 1)
        baselines = {}
        for b in baseline_rows(session, context):
            baselines.setdefault(b.workload_uid, {})[b.metric] = b.summary
        now = time.time()
        prepared = investigation.prepare(context, trace.endpoint if trace else None, now,
                                         prom.endpoint if prom else None, True)
        namespaces = cfg.namespaces or sorted({w["namespace"] for w in prepared[0]["workloads"]})
        if len(namespaces) > 100:
            raise RuntimeError("Select at most 100 namespaces")
        combined = {"observations": {}, "nodes": [], "verified_edges": [], "candidates": [],
                    "coverage": {"namespaces": len(namespaces)}, "limitations": [],
                    "suspected_roots": [], "telemetry_states": {}}
        # One namespace at a time; investigation limits telemetry collection to four threads.
        metric_cache = {}
        for namespace in namespaces:
            if time.monotonic() > deadline:
                raise TimeoutError("Monitoring cycle exceeded its cooperative time budget")
            result = investigation.run(context, namespace, rca.DEFAULT_METHOD,
                prom.endpoint if prom else None, trace.endpoint if trace else None,
                baselines, now=now, include_observations=True, prepared=prepared, metric_cache=metric_cache)
            if time.monotonic() > deadline:
                raise TimeoutError("Monitoring cycle exceeded its cooperative time budget")
            scoped = {n["uid"] for n in result["nodes"] if n["namespace"] == namespace}
            combined["observations"].update({u: e for u, e in result["observations"].items() if u in scoped})
            combined["nodes"].extend(n for n in result["nodes"] if n["uid"] in scoped)
            combined["candidates"].extend(result["candidates"])
            combined["suspected_roots"].extend(result["suspected_roots"])
            combined["telemetry_states"].update({u: v for u, v in result["telemetry_states"].items()
                                                 if u in scoped})
            combined["coverage"][namespace] = result["coverage"]
            combined.setdefault("analysis_statuses", {})[namespace] = result["status"]
            combined["verified_edges"].extend(result["verified_edges"])
            combined["limitations"].extend(result["limitations"])
        combined["cluster_uid"] = prepared[0].get("cluster_uid")
        combined["verified_edges"] = sorted(set(combined["verified_edges"]))
        combined["limitations"] = sorted(set(combined["limitations"]))
        from . import validation_evidence

        validation_evidence.capture(now, combined)
        apply_observation(session, context, combined, cfg, now)
        from . import notifications
        try:
            with session.begin_nested():
                notifications.enqueue(session, context, now)
        except Exception:
            log.error("Notification enqueue failed")
        by_uid = {n["uid"]: n for n in combined["nodes"]}
        recovering = {u for i in session.scalars(select(Incident).where(
            Incident.context == context, Incident.status == "Recovering"))
                      for u in i.payload.get("members", [])}
        cfg.snapshot = {u: {"state": "Recovering" if u in recovering else health(e), "severity": e["severity"], "metrics": e["metrics"],
                            **by_uid[u]} for u, e in combined["observations"].items()}
        statuses = list(combined.get("analysis_statuses", {}).values())
        from .collection_cache import monitoring_cache

        cfg.cycle_summary = {
            "collection_freshness": monitoring_cache.freshness(now),
            "analysis_status": ("localized" if "localized" in statuses else
                "no_anomalies" if statuses and all(s == "no_anomalies" for s in statuses)
                else "insufficient_evidence"),
            "cluster_uid": combined["cluster_uid"],
            "namespace_statuses": combined.get("analysis_statuses", {}),
            "telemetry_states": combined["telemetry_states"],
            "topology_state": prepared[3], "coverage": combined["coverage"],
            "limitations": combined["limitations"],
        }
        cfg.last_success = time.time()
        cfg.last_error = None

    return True


def recorded_cycle(worker_id):
    """Commit start separately so an interrupted process leaves durable evidence."""
    started = time.time()
    cycle_id = str(uuid4())
    with Session.begin() as s:
        cfg = s.get(MonitoringConfig, 1)
        if not cfg or not cfg.enabled:
            return
        if not s.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK}):
            return
        context = s.scalar(select(Connection.context).limit(1))
        s.execute(
            MonitoringCycle.__table__.update().where(MonitoringCycle.status == "running")
            .values(status="interrupted", error="Previous worker stopped before recording completion")
        )
        s.add(MonitoringCycle(id=cycle_id, worker_id=worker_id, started_at=started,
                              status="running", context=context))
    monotonic = time.monotonic()
    status, error = "completed", None
    try:
        if not cycle():
            status = "skipped"
    except Exception as exc:
        status, error = "failed", type(exc).__name__
        raise
    finally:
        with Session.begin() as s:
            row = s.get(MonitoringCycle, cycle_id)
            row.finished_at = time.time()
            row.elapsed_seconds = time.monotonic() - monotonic
            row.status, row.error = status, error
            cfg = s.get(MonitoringConfig, 1)
            if cfg:
                prune_cycles(s, started, cfg.retention_days)
                from . import notifications
                try:
                    with s.begin_nested():
                        notifications.prune(s, started, notifications.retention(s))
                except Exception:
                    log.error("Retention maintenance failed")


def prune_cycles(session, now, retention_days):
    session.execute(MonitoringCycle.__table__.delete().where(
        MonitoringCycle.started_at < now - retention_days * 86400,
        MonitoringCycle.status != "running"))


def next_delay(interval, elapsed, failures):
    return (min(120, 15 * 2 ** min(failures - 1, 3)) if failures else
            max(0.01, interval - elapsed))

def acquire_leader():
    connection = engine.connect()
    try:
        acquired = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK + 1})
        connection.commit()
        if acquired:
            return connection
        connection.close()
        return None
    except Exception:
        connection.close()
        raise


def release_leader(connection):
    try:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK + 1})
        connection.commit()
    except Exception:
        connection.invalidate()
        raise
    finally:
        connection.close()


async def worker(stop):
    leader = None
    worker_id = str(uuid4())
    failures = 0
    try:
        while not stop.is_set():
            started = time.monotonic()
            interval = 15
            try:
                if leader is None:
                    leader = await asyncio.to_thread(acquire_leader)
                if leader is not None:
                    # Detect a broken connection before running another cycle.
                    await asyncio.to_thread(leader.execute, text("SELECT 1"))
                    await asyncio.to_thread(leader.commit)
                    await asyncio.to_thread(recorded_cycle, worker_id)
                    with Session() as s:
                        cfg = s.get(MonitoringConfig, 1)
                        interval = cfg.interval if cfg else 15
                failures = 0
            except Exception as exc:
                failures += 1
                log.exception("Monitoring cycle failed")
                if leader is not None:
                    try:
                        await asyncio.to_thread(release_leader, leader)
                    except Exception:
                        log.exception("Could not release monitoring lock")
                    leader = None
                try:
                    with Session.begin() as s:
                        cfg = config(s)
                        if isinstance(exc, investigation.ClusterUnavailable):
                            from . import kube
                            detail = kube.error_details(exc.__cause__ or exc)
                            message = detail["message"] + " " + detail["action"]
                        elif isinstance(exc, RuntimeError):
                            message = str(exc)
                        else:
                            message = type(exc).__name__ + ": monitoring cycle failed"
                        cfg.last_error = message[:512]
                except Exception:
                    log.exception("Monitoring status unavailable")
            try:
                delay = next_delay(interval, time.monotonic() - started, failures)
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except TimeoutError:
                pass
    finally:
        if leader is not None:
            await asyncio.to_thread(release_leader, leader)
