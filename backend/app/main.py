import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, Field
from sqlalchemy import text

from . import kube
from .db import Connection, Session, engine

logging.basicConfig(level=logging.INFO, format='{"level":"%(levelname)s","message":"%(message)s"}')


@asynccontextmanager
async def lifespan(app):
    yield
    engine.dispose()


app = FastAPI(title="TraceMesh", lifespan=lifespan)


@app.exception_handler(ApiException)
async def kube_error(request, exc):
    detail = kube.error_details(exc)
    return JSONResponse(status_code=detail["status"], content={"detail": detail})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT context FROM connections LIMIT 1"))
    except Exception:
        raise HTTPException(503, "Database or migration unavailable") from None
    return {"status": "ready"}


@app.get("/contexts")
def contexts():
    return {"contexts": kube.contexts()}


class Selection(BaseModel):
    context: str = Field(min_length=1, max_length=255)


@app.put("/connection")
def connect(selection: Selection):
    if selection.context not in kube.contexts():
        raise HTTPException(404, "Unknown local context")
    health = kube.probe(selection.context)
    if health["state"] not in ("healthy", "limited"):
        raise HTTPException(health.get("status", 503), health)
    try:
        with Session.begin() as session:
            session.merge(Connection(context=selection.context))
            session.execute(
                text("DELETE FROM connections WHERE context <> :context"),
                {"context": selection.context},
            )
    except Exception:
        raise HTTPException(503, "Could not save the cluster connection to PostgreSQL") from None
    return {"context": selection.context}


@app.get("/connection")
def connection():
    with Session() as session:
        row = session.query(Connection).first()
        return {"context": row.context if row else None}


@app.get("/discovery")
def discovery(namespace: str | None = None):
    if namespace and (len(namespace) > 63 or not namespace.replace("-", "").isalnum()):
        raise HTTPException(400, "Invalid namespace")
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    if not context:
        raise HTTPException(409, "Select a context first")
    try:
        return kube.discover(context, namespace)
    except ApiException:
        raise
    except Exception as exc:
        detail = kube.error_details(exc)
        raise HTTPException(detail["status"], detail) from None


@app.get("/permissions")
def permissions(namespace: str | None = None):
    from .permissions import preflight

    if namespace and (len(namespace) > 63 or not namespace.replace("-", "").isalnum()):
        raise HTTPException(400, "Invalid namespace")
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    if not context:
        raise HTTPException(409, "Select a context first")
    try:
        return {"permissions": preflight(context, namespace)}
    except Exception:
        raise HTTPException(502, "Unable to check Kubernetes permissions") from None


class PrometheusEndpoint(BaseModel):
    endpoint: str = Field(min_length=1, max_length=512)


def configured_prometheus():
    from .db import PrometheusConfig

    with Session() as session:
        row = session.get(PrometheusConfig, 1)
        return row.endpoint if row else None


@app.get("/prometheus")
def prometheus_health():
    import httpx

    from . import prometheus

    endpoint = configured_prometheus()
    if not endpoint:
        return {"endpoint": None, "state": "not_configured", "series": {}}
    try:
        series = prometheus.discover(endpoint)
        return {"endpoint": endpoint, "state": "healthy", "series": series}
    except (httpx.HTTPError, ValueError, KeyError):
        return {"endpoint": endpoint, "state": "unavailable", "series": {}}


@app.put("/prometheus")
def configure_prometheus(config: PrometheusEndpoint):
    import httpx

    from . import prometheus
    from .db import PrometheusConfig

    try:
        endpoint = prometheus.validate_endpoint(config.endpoint)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    try:
        series = prometheus.discover(endpoint)
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, "Prometheus connection or query failed") from None
    with Session.begin() as session:
        session.merge(PrometheusConfig(id=1, endpoint=endpoint))
    return {"endpoint": endpoint, "state": "healthy", "series": series}


@app.delete("/prometheus")
def disconnect_prometheus():
    from .db import PrometheusConfig

    with Session.begin() as session:
        row = session.get(PrometheusConfig, 1)
        if row:
            session.delete(row)
    return {"state": "not_configured"}


@app.get("/workloads/{uid}/history")
def workload_history(uid: str, namespace: str, range_seconds: int = 3600):
    import time

    from . import prometheus

    if range_seconds not in (900, 3600, 21600, 86400):
        raise HTTPException(400, "Unsupported time range")
    if len(namespace) > 63 or not namespace.replace("-", "").isalnum():
        raise HTTPException(400, "Invalid namespace")
    endpoint = configured_prometheus()
    if not endpoint:
        return {"source": "prometheus", "state": "not_configured", "metrics": {}}
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    if not context:
        raise HTTPException(409, "Select a cluster context first")
    try:
        discovery = kube.discover(context, namespace)
    except Exception as exc:
        detail = kube.error_details(exc)
        raise HTTPException(detail["status"], detail) from None
    workload = next((w for w in discovery["workloads"] if w["uid"] == uid), None)
    if not workload:
        raise HTTPException(404, "Workload not found")
    pods = [p["name"] for p in workload["pods"]]
    metrics = prometheus.history(endpoint, namespace, pods, range_seconds, int(time.time()))
    state = (
        "available"
        if any(m["state"] == "available" for m in metrics.values())
        else ("error" if any(m["state"] == "error" for m in metrics.values()) else "unavailable")
    )
    return {"source": "prometheus", "state": state, "metrics": metrics}


