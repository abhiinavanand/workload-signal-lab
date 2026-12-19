"""Durable, bounded incident notification delivery."""
import asyncio
import logging
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .credentials import validate_origin
from .db import Incident, IncidentObservation, IncidentRanking, Session, settings
from .security_models import (
    AuditLog,
    Delivery,
    LoginLimit,
    NotificationCursor,
    NotificationRule,
    RetentionConfig,
    UserSession,
)

router = APIRouter()
log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def retention(s):
    row = s.get(RetentionConfig, 1)
    if row is None:
        row = RetentionConfig(id=1, observation_days=0, ranking_days=0, delivery_days=30, audit_days=90)
        s.add(row)
        s.flush()
    return row


def prune(s, now, cfg):
    for model, days in ((IncidentObservation, cfg.observation_days), (IncidentRanking, cfg.ranking_days)):
        if days:
            resolved = select(Incident.id).where(Incident.status == "Resolved",
                Incident.resolved_at.is_not(None), Incident.resolved_at < now - days * 86400)
            s.execute(delete(model).where(model.incident_id.in_(resolved)))
    s.execute(delete(Delivery).where(Delivery.status.in_(("sent", "failed")),
                                     Delivery.created_at < now - cfg.delivery_days * 86400))
    s.execute(delete(AuditLog).where(AuditLog.timestamp < now - cfg.audit_days * 86400))
    s.execute(delete(UserSession).where(UserSession.expires_at < now))
    s.execute(delete(LoginLimit).where(LoginLimit.window_start < now - 86400))


def destination(channel, name):
    value = settings.notification_destinations.get(name)
    if not value:
        raise ValueError("Destination is not configured by the operator")
    if channel == "email":
        if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", value):
            raise ValueError("Invalid email destination")
    else:
        parsed = urlsplit(value)
        origin = validate_origin(parsed.scheme + "://" + parsed.netloc, settings.notification_allowed_hosts)
        if not origin.startswith("https://") or parsed.query or parsed.fragment or not parsed.path:
            raise ValueError("Webhook destinations require HTTPS")
    return value


def event_payload(incident, kind, now):
    p = incident.payload
    root = p.get("root")
    return {"event": kind, "incident_id": incident.id, "cluster": incident.context,
            "namespace": incident.namespace, "root_cause": p.get("workloads", {}).get(root, root),
            "affected_workloads": [p.get("workloads", {}).get(u, u) for u in p.get("members", [])],
            "severity": p.get("severity"), "evidence": {"types": p.get("types", []),
            "edges": len(p.get("edges", []))}, "timestamp": now,
            "dashboard_link": settings.dashboard_url.rstrip("/") + "/?incident=" + incident.id
                              if settings.dashboard_url else None}


def enqueue(s, context, now):
    rules = list(s.scalars(select(NotificationRule).where(NotificationRule.enabled.is_(True))))
    if not rules:
        return
    incidents = s.scalars(select(Incident).where(Incident.context == context,
        (Incident.status != "Resolved") | (Incident.resolved_at >= now - 60)))
    for incident in incidents:
        p = incident.payload
        root, severity = p.get("root") or "", float(p.get("severity") or 0)
        cursor = s.get(NotificationCursor, incident.id)
        events = []
        if cursor is None:
            cursor = NotificationCursor(incident_id=incident.id, severity=severity, root=root,
                                        status=incident.status, last_events={})
            s.add(cursor)
            if incident.status != "Resolved":
                events.append("detected")
        else:
            if incident.status == "Resolved" and cursor.status != "Resolved":
                events.append("resolved")
            elif incident.status != "Resolved":
                if severity > cursor.severity + 1e-6:
                    events.append("severity_increased")
                if root != cursor.root and root:
                    events.append("root_changed")
            cursor.severity, cursor.root, cursor.status = severity, root, incident.status
        last = dict(cursor.last_events or {})
        for rule in rules:
            for kind in events:
                key = rule.id + "/" + kind
                if now - last.get(key, 0) < rule.cooldown:
                    continue
                s.add(Delivery(id=str(uuid4()), rule_id=rule.id,
                    event_key=incident.id + "/" + kind + "/" + str(int(now)), incident_id=incident.id,
                    payload=event_payload(incident, kind, now), status="pending", attempts=0,
                    next_attempt=now, created_at=now, error=""))
                last[key] = now
        cursor.last_events = last


def deliver(rule, payload):
    target = destination(rule.channel, rule.destination)
    if rule.channel == "email":
        if not settings.smtp_host or not settings.smtp_from:
            raise ValueError("SMTP is not configured")
        message = EmailMessage()
        message["From"], message["To"] = settings.smtp_from, target
        message["Subject"] = "TraceMesh incident " + payload["event"]
        import json
        message.set_content(json.dumps(payload, indent=2))
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=8) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(message)
    else:
        import json
        body = {"text": "TraceMesh incident\n" + json.dumps(payload)} if rule.channel == "slack" else payload
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.post(target, json=body)
            response.raise_for_status()


