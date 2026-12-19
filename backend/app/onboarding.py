"""Read-only onboarding diagnostics and an optional manifest preview."""
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import anomalies, integrations, kube, prometheus, rca, tracing
from .db import (
    BaselineCaptureAttempt,
    Connection,
    MonitoringCycle,
    PrometheusConfig,
    Session,
    TracingConfig,
    baseline_rows,
    settings,
)

router = APIRouter()
MAX_WORKLOADS = 30


def configuration():
    with Session() as s:
        c = s.scalar(select(Connection.context).limit(1))
        p = s.get(PrometheusConfig, 1)
        t = s.get(TracingConfig, 1)
        return c, p.endpoint if p else None, t.endpoint if t else None


def metric_readiness(endpoint, workload, now):
    names = {"cpu": "container_cpu_usage_seconds_total",
             "memory": "container_memory_working_set_bytes", "throughput": "http_requests_total",
             "error_rate": "http_requests_total", "latency": "http_request_duration_seconds_count"}
    pods = [p["name"] for p in workload["pods"]]
    if not endpoint or not pods:
        return {k: {"state": "not_configured" if not endpoint else "unavailable"} for k in names}
    expressions = prometheus.expressions(workload["namespace"], pods)
    pattern = "|".join(re.escape(p) for p in pods)
    labels = f"namespace={json.dumps(workload['namespace'])},pod=~{json.dumps(pattern)}"
    result = {}
    for key, metric in names.items():
        extra = ',container!="",container!="POD"' if key in ("cpu", "memory") else (
            ',status!=""' if key == "error_rate" else "")
        try:
            values = prometheus.instant(endpoint, expressions[key][0])
            stamps = prometheus.instant(endpoint, f"max(timestamp({metric}{{{labels}{extra}}}))")
            value = float(values[0]["value"][1]) if values else None
            stamp = float(stamps[0]["value"][1]) if stamps else None
            valid = value is not None and stamp is not None and math.isfinite(value) and math.isfinite(stamp)
            state = ("stale" if valid and now - stamp > anomalies.configured_policy().max_age
                     else "healthy" if valid and stamp <= now else "unavailable")
            result[key] = {"state": state, "value": value if valid else None,
                           "timestamp": stamp if valid else None, "unit": expressions[key][1]}
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            result[key] = {"state": "unavailable"}
    return result


@router.get("/onboarding/readiness")
def readiness(namespace: str | None = None):
    if namespace and not re.fullmatch(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", namespace):
        raise HTTPException(422, "Invalid namespace")
    context, prom, jaeger = configuration()
    health = integrations.health(context, prom, jaeger)
    result = {"context": context, "integrations": health, "namespaces": [], "workloads": [],
              "metrics_server": "unknown", "trace": {"state": "not_configured" if not jaeger else "unknown"},
              "limitations": []}
    result["capabilities"] = {"resource_workloads": 0, "http_workloads": 0,
        "detector_ready_workloads": 0, "verified_dependency_edges": 0}
    if not context:
        return result
    try:
        inventory = kube.discover(context, namespace)
    except Exception as exc:
        result["limitations"].append(kube.error_details(exc)["message"])
        return result
    result["namespaces"] = inventory["namespaces"]
    result["metrics_server"] = inventory["metrics_status"]
    result["limitations"].extend(inventory["warnings"])
    workloads = inventory["workloads"]
    graph = None
    if jaeger:
        try:
            traces, coverage = tracing.fetch_traces(jaeger, time.time(), 900)
            now = time.time()
            fresh = [t for t in traces if any(
                now - 900 <= s.get("startTime", 0) / 1_000_000 <= now for s in t.get("spans", []))]
            topology = tracing.build_graph(fresh, workloads, now, 900)
            graph = rca.verified_graph(topology, now, 900)
            result["trace"] = {"state": ("healthy" if graph.number_of_nodes() else
                "limited" if fresh else "stale" if traces else "unavailable"),
                "observed_traces": len(traces), "fresh_traces": len(fresh), "verified_edges": graph.number_of_edges(),
                "verified_workloads": graph.number_of_nodes(), "coverage": coverage}
        except (httpx.HTTPError, ValueError, KeyError):
            result["trace"] = {"state": "unavailable"}
    with Session() as s:
        baselines = {(b.workload_uid, b.metric): b for b in baseline_rows(s, context)}
        attempts = list(s.scalars(select(BaselineCaptureAttempt).where(
            BaselineCaptureAttempt.context == context, BaselineCaptureAttempt.outcome == "rejected")
            .order_by(BaselineCaptureAttempt.timestamp.desc()).limit(100)))
    now = time.time()

    def collect(w):
        metrics = metric_readiness(prom, w, now)
        baseline_rows = {}
        for name, rule in anomalies.RULES.items():
            b = baselines.get((w["uid"], name))
            summary = b.summary if b else {}
            source = {"cpuMillicores": "cpu", "memoryMb": "memory", "latencyMs": "latency",
                      "errorRate": "error_rate", "throughputRps": "throughput"}.get(name)
            obs = metrics.get(source, {})
            factor = {"cpuMillicores": 1000, "memoryMb": 1 / 1024**2, "latencyMs": 1000}.get(name, 1)
            baseline_rows[name] = {"unit": rule.unit, "count": summary.get("count", 0),
                "mean": summary.get("mean"), "std": summary.get("std"),
                "effective_std_floor": anomalies.configured_policy().floor(name),
                "effective_std": max(summary["std"], anomalies.configured_policy().floor(name))
                    if summary.get("std") is not None else None,
                "ready": bool(summary.get("sufficient") and summary.get("count", 0) >= settings.anomaly_min_samples),
                "captured_at": b.captured_at if b else None,
                "latest": obs.get("value") * factor if obs.get("value") is not None else None,
                "timestamp": obs.get("timestamp"), "observation_state": obs.get("state", "unavailable")}
        return {"uid": w["uid"], "name": w["name"], "namespace": w["namespace"],
                "identity": "verified" if graph is not None and w["uid"] in graph else "unverified",
                "metrics": metrics, "baselines": baseline_rows,
                "rejected_captures": [{"timestamp": a.timestamp, "reason": a.reason,
                    "counts": a.rejected_counts} for a in attempts if a.workload_uid == w["uid"]]}

    if len(workloads) > MAX_WORKLOADS:
        result["limitations"].append(f"Readiness limited to {MAX_WORKLOADS} of {len(workloads)} workloads. Select a namespace.")
    with ThreadPoolExecutor(max_workers=4) as pool:
        result["workloads"] = list(pool.map(collect, sorted(workloads, key=lambda w: (w["namespace"], w["name"]))[:MAX_WORKLOADS]))
    rows = result["workloads"]
    result["capabilities"] = {
        "resource_workloads": sum(any(w["metrics"][k]["state"] == "healthy" for k in ("cpu", "memory")) for w in rows),
        "http_workloads": sum(any(w["metrics"][k]["state"] == "healthy" for k in ("throughput", "error_rate", "latency")) for w in rows),
        "detector_ready_workloads": sum(any(b["ready"] and b["observation_state"] == "healthy"
            for b in w["baselines"].values()) for w in rows),
        "verified_dependency_edges": result["trace"].get("verified_edges", 0),
    }
    return result


@router.get("/monitoring/cycles")
def cycles(limit: int = 50):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "Limit must be between 1 and 500")
    with Session() as s:
        rows = s.scalars(select(MonitoringCycle).order_by(MonitoringCycle.started_at.desc()).limit(limit))
        return {"cycles": [{k: getattr(r, k) for k in
                ("id", "worker_id", "started_at", "finished_at", "elapsed_seconds", "status", "context", "error")}
                for r in rows]}


