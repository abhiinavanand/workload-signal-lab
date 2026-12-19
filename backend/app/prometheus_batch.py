"""Per-namespace Prometheus history collection with bounded shared HTTP connections."""
import json
import math
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import httpx

from .credentials import integration_headers
from .db import settings
from .prometheus import validate_endpoint

_failures = OrderedDict()
_failure_lock = Lock()


def collect(endpoint, namespace, workload_pods, seconds, now, rate_seconds=300, extended=False):
    """Return anomaly-history shaped data, keyed by workload UID.

    Aggregate counters before computing ratios. Scrape timestamps, not query
    evaluation timestamps, identify distinct observations.
    """
    if not workload_pods:
        return {}
    endpoint = validate_endpoint(endpoint)
    pod_owner = {pod: uid for uid, pods in workload_pods.items() for pod in pods}
    if not pod_owner:
        return {uid: {} for uid in workload_pods}
    with _failure_lock:
        previous = _failures.get(endpoint)
        retry_in = max(0, previous[1] - time.monotonic()) if previous else 0
    if retry_in:
        names = ["cpu", "memory", "throughput", "error_rate", "latency"]
        if extended:
            names.append("cpu_throttled")
        units = {"cpu": "cores", "memory": "bytes", "throughput": "requests/s",
                 "error_rate": "ratio", "latency": "seconds", "cpu_throttled": "ratio"}
        return {uid: {name: {"unit": units[name], "points": [], "last_updated": None,
                             "state": "error", "retry_after_seconds": round(retry_in, 1)}
                      for name in names} for uid in workload_pods}
    ns_label, pod_label = settings.prometheus_namespace_label, settings.prometheus_pod_label
    labels = f'{ns_label}={json.dumps(namespace)},{pod_label}=~{json.dumps("|".join(sorted(pod_owner)))}'
    raw = {
        "cpu": f'container_cpu_usage_seconds_total{{{labels},container!="",container!="POD"}}',
        "memory": f'container_memory_working_set_bytes{{{labels},container!="",container!="POD"}}',
        "requests": f'http_requests_total{{{labels}}}',
        "classified": f'http_requests_total{{{labels},status!=""}}',
        "errors": f'http_requests_total{{{labels},status=~"5.."}}',
        "latency_sum": f'http_request_duration_seconds_sum{{{labels}}}',
        "latency_count": f'http_request_duration_seconds_count{{{labels}}}',
    }
    if extended:
        raw["throttled"] = f'container_cpu_cfs_throttled_periods_total{{{labels},container!="",container!="POD"}}'
        raw["periods"] = f'container_cpu_cfs_periods_total{{{labels},container!="",container!="POD"}}'
    expressions = {}
    for key, selector in raw.items():
        value = selector if key == "memory" else f"rate({selector}[{rate_seconds}s])"
        expressions[key] = f"sum by ({pod_label}) ({value} and (time() - timestamp({selector}) < 120))"
    for key in ("cpu", "memory", "requests", "classified", "latency_count") + (("throttled",) if extended else ()):
        expressions["stamp_" + key] = f"max by ({pod_label}) (timestamp({raw[key]}))"

    def unpack(body):
        out = {}
        for series in body["data"]["result"]:
            pod = series["metric"].get(pod_label)
            if pod not in pod_owner:
                continue
            for ts, value in series["values"]:
                number = float(value)
                if math.isfinite(number):
                    out[(pod, float(ts))] = number
        return out

    try:
        headers = integration_headers(endpoint, "prometheus")
    except ValueError:
        units = {"cpu": "cores", "memory": "bytes", "throughput": "requests/s",
                 "error_rate": "ratio", "latency": "seconds"}
        if extended:
            units["cpu_throttled"] = "ratio"
        return {uid: {name: {"unit": unit, "points": [], "last_updated": None, "state": "error"}
                      for name, unit in units.items()} for uid in workload_pods}

    with httpx.Client(headers=headers, timeout=8, follow_redirects=False, trust_env=False,
                      limits=httpx.Limits(max_connections=4, max_keepalive_connections=4)) as client:
        def query(item):
            key, expression = item
            try:
                response = client.get(endpoint + "/api/v1/query_range", params={
                    "query": expression, "start": now - seconds, "end": now,
                    "step": max(15, seconds // 240)})
                response.raise_for_status()
                body = response.json()
                if body.get("status") != "success":
                    raise ValueError("Prometheus query failed")
                return key, unpack(body), False
            except (httpx.HTTPError, ValueError, KeyError):
                return key, {}, True

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(query, expressions.items()))
    values = {key: data for key, data, _ in results}
    failed = {key for key, _, error in results if error}
    with _failure_lock:
        if len(failed) == len(expressions):
            count = (_failures.get(endpoint, (0, 0))[0] + 1)
            _failures[endpoint] = (count, time.monotonic() + min(120, 15 * 2 ** min(count - 1, 3)))
            _failures.move_to_end(endpoint)
            while len(_failures) > 32:
                _failures.popitem(last=False)
        else:
            _failures.pop(endpoint, None)
    specs = {
        "cpu": ("cores", ("cpu",), "cpu"),
        "memory": ("bytes", ("memory",), "memory"),
        "throughput": ("requests/s", ("requests",), "requests"),
        "error_rate": ("ratio", ("errors", "classified"), "classified"),
        "latency": ("seconds", ("latency_sum", "latency_count"), "latency_count"),
    }
    if extended:
        specs["cpu_throttled"] = ("ratio", ("throttled", "periods"), "throttled")
    output = {}
    for uid, pods in workload_pods.items():
        pod_set = set(pods)
        metrics = {}
        for name, (unit, components, stamp) in specs.items():
            if failed.intersection((*components, "stamp_" + stamp)):
                metrics[name] = {"unit": unit, "points": [], "last_updated": None, "state": "error"}
                continue
            # Sum across all pods of this workload at each evaluation time.
            sums = {}
            for component in components:
                by_time = {}
                for (pod, ts), value in values[component].items():
                    if pod in pod_set:
                        by_time[ts] = by_time.get(ts, 0.0) + value
                sums[component] = by_time
            stamps = {}
            for (pod, ts), source_time in values["stamp_" + stamp].items():
                if pod in pod_set and source_time <= now:
                    stamps[ts] = max(stamps.get(ts, 0), source_time)
            unique = {}
            for ts, source_time in sorted(stamps.items()):
                if name == "error_rate":
                    denominator = sums["classified"].get(ts)
                    value = (sums["errors"].get(ts, 0) / denominator
                             if denominator else None)
                elif name == "cpu_throttled":
                    denominator = sums["periods"].get(ts)
                    numerator = sums["throttled"].get(ts)
                    value = numerator / denominator if denominator and numerator is not None else None
                elif name == "latency":
                    denominator = sums["latency_count"].get(ts)
                    numerator = sums["latency_sum"].get(ts)
                    value = numerator / denominator if denominator and numerator is not None else None
                else:
                    value = sums[components[0]].get(ts)
                if value is not None and math.isfinite(value):
                    unique[source_time] = {"timestamp": source_time, "value": value}
            points = sorted(unique.values(), key=lambda p: p["timestamp"])
            metrics[name] = {"unit": unit, "points": points,
                             "last_updated": points[-1]["timestamp"] if points else None,
                             "state": "available" if points else "unavailable"}
        output[uid] = metrics
    return output
