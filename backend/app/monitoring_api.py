"""Read-only incident views and monitoring controls."""
import asyncio
import hashlib
import json
import re
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from . import anomalies, monitoring
from .db import (
    Incident,
    IncidentObservation,
    IncidentRanking,
    IncidentTransition,
    Session,
)

router = APIRouter()


class MonitoringSettings(BaseModel):
    interval: int = Field(15, ge=15, le=300)
    namespaces: list[str] = Field(default_factory=list, max_length=100)
    recovery_count: int = Field(3, ge=1, le=20)
    retention_days: int = Field(30, ge=1, le=365)

    @field_validator("namespaces")
    @classmethod
    def valid_namespaces(cls, values):
        if any(not re.fullmatch(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", v) for v in values):
            raise ValueError("Invalid Kubernetes namespace")
        return sorted(set(values))


def config_view(c):
    return {k: getattr(c, k) for k in ("enabled", "interval", "namespaces", "recovery_count",
            "retention_days", "last_success", "last_error", "snapshot", "cycle_summary")}


def incident_view(i):
    return {k: getattr(i, k) for k in ("id", "context", "namespace", "status", "detected_at",
            "last_seen", "recovery_at", "resolved_at", "healthy_count", "payload")}


def snapshot():
    with Session.begin() as s:
        c = monitoring.config(s)
        incidents = list(s.scalars(select(Incident).order_by(Incident.detected_at.desc()).limit(200)))
        return {"monitoring": config_view(c), "incidents": [incident_view(i) for i in incidents]}


@router.get("/monitoring")
def monitoring_status():
    return snapshot()


@router.get("/monitoring/policy")
def detection_policy():
    policy = anomalies.configured_policy()
    return {"profile": anomalies.profile_config(), "metric_consecutive": {
                k: policy.required(k) for k in anomalies.RULES},
            "z_threshold": policy.z_threshold, "min_samples": policy.min_samples,
            "consecutive": policy.consecutive, "max_age_seconds": policy.max_age,
            "max_gap_seconds": policy.max_gap,
            "variance_floors": {k: policy.floor(k) for k in anomalies.RULES},
            "minimum_deviations": {k: policy.delta(k) for k in anomalies.RULES}}


@router.put("/monitoring")
def settings(body: MonitoringSettings):
    with Session.begin() as s:
        c = monitoring.config(s)
        for key, value in body.model_dump().items():
            setattr(c, key, value)
        return config_view(c)


@router.post("/monitoring/{action}")
def control(action: str):
    if action not in ("start", "pause", "resume"):
        raise HTTPException(404, "Unknown monitoring action")
    with Session.begin() as s:
        c = monitoring.config(s)
        c.enabled = action != "pause"
        return config_view(c)


@router.get("/incidents")
def incidents(status: str | None = None, search: str = ""):
    with Session() as s:
        query = select(Incident).order_by(Incident.detected_at.desc()).limit(500)
        if status == "active":
            query = select(Incident).where(Incident.status.in_(monitoring.ACTIVE)).order_by(
                Incident.detected_at.desc()).limit(500)
        elif status == "resolved":
            query = select(Incident).where(Incident.status == "Resolved").order_by(
                Incident.detected_at.desc()).limit(500)
        elif status:
            raise HTTPException(400, "Status must be active or resolved")
        rows = [incident_view(i) for i in s.scalars(query)]
        return {"incidents": [i for i in rows if search.lower() in json.dumps(i).lower()]}


@router.get("/incidents/{incident_id}")
def incident_detail(incident_id: str, limit: int = 100, offset: int = 0):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "Invalid history page")
    with Session() as s:
        i = s.get(Incident, incident_id)
        if not i:
            raise HTTPException(404, "Incident not found")
        more = {}
        def history(model, field):
            rows = list(s.scalars(select(model).where(model.incident_id == incident_id)
                             .order_by(model.timestamp, model.id).offset(offset).limit(limit + 1)))
            more[field] = len(rows) > limit
            return [{"timestamp": r.timestamp, **(
                getattr(r, field) if field != "status" else
                {"status": r.status, "previous": r.previous, "reason": r.reason})} for r in rows[:limit]]
        return {**incident_view(i), "observations": history(IncidentObservation, "evidence"),
                "rankings": history(IncidentRanking, "ranking"),
                "transitions": history(IncidentTransition, "status"),
                "history_page": {"offset": offset, "limit": limit, "has_more": any(more.values())}}


def event_parts(data):
    monitor = data["monitoring"]
    return {
        "monitoring": {k: v for k, v in monitor.items() if k != "snapshot"},
        "workloads": monitor["snapshot"],
        "incidents": data["incidents"],
        "anomalies": {u: w for u, w in monitor["snapshot"].items()
                      if w["state"] in ("Anomalous", "Pending anomaly")},
        "rankings": {i["id"]: i["payload"].get("candidates", []) for i in data["incidents"]},
        "recovery": {i["id"]: [i["status"], i["healthy_count"]] for i in data["incidents"]
                     if i["status"] in ("Recovering", "Resolved")},
    }


async def stream_events(request, read=snapshot, delay=2, authorized=None):
    previous = {}
    while not await request.is_disconnected():
        try:
            if authorized and not await asyncio.to_thread(authorized):
                yield "event: session_expired\ndata: {}\n\n"
                return
            data = await asyncio.to_thread(read)
            for name, value in event_parts(data).items():
                digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
                if previous.get(name) != digest:
                    previous[name] = digest
                    yield f"event: {name}\ndata: {json.dumps(value)}\n\n"
            yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            raise
        except Exception:
            yield "event: unavailable\ndata: {}\n\n"
            return
        await asyncio.sleep(delay)


_event_lock = threading.Lock()
_event_cached = None
_event_at = 0.0


def event_snapshot():
    global _event_cached, _event_at
    with _event_lock:
        now = time.monotonic()
        if _event_cached is None or now - _event_at >= 2:
            _event_cached = snapshot()
            _event_at = now
        return _event_cached


@router.get("/events")
async def events(request: Request):
    from .security import session_active
    return StreamingResponse(stream_events(request, read=event_snapshot,
                             authorized=lambda: session_active(request)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
