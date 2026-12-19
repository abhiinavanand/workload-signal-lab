"""One bounded healthy cycle against a disposable M10 database and test context."""
import json
import os
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app import kube, monitoring
from app.db import BaselineSummary, Connection, Incident, MonitoringConfig, Session, settings
from app.main import app
from app.security_models import NotificationRule, User


def main():
    database = make_url(settings.database_url).database or ""
    if not database.startswith("tracemesh_m10_validation_"):
        raise SystemExit("Require a disposable tracemesh_m10_validation_* database")
    context = "kind-tracemesh-test"
    if kube.contexts() != [context]:
        raise SystemExit("Require only the dedicated test context")
    with Session() as s:
        if s.scalar(select(Connection.context)) != context:
            raise SystemExit("Unexpected saved context")
        if any(s.scalar(select(func.count()).select_from(m)) for m in (User, NotificationRule, Incident)):
            raise SystemExit("Require a fresh validation database without users, rules or incidents")
        cfg = s.get(MonitoringConfig, 1)
        if cfg and cfg.enabled:
            raise SystemExit("Monitoring already enabled")
    settings.session_secret = SecretStr(secrets.token_urlsafe(48))
    settings.bootstrap_token = SecretStr(secrets.token_urlsafe(48))
    settings.cookie_secure = False
    client = TestClient(app)
    results = {"timestamp": time.time(), "context": context, "api": {}}
    for path in ("/health", "/ready", "/connection"):
        results["api"]["anonymous " + path] = client.get(path).status_code
    response = client.post("/auth/setup", json={"username": "validation-admin",
        "password": secrets.token_urlsafe(32), "token": settings.bootstrap_token.get_secret_value()})
    if response.status_code != 200:
        raise SystemExit("Disposable administrator setup failed")
    for path in ("/health", "/ready", "/discovery?namespace=demo-app", "/integrations",
                 "/monitoring/health", "/permissions?namespace=demo-app"):
        r = client.get(path)
        data = r.json()
        entry = {"status": r.status_code}
        if path.startswith("/discovery") and r.is_success:
            entry["workloads"] = [{"name": w["name"], "uid": w["uid"]} for w in data["workloads"]]
        elif path == "/integrations" and r.is_success:
            entry["states"] = {k: v["state"] for k, v in data["integrations"].items()}
        elif path.startswith("/permissions") and r.is_success:
            entry["states"] = {state: sum(p["state"] == state for p in data["permissions"])
                               for state in ("allowed", "denied", "unknown")}
        results["api"][path] = entry
    with Session.begin() as s:
        cfg = monitoring.config(s)
        cfg.namespaces = ["demo-app"]
        cfg.enabled = True
        results["baseline_rows"] = s.scalar(select(func.count()).select_from(BaselineSummary))
    started = time.monotonic()
    try:
        monitoring.recorded_cycle("m10-bounded-validation")
        with Session() as s:
            cfg = s.get(MonitoringConfig, 1)
            results["cycle"] = {"elapsed_seconds": round(time.monotonic() - started, 3),
                "analysis_status": cfg.cycle_summary.get("analysis_status"),
                "topology_state": cfg.cycle_summary.get("topology_state"),
                "workload_count": len(cfg.snapshot), "last_success": cfg.last_success,
                "last_error": cfg.last_error,
                "telemetry_states": cfg.cycle_summary.get("telemetry_states")}
    finally:
        with Session.begin() as s:
            s.get(MonitoringConfig, 1).enabled = False
    results["monitoring_restored_to_paused"] = True
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
