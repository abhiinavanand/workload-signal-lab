"""Offline adapter for the research harness's detector. Never used to invent live baselines."""

from datetime import datetime

from .anomalies import RULES, numeric
from .rca import profile

FALLBACK = {
    "cpuMillicores": (30, 50),
    "cpuThrottledRatio": (0, 0.05),
    "memoryMb": (60, 35),
    "restarts": (0, 0.25),
    "latencyMs": (25, 30),
    "errorRate": (0, 0.04),
    "throughputRps": (1, 2),
    "availability": (1, 0.05),
}


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() if value else None


def metric_check(name, value, stats):
    if not numeric(value):
        return None
    mean, std = FALLBACK[name]
    if stats and numeric(stats.get("mean")) and numeric(stats.get("std")):
        mean, std = stats["mean"], stats["std"]
    rule = RULES[name]
    z = (value - mean) / max(std, rule.floor)
    delta = value - mean
    effective = z if rule.direction == "up" else -z if rule.direction == "down" else abs(z)
    meaningful = (
        delta if rule.direction == "up" else -delta if rule.direction == "down" else abs(delta)
    )
    if effective < 3 or meaningful < rule.min_delta:
        return None
    return {"z_score": z, "severity": round(min(1, 0.35 + 0.65 * (effective - 3) / 6), 4)}


def clean_events(events):
    import re

    known = {
        "OOMKilled",
        "CrashLoopBackOff",
        "BackOff",
        "Unhealthy",
        "Failed",
        "FailedCreatePodSandBox",
        "FailedScheduling",
        "Killing",
        "Evicted",
        "ProcessKilled",
        "ServiceDown",
        "ProbeFailed",
        "ReadinessFailed",
    }
    return [
        e
        for e in events
        if e.get("reason")
        and e["reason"] != "FaultInjected"
        and not re.search(r"chaos.*injected", e.get("message", ""), re.I)
        and (
            e["reason"] in known
            or re.search(r"OOM|BackOff|Unhealthy|Killed|Failed|Timeout", e["reason"], re.I)
        )
    ]


def research_observations(frames, baseline, consecutive=1):
    """Match the JS harness's metric defaults, frame streaks and categorical thresholds."""
    import re

    if not frames:
        return {}
    latest = frames[-1]
    refs = baseline.get("services", {})
    services = set(refs) | set(latest.get("services", {}))
    events = clean_events(latest.get("events", [])) or latest.get("events", [])
    out = {}
    for svc in sorted(services):
        stats = refs.get(svc, {})
        onset, streak = None, 0
        for frame in frames:
            values = frame.get("services", {}).get(svc, {})
            hit = any(metric_check(m, values.get(m), stats.get(m)) for m in RULES)
            if hit:
                if onset is None:
                    onset = timestamp(frame.get("timestamp"))
                streak += 1
            else:
                streak = 0
        values = latest.get("services", {}).get(svc, {})
        metrics = {m: r for m in RULES if (r := metric_check(m, values.get(m), stats.get(m)))}
        cat = 0
        matched = []
        for event in events:
            target = event.get("logicalService") or event.get("involvedObject", {}).get("name", "")
            if svc.lower() not in target.lower():
                continue
            reason = event.get("reason", "")
            matched.append(reason)
            cat = max(
                cat,
                0.95
                if re.search("OOMKilled|CrashLoopBackOff|ProcessKilled|ServiceDown", reason, re.I)
                else 0.78
                if re.search("BackOff|Unhealthy|ReadinessFailed|ProbeFailed", reason, re.I)
                else 0.45,
            )
        for reason in values.get("terminationReasons", []):
            matched.append(reason)
            cat = max(
                cat,
                0.95
                if re.search("OOMKilled|CrashLoopBackOff|ServiceDown", reason, re.I)
                else 0.78
                if re.search("Error|ReadinessFailed", reason, re.I)
                else 0,
            )
        severity = round(
            max(
                min(
                    1,
                    max((r["severity"] for r in metrics.values()), default=0)
                    + min(0.15, max(0, len(metrics) - 1) * 0.06),
                ),
                cat,
            ),
            4,
        )
        if onset is None and (matched or severity >= 0.35):
            onset = timestamp(latest.get("timestamp"))
        persistent = severity >= 0.35 and (
            consecutive <= 1
            or streak >= consecutive
            or bool(set(metrics) & {"restarts", "availability"})
            or cat >= 0.7
        )
        out[svc] = {
            "severity": severity if persistent else 0,
            "raw_severity": severity,
            "onset": onset,
            "profile": profile(metrics, matched),
            "metrics": metrics,
            "events": matched,
        }
    return out