def tracing_endpoint():
    from .db import TracingConfig

    with Session() as session:
        row = session.get(TracingConfig, 1)
        return row.endpoint if row else None


@app.get("/tracing")
def tracing_health():
    import httpx

    from .tracing import jaeger_get

    endpoint = tracing_endpoint()
    if not endpoint:
        return {"endpoint": None, "state": "not_configured", "services": []}
    try:
        services = jaeger_get(endpoint, "/api/services")
        return {"endpoint": endpoint, "state": "healthy", "services": services}
    except (httpx.HTTPError, ValueError, KeyError):
        return {"endpoint": endpoint, "state": "unavailable", "services": []}


@app.put("/tracing")
def configure_tracing(config: PrometheusEndpoint):
    import httpx

    from .db import TracingConfig
    from .prometheus import validate_endpoint
    from .tracing import jaeger_get

    try:
        endpoint = validate_endpoint(config.endpoint)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    try:
        services = jaeger_get(endpoint, "/api/services")
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, "Jaeger connection failed") from None
    with Session.begin() as session:
        session.merge(TracingConfig(id=1, endpoint=endpoint))
    return {"endpoint": endpoint, "state": "healthy", "services": services}


@app.delete("/tracing")
def disconnect_tracing():
    from .db import TracingConfig

    with Session.begin() as session:
        row = session.get(TracingConfig, 1)
        if row:
            session.delete(row)
    return {"state": "not_configured"}


@app.get("/topology")
def topology(include_infrastructure: bool = False):
    import time

    import httpx

    from .tracing import INFRASTRUCTURE_SERVICES, build_graph, fetch_traces

    endpoint = tracing_endpoint()
    empty = {"nodes": [], "edges": [], "observed_traces": 0}
    if not endpoint:
        return {**empty, "state": "not_configured"}
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    if not context:
        return {**empty, "state": "cluster_not_connected"}
    try:
        now = time.time()
        traces, coverage = fetch_traces(
            endpoint, now, exclude_infrastructure=not include_infrastructure
        )
    except (httpx.HTTPError, ValueError, KeyError):
        return {**empty, "state": "tracing_unavailable"}
    try:
        discovery = kube.topology_inventory(context)
    except Exception as exc:
        detail = kube.error_details(exc)
        return {
            **empty,
            "state": "cluster_unavailable",
            "diagnostic": detail["message"] + " " + detail["action"],
        }
    result = build_graph(traces, discovery["workloads"], now)
    if not include_infrastructure:
        hidden = {
            n["id"]
            for n in result["nodes"]
            if n["name"] in INFRASTRUCTURE_SERVICES
            or n.get("namespace") in ("kube-system", "observability-dev")
        }
        result["nodes"] = [n for n in result["nodes"] if n["id"] not in hidden]
        result["edges"] = [
            e for e in result["edges"] if e["caller"] not in hidden and e["callee"] not in hidden
        ]
    result["state"] = "available" if result["edges"] else "incomplete"
    result["diagnostic"] = (
        "No recent application traces in the 15-minute window. Send a request through an instrumented application."
        if not result["observed_traces"]
        else "No paired, verified application spans were observed in the 15-minute window."
        if not result["edges"]
        else None
    )
    if discovery["warnings"] and not result["edges"]:
        result["diagnostic"] = (
            "Kubernetes identity inventory is partial. Check read-only RBAC and retry."
        )
    result["coverage"] = {**coverage, "discovery_warnings": discovery["warnings"]}
    workloads = {w["uid"]: w for w in discovery["workloads"]}
    for node in result["nodes"]:
        w = workloads.get(node.get("workload_uid"))
        if w:
            node["pods"] = w["pods"]
    return result


class BaselineCapture(BaseModel):
    healthy_window_confirmed: bool
    range_seconds: int = 3600


def anomaly_workload(uid, namespace):
    if len(namespace) > 63 or not namespace.replace("-", "").isalnum():
        raise HTTPException(400, "Invalid namespace")
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    if not context:
        raise HTTPException(409, "Select a cluster context first")
    try:
        inventory = kube.discover(context, namespace)
    except Exception as exc:
        detail = kube.error_details(exc)
        raise HTTPException(detail["status"], detail) from None
    workload = next((w for w in inventory["workloads"] if w["uid"] == uid), None)
    if not workload:
        raise HTTPException(404, "Workload not found")
    return context, workload


def load_baselines(context, uid, session):
    from .db import BaselineSummary

    rows = session.query(BaselineSummary).filter_by(context=context, workload_uid=uid).all()
    return {row.metric: row.summary for row in rows}


