"""Optional read-only workload evidence. These signals do not change RCA scores."""
import json
import math
from concurrent.futures import ThreadPoolExecutor

from kubernetes.utils.quantity import parse_quantity

from . import prometheus
from .db import settings


def snapshot(endpoint, workload, at=None):
    pods = [p["name"] for p in workload["pods"]]
    result = {}
    desired = workload.get("desired")
    available = workload.get("available")
    result["availability"] = {
        "state": "available" if desired and available is not None else "unavailable",
        "value": available / desired if desired and available is not None else None,
        "unit": "ratio", "source": "kubernetes",
    }
    result["restarts"] = {"state": "available" if pods else "unavailable",
                          "value": workload.get("restarts") if pods else None,
                          "unit": "restarts", "source": "kubernetes"}
    ready = sum(bool(p["containers"]) and p.get("ready", 0) == len(p["containers"])
                for p in workload["pods"])
    result["pod_readiness"] = {"state": "available" if pods else "unavailable",
                               "value": ready / len(pods) if pods else None,
                               "unit": "ratio", "source": "kubernetes"}
    oom = [{"pod": p["name"], "container": c["name"], **c["last_termination"]}
           for p in workload["pods"] for c in p["containers"]
           if c.get("last_termination") and c["last_termination"].get("reason") == "OOMKilled"]
    result["oom_last_terminations"] = {"state": "available" if pods else "unavailable",
                                      "value": oom if pods else None, "source": "kubernetes",
                                      "note": "Last termination records, not a complete event history"}
    if not endpoint or not pods:
        return result
    labels = (f'{settings.prometheus_namespace_label}={json.dumps(workload["namespace"])},'
              f'{settings.prometheus_pod_label}=~{json.dumps("|".join(pods))}')
    def selector(name, extra=""):
        return f"{name}{{{labels}{extra}}}"

    def rate(name, extra=""):
        raw = selector(name, extra)
        return f"(rate({raw}[5m]) and (time() - timestamp({raw}) < 120))"

    def ratio(a, b):
        return f"sum({a}) / sum({b})"

    def gauge(name, extra=""):
        raw = selector(name, extra)
        return f"sum({raw} and (time() - timestamp({raw}) < 120))"

    grpc = ',rpc_system="grpc"'
    queries = {
        "cpu_throttled": [ratio(rate("container_cpu_cfs_throttled_periods_total", ',container!="",container!="POD"'),
                                rate("container_cpu_cfs_periods_total", ',container!="",container!="POD"'))],
        "cpu_cores": [f'sum({rate("container_cpu_usage_seconds_total", ',container!="",container!="POD"')})'],
        "memory_bytes": [gauge("container_memory_working_set_bytes", ',container!="",container!="POD"')],
        "restart_rate": [f'sum({rate("kube_pod_container_status_restarts_total")})'],
        "grpc_latency": [
            ratio(rate("grpc_server_handling_seconds_sum"), rate("grpc_server_handling_seconds_count")),
            f'({ratio(rate("rpc_server_duration_milliseconds_sum", grpc), rate("rpc_server_duration_milliseconds_count", grpc))}) / 1000',
            ratio(rate("rpc_server_duration_seconds_sum", ',rpc_system="grpc"'),
                  rate("rpc_server_duration_seconds_count", ',rpc_system="grpc"')),
            ratio(rate("rpc_server_call_duration_seconds_sum", ',rpc_system_name="grpc"'),
                  rate("rpc_server_call_duration_seconds_count", ',rpc_system_name="grpc"')),
        ],
        "grpc_throughput": [f'sum({rate("grpc_server_handled_total")})',
            f'sum({rate("rpc_server_duration_milliseconds_count", grpc)})',
            f'sum({rate("rpc_server_duration_seconds_count", ',rpc_system="grpc"')})',
            f'sum({rate("rpc_server_call_duration_seconds_count", ',rpc_system_name="grpc"')})'],
    }
    for metric, label in (("grpc_server_handled_total", "grpc_code"),
                          ("rpc_server_duration_milliseconds_count", "rpc_grpc_status_code"),
                          ("rpc_server_duration_seconds_count", "rpc_grpc_status_code"),
                          ("rpc_server_call_duration_seconds_count", "rpc_response_status_code")):
        classified = rate(metric, f',{label}!=""')
        errors = rate(metric, f',{label}!="",{label}!~"0|OK"')
        queries.setdefault("grpc_error_rate", []).append(
            f"(sum({errors}) or (0 * sum({classified}))) / sum({classified})")
        queries.setdefault("grpc_status_codes", []).append(f"sum by ({label}) ({classified})")

    def query(item):
        key, expressions = item
        for expression in expressions:
            try:
                rows = (prometheus.instant(endpoint, expression) if at is None else
                        prometheus.instant(endpoint, expression, at))
                if key == "grpc_status_codes" and rows:
                    codes = []
                    for row in rows:
                        labels = row.get("metric", {})
                        code = next((labels[k] for k in ("grpc_code", "rpc_grpc_status_code",
                                                        "rpc_response_status_code") if k in labels), None)
                        value = float(row["value"][1])
                        if code is not None and math.isfinite(value):
                            codes.append({"code": code, "requests_per_second": value})
                    if codes:
                        return key, {"state": "available", "value": codes, "source": "prometheus",
                                     "unit": "requests/s", "query": expression,
                                     "evaluated_at": float(rows[0]["value"][0])}
                    continue
                value = float(rows[0]["value"][1]) if rows else None
                if value is not None and math.isfinite(value):
                    return key, {"state": "available", "value": value, "source": "prometheus",
                                 "unit": {"cpu_throttled": "ratio", "cpu_cores": "cores",
                                          "restart_rate": "restarts/s",
                                          "memory_bytes": "bytes", "grpc_latency": "seconds",
                                          "grpc_throughput": "requests/s", "grpc_error_rate": "ratio"}[key],
                                 "query": expression,
                                 "evaluated_at": float(rows[0]["value"][0])}
            except Exception:
                # A failed integration must not turn missing telemetry into zero.
                return key, {"state": "error", "value": None, "source": "prometheus"}
        return key, {"state": "unavailable", "value": None, "source": "prometheus"}

    with ThreadPoolExecutor(max_workers=4) as pool:
        result.update(dict(pool.map(query, queries.items())))
    for name, source, unit in (("cpu", "cpu_cores", "cores"), ("memory", "memory_bytes", "bytes")):
        limits = []
        try:
            for pod in workload["pods"]:
                for container in pod["containers"]:
                    limit = container.get("limits", {}).get(name)
                    if not limit:
                        raise ValueError("Incomplete limits")
                    limits.append(float(parse_quantity(str(limit))))
            total = sum(limits)
            observed = result[source].get("value")
            value = observed / total if total > 0 and observed is not None else None
        except (ValueError, TypeError):
            value = None
        result[name + "_limit_ratio"] = {"state": "available" if value is not None else "unavailable",
                                         "value": value, "unit": "ratio",
                                         "source": "prometheus/kubernetes"}
    return result