class PreviewRequest(BaseModel):
    workload_uid: str = Field(min_length=1, max_length=64)
    pod_uid: str = Field(min_length=1, max_length=64)
    container: str = Field(min_length=1, max_length=63)
    fault: str
    duration: int = Field(ge=10, le=120)
    intensity: int = Field(ge=1, le=50)


def lab_scope():
    context, namespace = settings.chaos_lab_context, settings.chaos_lab_namespace
    if not context or not re.fullmatch(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", namespace):
        return None
    return context, namespace


def preview_manifest(request, context, workload):
    scope = lab_scope()
    if not scope or (context, workload["namespace"]) != scope:
        raise ValueError("Workload is outside the configured lab scope")
    namespace = scope[1]
    pod = next((p for p in workload["pods"] if p["uid"] == request.pod_uid), None)
    if not pod or request.container not in {c["name"] for c in pod["containers"]}:
        raise ValueError("Select a current pod and container from this workload")
    if request.fault not in ("cpu", "memory"):
        raise ValueError("Only CPU and memory stress previews are supported")
    stress = ({"cpu": {"workers": 1, "load": request.intensity}} if request.fault == "cpu"
              else {"memory": {"workers": 1, "size": f"{request.intensity}MB"}})
    return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "StressChaos",
            "metadata": {"name": "local-preview-stress", "namespace": namespace},
            "spec": {"mode": "one", "duration": f"{request.duration}s",
                     "selector": {"namespaces": [namespace], "pods": {namespace: [pod["name"]]}},
                     "containerNames": [request.container], "stressors": stress}}


@router.get("/lab")
def lab_status():
    scope = lab_scope()
    return {"enabled": bool(settings.chaos_lab_preview_enabled and scope), "mode": "preview_only",
            "context": scope[0] if scope else None, "namespace": scope[1] if scope else None}


def require_lab_scope():
    scope = lab_scope()
    if not settings.chaos_lab_preview_enabled or not scope:
        raise HTTPException(403, "Development lab preview is disabled or unconfigured")
    context, _, _ = configuration()
    if context != scope[0]:
        raise HTTPException(403, "Select the configured lab context")
    return scope


@router.post("/lab/preview")
def lab_preview(request: PreviewRequest):
    context, namespace = require_lab_scope()
    try:
        inventory = kube.discover(context, namespace)
        workload = next((w for w in inventory["workloads"] if w["uid"] == request.workload_uid), None)
        if not workload:
            raise ValueError("Workload not found in the allowed namespace")
        manifest = preview_manifest(request, context, workload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"manifest": manifest, "mode": "preview_only",
            "instructions": "Verify the context and current pod identity before any separately approved manual execution. Remove only the created experiment afterward. No injection is performed here."}


@router.get("/lab/workloads")
def lab_workloads():
    context, namespace = require_lab_scope()
    inventory = kube.discover(context, namespace)
    return {"workloads": inventory["workloads"]}
