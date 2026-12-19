"""Directional statistical detection based on the Kubernetes-RCA baseline rules."""

from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite
from statistics import mean, stdev


@dataclass(frozen=True)
class Rule:
    direction: str
    floor: float
    min_delta: float
    unit: str


RULES = {
    "cpuMillicores": Rule("up", 15, 40, "mCPU"),
    "cpuThrottledRatio": Rule("up", 0.05, 0.05, "ratio"),
    "memoryMb": Rule("up", 10, 35, "MiB"),
    "restarts": Rule("up", 0.25, 1, "restarts"),
    "latencyMs": Rule("up", 10, 40, "ms"),
    "errorRate": Rule("up", 0.02, 0.05, "ratio"),
    "throughputRps": Rule("both", 0.5, 1.5, "requests/s"),
    "availability": Rule("down", 0.05, 0.1, "ratio"),
}


@dataclass(frozen=True)
class Policy:
    z_threshold: float = 3
    min_samples: int = 5
    consecutive: int = 3
    max_age: float = 120
    max_gap: float = 45
    # Overrides retain the research defaults for unspecified metrics.
    floors: dict | None = None
    deltas: dict | None = None
    metric_consecutive: dict | None = None
    min_requests: float = 0
    rate_seconds: int = 300

    def __post_init__(self):
        if self.z_threshold <= 0 or self.min_samples < 2 or self.consecutive < 1:
            raise ValueError("Invalid detection policy")
        if self.max_age <= 0 or self.max_gap <= 0:
            raise ValueError("Invalid freshness policy")
        for overrides in (self.floors, self.deltas):
            if overrides and any(
                k not in RULES or not isfinite(v) or v <= 0 for k, v in overrides.items()
            ):
                raise ValueError("Invalid metric override")

    def required(self, name):
        return (self.metric_consecutive or {}).get(name, self.consecutive)

    def floor(self, name):
        return (self.floors or {}).get(name, RULES[name].floor)

    def delta(self, name):
        return (self.deltas or {}).get(name, RULES[name].min_delta)


DEFAULT = Policy()


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def summarize(points, name, policy=DEFAULT):
    """Sample standard deviation (n-1); missing values never become zeros."""
    values = [p["value"] for p in points if numeric(p.get("value"))]
    n = len(values)
    raw = stdev(values) if n > 1 else 0 if n else None
    return {
        "mean": mean(values) if n else None,
        "std": max(raw, policy.floor(name)) if n else None,
        "raw_std": raw,
        "min": min(values) if n else None,
        "max": max(values) if n else None,
        "count": n,
        "missing_count": len(points) - n,
        "sufficient": n >= policy.min_samples,
    }


def evaluate(name, value, baseline, policy=DEFAULT):
    rule = RULES[name]
    result = {
        "metric": name,
        "unit": rule.unit,
        "direction": rule.direction,
        "observed": value if numeric(value) else None,
        "status": "missing",
        "z_score": None,
        "severity": 0.0,
        "baseline": baseline,
    }
    if not numeric(value):
        return result
    if (
        not baseline
        or not baseline.get("sufficient")
        or baseline.get("count", 0) < policy.min_samples
    ):
        return {**result, "status": "insufficient_baseline"}
    avg, std = baseline.get("mean"), baseline.get("std")
    if not numeric(avg) or not numeric(std):
        return {**result, "status": "insufficient_baseline"}
    sigma = max(std, policy.floor(name))
    z = (value - avg) / sigma
    delta = value - avg
    effective = z if rule.direction == "up" else -z if rule.direction == "down" else abs(z)
    meaningful = (
        delta if rule.direction == "up" else -delta if rule.direction == "down" else abs(delta)
    )
    anomalous = effective >= policy.z_threshold and meaningful >= policy.delta(name)
    severity = min(1, 0.35 + 0.65 * (effective - policy.z_threshold) / (2 * policy.z_threshold))
    return {
        **result,
        "status": "anomalous" if anomalous else "healthy",
        "z_score": z,
        "effective_std": sigma,
        "severity": round(severity, 4) if anomalous else 0.0,
    }


def lifecycle(signals):
    """Only explicit current Kubernetes failure reasons trigger immediate evidence."""
    strong = {"OOMKilled", "CrashLoopBackOff", "ServiceDown", "ProcessKilled"}
    matches = sorted(set(s for s in signals if s in strong))
    return [{"reason": s, "severity": 0.95, "source": "kubernetes"} for s in matches]