def deliver_one(now=None):
    now = time.time() if now is None else now
    with Session.begin() as s:
        row = s.scalar(select(Delivery).where(Delivery.status == "pending", Delivery.next_attempt <= now)
                       .order_by(Delivery.next_attempt).with_for_update(skip_locked=True).limit(1))
        if not row:
            return False
        rule = s.get(NotificationRule, row.rule_id)
        if not rule or not rule.enabled:
            row.status, row.error = "failed", "Rule disabled or removed"
            return True
        row.attempts += 1
        try:
            deliver(rule, row.payload)
            row.status, row.error = "sent", ""
        except Exception:
            row.error = "Delivery failed"
            if row.attempts >= MAX_ATTEMPTS:
                row.status = "failed"
            else:
                row.next_attempt = now + 30 * 2 ** (row.attempts - 1)
    return True


def maintain():
    with Session.begin() as s:
        prune(s, time.time(), retention(s))


async def worker(stop):
    next_maintenance = 0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_maintenance:
                try:
                    await asyncio.to_thread(maintain)
                    next_maintenance = time.monotonic() + 3600
                except Exception:
                    log.error("Retention maintenance failed")
                    next_maintenance = time.monotonic() + 300
            await asyncio.to_thread(deliver_one)
        except Exception:
            log.error("Notification worker unavailable")
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


class RuleInput(BaseModel):
    channel: Literal["email", "webhook", "slack"]
    destination: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    enabled: bool = False
    cooldown: int = Field(default=300, ge=30, le=86400)


def rule_view(r):
    return {k: getattr(r, k) for k in ("id", "channel", "destination", "enabled", "cooldown")}


@router.get("/notifications")
def rules():
    with Session() as s:
        return {"rules": [rule_view(r) for r in s.scalars(select(NotificationRule))],
                "destinations": sorted(settings.notification_destinations)}


def save_rule(body, rule_id=None):
    try:
        destination(body.channel, body.destination)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    with Session.begin() as s:
        row = s.get(NotificationRule, rule_id) if rule_id else None
        if rule_id and not row:
            raise HTTPException(404, "Rule not found")
        if not row:
            row = NotificationRule(id=str(uuid4()), **body.model_dump())
            s.add(row)
        else:
            for k, v in body.model_dump().items():
                setattr(row, k, v)
        return rule_view(row)


@router.post("/notifications", status_code=201)
def create_rule(body: RuleInput):
    return save_rule(body)


@router.put("/notifications/{rule_id}")
def update_rule(rule_id: str, body: RuleInput):
    return save_rule(body, rule_id)


@router.delete("/notifications/{rule_id}")
def delete_rule(rule_id: str):
    with Session.begin() as s:
        row = s.get(NotificationRule, rule_id)
        if not row:
            raise HTTPException(404, "Rule not found")
        s.delete(row)
    return {"ok": True}


@router.get("/notifications/deliveries")
def deliveries(limit: int = 100):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "Invalid limit")
    with Session() as s:
        return {"deliveries": [{k: getattr(r, k) for k in ("id", "incident_id", "status",
                "attempts", "created_at", "error")} for r in s.scalars(select(Delivery)
                .order_by(Delivery.created_at.desc()).limit(limit))]}


class RetentionInput(BaseModel):
    observation_days: int = Field(default=0, ge=0, le=3650)
    ranking_days: int = Field(default=0, ge=0, le=3650)
    delivery_days: int = Field(default=30, ge=7, le=3650)
    audit_days: int = Field(default=90, ge=7, le=3650)


@router.get("/retention")
def get_retention():
    with Session.begin() as s:
        r = retention(s)
        return {k: getattr(r, k) for k in RetentionInput.model_fields}


@router.put("/retention")
def set_retention(body: RetentionInput):
    with Session.begin() as s:
        r = retention(s)
        for k, v in body.model_dump().items():
            setattr(r, k, v)
    return body.model_dump()


@router.post("/retention/prune")
def prune_now():
    with Session.begin() as s:
        prune(s, time.time(), retention(s))
    return {"ok": True}


@router.get("/security/audit")
def audit_history(limit: int = 100):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "Invalid limit")
    with Session() as s:
        return {"entries": [{k: getattr(r, k) for k in ("actor", "action", "outcome",
                "timestamp", "request_id")} for r in s.scalars(select(AuditLog)
                .order_by(AuditLog.timestamp.desc()).limit(limit))]}
