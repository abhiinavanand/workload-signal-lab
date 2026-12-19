"""Offline persistence sensitivity on recorded M7 evidence, not shorter-window replay."""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test-results/m9/accuracy-sensitivity.json"


def ratio(a, b):
    return a / b if b else None


def main():
    folder = ROOT / "test-results/m7"
    summary = json.loads((folder / "summary.json").read_text())
    snapshots = sorted((json.loads(p.read_text()) for p in (folder / "snapshots").glob("*.json")),
                       key=lambda x: x["timestamp"])
    results = {}
    for profile in ("conservative", "fast_persistence_only"):
        totals = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "excluded": 0}
        control_fp = control_n = 0
        latencies = []
        trials = []
        for trial in summary["trials"]:
            if trial["classification"] != "valid":
                continue
            timing = trial["timings"]
            start = timing["trial_start"]
            end = timing["fault_window_end"]
            if start is None or end is None:
                continue
            truth = set(trial["ground_truth"])
            known = {v["workload_uid"] for v in trial["inventory"].values()}
            eligible, detected, first = set(), set(), None
            for snap in snapshots:
                ts = snap["timestamp"]
                if not start <= ts <= end:
                    continue
                for uid, evidence in snap["observations"].items():
                    metrics = evidence["metrics"]
                    if evidence["lifecycle"] or any(m["status"] in ("healthy", "anomalous")
                                                     for m in metrics.values()):
                        eligible.add(uid)
                    persistent = bool(evidence["lifecycle"]) or any(
                        m["status"] == "anomalous" and m["consecutive"] >= (
                            2 if profile == "fast_persistence_only" and
                            name in ("cpuMillicores", "cpuThrottledRatio") else 3)
                        for name, m in metrics.items())
                    if persistent:
                        detected.add(uid)
                        if uid in truth and first is None:
                            first = ts
            eligible &= known
            detected &= eligible
            counts = {"tp": len(detected & truth), "fp": len(detected - truth),
                      "fn": len((truth & eligible) - detected),
                      "tn": len(eligible - truth - detected), "excluded": len(known - eligible)}
            for k in totals:
                totals[k] += counts[k]
            if trial["scenario"] == "H":
                control_fp += counts["fp"]
                control_n += counts["fp"] + counts["tn"]
            confirmed = timing["injection_confirmed"]
            if first is not None and confirmed is not None:
                latencies.append(first - confirmed)
            trials.append({"trial": trial["trial_id"], **counts, "first_target_at": first})
        tp, fp, fn = (totals[k] for k in ("tp", "fp", "fn"))
        results[profile] = {**totals, "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
            "control_false_positive_rate": ratio(control_fp, control_n),
            "target_detection_latency_seconds": {
                "n": len(latencies), "mean": statistics.mean(latencies) if latencies else None,
                "median": statistics.median(latencies) if latencies else None,
                "min": min(latencies, default=None), "max": max(latencies, default=None)},
            "trials": trials}
    report = {"method": "Valid M7 trials; workload-trial units, snapshots restricted to fault/control "
              "window. Uses stored 5-minute evidence and streaks. Fast changes only CPU persistence "
              "from 3 to 2. Cannot evaluate 60-second rates, scheduling or new metrics. "
              "Exploratory sensitivity on reused data, not held-out validation.",
              "results": results}
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: {a: b for a, b in v.items() if a != "trials"}
                      for k, v in results.items()}, indent=2))


if __name__ == "__main__":
    main()