def detect(series, baselines, now, signals=(), policy=DEFAULT):
    """Evaluate distinct timestamped samples. Gaps and missing values break persistence."""
    results = {}
    rates = sorted(((p["timestamp"], p.get("value")) for p in series.get("throughputRps", [])
                    if numeric(p.get("timestamp"))), key=lambda p: p[0])
    rate_times = [p[0] for p in rates]
    for name in RULES:
        by_time = {}
        for p in series.get(name, []):
            if numeric(p.get("timestamp")) and p["timestamp"] <= now:
                by_time[p["timestamp"]] = p.get("value")
        points = sorted(by_time.items())
        streak, previous, onset = 0, None, None
        latest = evaluate(name, None, baselines.get(name), policy)
        for ts, value in points:
            if policy.min_requests and name in ("latencyMs", "errorRate"):
                index = bisect_right(rate_times, ts) - 1
                if (index < 0 or not numeric(rates[index][1]) or ts - rates[index][0] > policy.max_gap
                        or rates[index][1] * policy.rate_seconds < policy.min_requests):
                    latest = {**evaluate(name, None, baselines.get(name), policy),
                              "status": "missing", "reason": "insufficient_request_volume"}
                    streak, onset, previous = 0, None, ts
                    continue
            if previous is not None and ts - previous > policy.max_gap:
                streak, onset = 0, None
            latest = evaluate(name, value, baselines.get(name), policy)
            if latest["status"] == "anomalous":
                if not streak:
                    onset = ts
                streak += 1
            else:
                streak, onset = 0, None
            previous = ts
        if previous is not None and now - previous > policy.max_age:
            latest = {**latest, "status": "stale", "severity": 0.0, "z_score": None}
            streak, onset = 0, None
        results[name] = {
            **latest,
            "timestamp": previous,
            "consecutive": streak,
            "onset": onset,
            "persistent": streak >= policy.required(name),
        }
    events = lifecycle(signals)
    severity = max(
        [r["severity"] for r in results.values() if r["persistent"]]
        + [e["severity"] for e in events]
        + [0.0]
    )
    return {
        "metrics": results,
        "lifecycle": events,
        "severity": severity,
        "is_anomalous": severity > 0,
        "evaluated_at": now,
        "policy": {
            "z_threshold": policy.z_threshold,
            "min_samples": policy.min_samples,
            "consecutive": policy.consecutive,
        },
    }


# Experimental windows assume a 15-second scrape interval. The validated
# conservative profile remains the default and uses its existing policy.
PROFILES = {
    "conservative": {"rate_seconds": 300, "experimental": False},
    "balanced": {"rate_seconds": 120, "experimental": True},
    "fast": {"rate_seconds": 60, "experimental": True},
}


def profile_config():
    from .db import settings
    if settings.detection_profile not in PROFILES:
        raise ValueError("Unknown detection profile")
    return {"name": settings.detection_profile, **PROFILES[settings.detection_profile]}


def configured_policy():
    from .db import settings

    profile = profile_config()
    fast = {"cpuMillicores": 2, "cpuThrottledRatio": 2} if profile["name"] == "fast" else None
    return Policy(
        settings.anomaly_z_threshold,
        settings.anomaly_min_samples,
        settings.anomaly_consecutive,
        settings.anomaly_max_age,
        settings.anomaly_max_gap,
        settings.anomaly_floors,
        settings.anomaly_deltas,
        fast,
        settings.anomaly_min_requests,
        profile["rate_seconds"],
    )


def prometheus_series(metrics):
    """Convert existing Prometheus history units to the research metric units."""
    mapping = {
        "cpu": ("cpuMillicores", 1000),
        "cpu_throttled": ("cpuThrottledRatio", 1),
        "memory": ("memoryMb", 1 / (1024**2)),
        "latency": ("latencyMs", 1000),
        "error_rate": ("errorRate", 1),
        "throughput": ("throughputRps", 1),
    }
    series = {}
    for source, (target, factor) in mapping.items():
        metric = metrics.get(source, {})
        expected = {
            "cpu": "cores",
            "cpu_throttled": "ratio",
            "memory": "bytes",
            "latency": "seconds",
            "error_rate": "ratio",
            "throughput": "requests/s",
        }[source]
        if metric.get("state") == "available" and metric.get("unit") == expected:
            series[target] = [
                {"timestamp": p["timestamp"], "value": p["value"] * factor}
                for p in metric.get("points", [])
                if numeric(p.get("value")) and numeric(p.get("timestamp"))
            ]
    return series


def workload_signals(workload, now=None):
    reasons = [c["reason"] for p in workload["pods"] for c in p["containers"] if c.get("reason")]
    import time

    now = time.time() if now is None else now
    for pod in workload["pods"]:
        for container in pod["containers"]:
            last = container.get("last_termination") or {}
            finished = last.get("finished_at")
            if numeric(finished) and 0 <= now - finished <= DEFAULT.max_age:
                reasons.append(last.get("reason"))
    # Require observed pods so incomplete inventory cannot create an outage.
    if (
        workload["pods"]
        and (workload.get("desired") or 0) > 0
        and all(p.get("ready", 0) == 0 for p in workload["pods"])
        and all(p.get("phase") in ("Failed", "Running") for p in workload["pods"])
    ):
        reasons.append("ServiceDown")
    return reasons


def prepare_baselines(series, existing, now, signals=(), policy=DEFAULT):
    """Explicitly attested healthy window. Reject incident evidence before any writes."""
    if lifecycle(signals):
        raise ValueError("Current Kubernetes failure signals prevent baseline capture")
    summaries = {}
    for name, points in series.items():
        if name not in RULES:
            continue
        unique = {
            p["timestamp"]: p
            for p in points
            if numeric(p.get("timestamp")) and now - 86400 <= p["timestamp"] <= now
        }
        ordered = sorted(unique.values(), key=lambda p: p["timestamp"])
        if not ordered or now - ordered[-1]["timestamp"] > policy.max_age:
            continue
        if name in existing and any(
            evaluate(name, p.get("value"), existing[name], policy)["status"] == "anomalous"
            for p in ordered
        ):
            raise ValueError(f"Incident-like observations prevent replacing {name} baseline")
        summary = summarize(ordered, name, policy)
        if summary["sufficient"]:
            summaries[name] = {
                **summary,
                "window_start": ordered[0]["timestamp"],
                "window_end": ordered[-1]["timestamp"],
                "source": "prometheus",
                "healthy_attested": True,
            }
    if not summaries:
        raise ValueError("No fresh metrics with sufficient samples")
    return summaries
