"""Read-only Prometheus queries. No time series are persisted."""

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from .db import settings

# Standard metric names with Kubernetes namespace/pod labels.
SERIES = {
    "cpu": ("container_cpu_usage_seconds_total", "counter"),
    "memory": ("container_memory_working_set_bytes", "gauge"),
    "requests": ("http_requests_total", "counter"),
    "latency": ("http_request_duration_seconds_sum", "counter"),
    "latency_count": ("http_request_duration_seconds_count", "counter"),
}


def validate_endpoint(value: str) -> str:
    from .credentials import validate_origin
    origin = validate_origin(value, settings.prometheus_allowed_hosts)
    allowed = {v.strip().rstrip("/") for v in settings.integration_allowed_origins.split(",") if v.strip()}
    if allowed and origin not in allowed:
        raise ValueError("Integration origin is not approved by the operator")
    return origin


def request(endpoint: str, path: str, params=None):
    endpoint = validate_endpoint(endpoint)
    with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
        from .credentials import integration_headers
        response = client.get(endpoint + path, params=params,
                              headers=integration_headers(endpoint, "prometheus"))
        response.raise_for_status()
        body = response.json()
    if body.get("status") != "success":
        raise ValueError("Prometheus query failed")
    return body["data"]


def instant(endpoint, expression, at=None):
    params = {"query": expression}
    if at is not None:
        params["time"] = at
    return request(endpoint, "/api/v1/query", params)["result"]


def discover(endpoint):
    def check(item):
        key, (metric, _) = item
        # Count only series with labels that can be mapped to a workload.
        values = instant(endpoint, f'count({metric}{{{settings.prometheus_namespace_label}!="",'
                         f'{settings.prometheus_pod_label}!=""}})')
        return key, bool(values)

    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(pool.map(check, SERIES.items()))


def expressions(namespace: str, pods: list[str]):
    if not pods:
        return {}
    # Kubernetes names are restricted, but escape regex and PromQL strings anyway.
    pattern = "|".join(re.escape(p) for p in pods)
    labels = (f"{settings.prometheus_namespace_label}={json.dumps(namespace)},"
              f"{settings.prometheus_pod_label}=~{json.dumps(pattern)}")

    def metric(name, extra=""):
        return f"{name}{{{labels}{extra}}}"

    def rate(name, extra=""):
        raw = metric(name, extra)
        # rate handles resets. Reject stale underlying samples at each evaluation.
        return f"(rate({raw}[5m]) and (time() - timestamp({raw}) < 120))"

    cpu = rate(SERIES["cpu"][0], ',container!="",container!="POD"')
    mem = metric(SERIES["memory"][0], ',container!="",container!="POD"')
    fresh_mem = f"({mem} and (time() - timestamp({mem}) < 120))"
    requests = rate(SERIES["requests"][0])
    errors = rate(SERIES["requests"][0], ',status=~"5.."')
    classified = rate(SERIES["requests"][0], ',status!=""')
    latency_sum = rate(SERIES["latency"][0])
    latency_count = rate(SERIES["latency_count"][0])
    return {
        "cpu": (f"sum({cpu})", "cores"),
        "memory": (f"sum({fresh_mem})", "bytes"),
        "throughput": (f"sum({requests})", "requests/s"),
        # Do not invent zero errors when the status label is missing.
        "error_rate": (f"(sum({errors}) or (0 * sum({classified}))) / sum({classified})", "ratio"),
        "latency": (f"sum({latency_sum}) / sum({latency_count})", "seconds"),
    }


def history(endpoint, namespace, pods, seconds, now):
    def query(item):
        key, (expression, unit) = item
        try:
            data = request(
                endpoint,
                "/api/v1/query_range",
                {
                    "query": expression,
                    "start": now - seconds,
                    "end": now,
                    "step": max(15, seconds // 240),
                },
            )
            points = []
            for series in data["result"]:
                for timestamp, value in series.get("values", []):
                    number = float(value)
                    if math.isfinite(number):
                        points.append({"timestamp": timestamp, "value": number})
            points.sort(key=lambda p: p["timestamp"])
            return key, {
                "unit": unit,
                "points": points,
                "last_updated": points[-1]["timestamp"] if points else None,
                "state": "available" if points else "unavailable",
            }
        except (httpx.HTTPError, ValueError, KeyError):
            return key, {"unit": unit, "points": [], "last_updated": None, "state": "error"}

    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(pool.map(query, expressions(namespace, pods).items()))


def anomaly_history(endpoint, namespace, pods, seconds, now):
    """Attach actual scrape timestamps so repeated query evaluations count only once."""
    metrics = history(endpoint, namespace, pods, seconds, now)
    if not pods:
        return metrics
    pattern = "|".join(re.escape(p) for p in pods)
    labels = (f"{settings.prometheus_namespace_label}={json.dumps(namespace)},"
              f"{settings.prometheus_pod_label}=~{json.dumps(pattern)}")
    names = {
        "cpu": ("container_cpu_usage_seconds_total", ',container!="",container!="POD"'),
        "memory": ("container_memory_working_set_bytes", ',container!="",container!="POD"'),
        "throughput": ("http_requests_total", ""),
        "error_rate": ("http_requests_total", ',status!=""'),
        "latency": ("http_request_duration_seconds_count", ""),
    }

    def attach(item):
        key, (name, extra) = item
        metric = metrics.get(key, {})
        if not metric.get("points"):
            return
        try:
            data = request(
                endpoint,
                "/api/v1/query_range",
                {
                    "query": f"max(timestamp({name}{{{labels}{extra}}}))",
                    "start": now - seconds,
                    "end": now,
                    "step": max(15, seconds // 240),
                },
            )
            times = {
                float(t): float(v)
                for s in data["result"]
                for t, v in s["values"]
                if math.isfinite(float(v))
            }
            unique = {}
            for point in metric["points"]:
                source_time = times.get(float(point["timestamp"]))
                if source_time is not None and source_time <= now:
                    unique[source_time] = {"timestamp": source_time, "value": point["value"]}
            metric["points"] = sorted(unique.values(), key=lambda p: p["timestamp"])
            metric["last_updated"] = max(unique) if unique else None
            if not unique:
                metric["state"] = "unavailable"
        except (httpx.HTTPError, ValueError, KeyError):
            metric.update(points=[], last_updated=None, state="error")

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(attach, names.items()))
    return metrics


def detection_history(endpoint, namespace, pods, seconds, now):
    from . import anomalies, prometheus_batch
    profile = anomalies.profile_config()
    if (not profile["experimental"] and not settings.anomaly_extended_metrics
            and settings.prometheus_namespace_label == "namespace"
            and settings.prometheus_pod_label == "pod"):
        return anomaly_history(endpoint, namespace, pods, seconds, now)
    return prometheus_batch.collect(endpoint, namespace, {"workload": pods}, seconds, now,
                                    profile["rate_seconds"], settings.anomaly_extended_metrics)["workload"]