@app.get("/workloads/{uid}/anomalies")
def workload_anomalies(uid: str, namespace: str):
    import time

    from . import anomalies, prometheus

    context, workload = anomaly_workload(uid, namespace)
    policy = anomalies.configured_policy()
    with Session() as session:
        baselines = load_baselines(context, uid, session)
    endpoint = configured_prometheus()
    now = int(time.time())
    metrics = (
        prometheus.anomaly_history(
            endpoint, namespace, [p["name"] for p in workload["pods"]], 900, now
        )
        if endpoint and workload["pods"]
        else {}
    )
    result = anomalies.detect(
        anomalies.prometheus_series(metrics),
        baselines,
        now,
        anomalies.workload_signals(workload),
        policy,
    )
    return {
        **result,
        "source": "prometheus_and_kubernetes",
        "telemetry_state": "not_configured"
        if not endpoint
        else "available"
        if any(m["status"] not in ("missing", "stale") for m in result["metrics"].values())
        else "unavailable",
        "baselines": baselines,
    }


@app.post("/workloads/{uid}/baselines")
def capture_baselines(uid: str, namespace: str, capture: BaselineCapture):
    import time

    from . import anomalies, prometheus
    from .db import BaselineSummary

    if not capture.healthy_window_confirmed:
        raise HTTPException(400, "Confirm the entire window is healthy before capture")
    if capture.range_seconds not in (900, 3600, 21600, 86400):
        raise HTTPException(400, "Unsupported time range")
    context, workload = anomaly_workload(uid, namespace)
    endpoint = configured_prometheus()
    if not endpoint or not workload["pods"]:
        raise HTTPException(409, "Prometheus and workload pods are required")
    now = int(time.time())
    metrics = prometheus.anomaly_history(
        endpoint, namespace, [p["name"] for p in workload["pods"]], capture.range_seconds, now
    )
    series = anomalies.prometheus_series(metrics)
    with Session.begin() as session:
        # Serialize captures for this workload, including its first baseline.
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": context + "/" + uid}
        )
        existing = load_baselines(context, uid, session)
        try:
            summaries = anomalies.prepare_baselines(
                series,
                existing,
                now,
                anomalies.workload_signals(workload),
                anomalies.configured_policy(),
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        for name, summary in summaries.items():
            session.merge(
                BaselineSummary(
                    context=context, workload_uid=uid, metric=name, summary=summary, captured_at=now
                )
            )
    return {"baselines": summaries}


class InvestigationRequest(BaseModel):
    namespace: str | None = None
    algorithm: str = "anomaly_topology"


@app.get("/rca/algorithms")
def rca_algorithms():
    from .rca import DEFAULT_METHOD, METHODS

    return {
        "default": DEFAULT_METHOD,
        "algorithms": [
            {"id": name, "weights": dict(zip(("A", "P", "T"), weights))}
            for name, weights in METHODS.items()
        ],
    }


def candidate_summary(candidate):
    return {k: v for k, v in candidate.items() if k not in ("charts", "evidence")}


@app.post("/rca/investigations")
def run_investigation(request: InvestigationRequest):
    from . import investigation, rca

    if request.algorithm not in rca.METHODS:
        raise HTTPException(400, "Unsupported RCA algorithm")
    if request.namespace is not None and (
        len(request.namespace) > 63 or not request.namespace.replace("-", "").isalnum()
    ):
        raise HTTPException(400, "Invalid namespace")
    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
        if not context:
            raise HTTPException(409, "Select a cluster context first")
        from .db import BaselineSummary

        baselines = {}
        for b in session.query(BaselineSummary).filter_by(context=context).all():
            baselines.setdefault(b.workload_uid, {})[b.metric] = b.summary
    try:
        result = investigation.run(
            context,
            request.namespace,
            request.algorithm,
            configured_prometheus(),
            tracing_endpoint(),
            baselines,
        )
    except investigation.ClusterUnavailable:
        raise HTTPException(502, "Cluster discovery unavailable") from None
    key = investigation.save_snapshot(result)
    return {"id": key, **result, "candidates": [candidate_summary(c) for c in result["candidates"]]}


def investigation_snapshot(key):
    from .investigation import get_snapshot

    result = get_snapshot(key)
    if result is None:
        raise HTTPException(404, "Investigation expired or not found")
    return result


@app.get("/rca/investigations/{key}/candidates")
def investigation_candidates(key: str):
    result = investigation_snapshot(key)
    return {
        "algorithm": result["algorithm"],
        "candidates": [candidate_summary(c) for c in result["candidates"]],
    }


@app.get("/rca/investigations/{key}/candidates/{uid}")
def investigation_evidence(key: str, uid: str):
    result = investigation_snapshot(key)
    candidate = next((c for c in result["candidates"] if c["uid"] == uid), None)
    if candidate is None:
        raise HTTPException(404, "Candidate not found")
    return candidate


@app.get("/integrations")
def integration_health():
    from . import integrations

    with Session() as session:
        row = session.query(Connection).first()
        context = row.context if row else None
    return {
        "context": context,
        "integrations": integrations.health(context, configured_prometheus(), tracing_endpoint()),
    }
