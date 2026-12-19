"""Offline evaluation of recorded snapshots. Never calls live RCA or Kubernetes."""
import csv
import itertools
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

import networkx as nx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import rca

OUT = ROOT / "test-results/m7"


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n")


def ratio(a, b):
    return a / b if b else None


def stats(values):
    return {"count": len(values), "mean": statistics.mean(values) if values else None,
            "median": statistics.median(values) if values else None,
            "min": min(values) if values else None, "max": max(values) if values else None}


def replay(snapshot):
    observations = {uid: rca.observation(e) for uid, e in snapshot["observations"].items()}
    graph = nx.DiGraph()
    graph.add_nodes_from(observations)
    graph.add_edges_from(snapshot["verified_edges"])
    return {method: rca.rank(observations, graph, method, bool(graph.number_of_edges()))
            for method in rca.METHODS}


def incident_evaluation(path, result, truth, start, end):
    rows = read_lines(path / "observations.jsonl")
    incidents = {}
    baselines = {}
    for row in rows:
        for uid, workload in row["monitoring"]["monitoring"]["snapshot"].items():
            for metric, evidence in workload["metrics"].items():
                baseline = evidence.get("baseline")
                if baseline:
                    key = uid + "/" + metric
                    baselines.setdefault(key, set()).add(json.dumps(baseline, sort_keys=True))
        for incident in row["monitoring"]["incidents"]:
            if start is not None and start <= incident["detected_at"] <= (end or float("inf")):
                incidents[incident["id"]] = incident
    incident_rows = []
    for i in incidents.values():
        members = set(i["payload"].get("members", []))
        incident_rows.append({"id": i["id"], "status": i["status"], "members": sorted(members),
            "detected_at": i["detected_at"], "recovery_at": i.get("recovery_at"),
            "resolved_at": i.get("resolved_at"), "root": i["payload"].get("root"),
            "truth_members": sorted(members & truth), "merged_truth_count": len(members & truth)})
    overlaps = []
    for n, a in enumerate(incident_rows):
        for b in incident_rows[n+1:]:
            if (set(a["members"]) & set(b["members"]) & truth and
                a["detected_at"] < (b["resolved_at"] or float("inf")) and
                b["detected_at"] < (a["resolved_at"] or float("inf"))):
                overlaps.append([a["id"], b["id"]])
    cleanup = next((e["timestamp"] for e in result["events"] if e["event"] == "cleanup_verified"), None)
    first_healthy = next((r["timestamp"] for r in rows if cleanup and r["timestamp"] >= cleanup and
        all(w["state"] == "Healthy" for w in r["monitoring"]["monitoring"]["snapshot"].values())), None)
    cycles = {c["id"]: c for row in rows for c in row["cycles"]["cycles"]}
    stamps = [r["timestamp"] for r in rows]
    gaps = [b-a for a, b in itertools.pairwise(stamps) if b-a > 60]
    statuses = read_lines(path / "chaos-status.jsonl")
    recovered = {}
    for entry in statuses:
        conditions = {c["type"]: c["status"] for c in entry.get("status", {}).get("conditions", [])}
        if conditions.get("AllRecovered") == "True":
            recovered.setdefault(entry["metadata"]["name"], entry["timestamp"])
    history = read_lines(path / "incident-history.jsonl")
    ranking_times = [r["timestamp"] for i in history for r in i.get("rankings", [])]
    return {"incidents": incident_rows, "overlapping_same_truth_pairs": overlaps,
            "recording_gaps_over_60s": gaps, "cycle_statuses": dict(Counter(c["status"] for c in cycles.values())),
            "chaos_recovery_confirmations": recovered,
            "first_persisted_ranking_at": min(ranking_times) if ranking_times else None,
            "merged_truth_candidates": sum(i["merged_truth_count"] > 1 for i in incident_rows),
            "first_sampled_healthy_after_cleanup": first_healthy,
            "baseline_summaries_unchanged": all(len(v) == 1 for v in baselines.values()) if baselines else None,
            "baseline_series_observed": len(baselines)}


def packet_loss_evidence(path):
    """Kernel netem counters independently confirm packet loss despite TCP retries."""
    rows = read_lines(path / "network-qdisc.jsonl")
    drops = []
    for row in rows:
        match = re.search(r"qdisc netem[^\n]*loss 20%[^\n]*\n Sent \d+ bytes \d+ pkt \(dropped (\d+)", row["qdisc"])
        if match:
            drops.append(int(match.group(1)))
    return {"confirmed": bool(drops and max(drops) > 0), "max_dropped": max(drops) if drops else None,
            "samples": len(drops)}


def evidence_validity(path, result, inventory):
    rows = read_lines(path / "observations.jsonl")
    phase = "control" if result["scenario"] == "H" else "fault"
    rows = [r for r in rows if r["phase"] == phase]
    if not rows:
        return False, "No evaluation-window observations"
    metric_sets = {"A": ["cpuMillicores"], "B": ["memoryMb"], "C": ["latencyMs"],
                   "D": [], "E": ["latencyMs", "errorRate", "throughputRps"],
                   "F": ["errorRate"], "G": ["cpuMillicores", "memoryMb"],
                   "H": ["cpuMillicores", "memoryMb", "latencyMs", "errorRate", "throughputRps"]}
    # A healthy control requires all five metrics in every recorded control sample.
    # Faults require relevant observed metrics, irrespective of detector outcome.
    targets = list(inventory) if phase == "control" else result["targets"]
    for name in targets:
        uid = inventory.get(name, {}).get("workload_uid")
        metrics = metric_sets[result["scenario"]]
        if result["scenario"] == "G":
            metrics = ["cpuMillicores"] if name == targets[0] else ["memoryMb"]
        if result["scenario"] == "D":
            metrics = ["cpuMillicores", "memoryMb"]
        for metric in metrics:
            states = [r["monitoring"]["monitoring"]["snapshot"].get(uid, {}).get("metrics", {})
                      .get(metric, {}).get("status") for r in rows]
            available = [v in ("healthy", "anomalous") for v in states]
            if (phase == "control" and not all(available)) or not any(available):
                return False, f"Missing evaluation telemetry for {name}/{metric}"
    return True, None


def evaluate_trial(path, snapshots):
    result = json.loads((path / "result.json").read_text())
    pre = json.loads((path / "preflight.json").read_text()) if (path / "preflight.json").exists() else {}
    inventory = pre.get("inventory", {})
    truth = {inventory[t]["workload_uid"] for t in result["targets"] if t in inventory}
    events = result["events"]
    start = next((e["timestamp"] for e in events if e["event"] in
                  ("create_requested", "control_start")), None)
    end = next((e["timestamp"] for e in events if e["event"] in
                ("recovery_verified",)), result.get("finished_at"))
    fault_end = next((e["timestamp"] for e in events if e["event"] in
                     ("fault_window_end", "control_end")), end)
    ranked = {method: [] for method in rca.METHODS}
    detected, eligible = set(), set()
    first_abnormal, first_persistent = None, None
    mismatch = 0
    with (path / "algorithm-rankings.jsonl").open("w") as f:
        for snap in snapshots:
            ts = snap["timestamp"]
            if start is None or end is None or not start <= ts <= end:
                continue
            results = replay(snap)
            original = [(c["uid"], c["score"]) for c in snap["candidates"]]
            reproduced = [(c["uid"], c["score"]) for c in results["anomaly_topology"]["candidates"]]
            mismatch += original != reproduced
            for uid, evidence in snap["observations"].items():
                metrics = evidence["metrics"].values()
                if any(m["status"] in ("healthy", "anomalous") for m in metrics) or evidence["lifecycle"]:
                    eligible.add(uid)
                if any(m["status"] == "anomalous" for m in metrics) or evidence["lifecycle"]:
                    first_abnormal = ts if first_abnormal is None else first_abnormal
                if rca.observation(evidence)["severity"] >= 0.35:
                    detected.add(uid)
                    first_persistent = ts if first_persistent is None else first_persistent
            for method, ranking in results.items():
                compact = {"timestamp": ts, "algorithm": ranking["algorithm"],
                           "status": ranking["status"], "roots": ranking["suspected_roots"],
                           "candidates": [{k: c[k] for k in
                             ("uid", "rank", "score", "role", "paths", "anomaly_score",
                              "propagation_score", "temporal_score")} for c in ranking["candidates"]]}
                ranked[method].append(compact)
                f.write(json.dumps({"requested_algorithm": method, **compact}) + "\n")
    metrics = {}
    for method, rows in ranked.items():
        # First localized ranking after the trial starts, including the recovery window.
        first = next((r for r in rows if r["roots"]), None)
        order = [c["uid"] for c in first["candidates"]] if first else []
        roots = set(first["roots"]) if first else set()
        ranks = [order.index(t) + 1 for t in truth if t in order]
        correct = next((r["timestamp"] for r in rows if truth and truth <= set(r["roots"])), None)
        tp, fp, fn = len(roots & truth), len(roots - truth), len(truth - roots)
        metrics[method] = {"abstained": first is None, "first_localized_at": first["timestamp"] if first else None,
            "first_correct_set_at": correct, "first_candidates": order, "predicted_roots": sorted(roots),
            "top1": bool(order and order[0] in truth), "top3": bool(truth & set(order[:3])),
            "reciprocal_rank": 1 / min(ranks) if ranks else 0,
            "candidate_coverage": ratio(len(truth & set(order)), len(truth)),
            "root_precision": ratio(tp, tp + fp), "root_recall": ratio(tp, tp + fn),
            "root_f1": ratio(2 * tp, 2 * tp + fp + fn), "exact_set": roots == truth}
    known = {v["workload_uid"] for v in inventory.values()}
    evaluable = eligible & known
    positives = truth & evaluable
    confusion = {"tp": len(detected & positives), "fp": len((detected & evaluable) - truth),
                 "fn": len(positives - detected), "tn": len(evaluable - truth - detected),
                 "excluded": len(known - evaluable)}
    timings = {"trial_start": start, "fault_window_end": fault_end,
               "first_abnormal": first_abnormal, "first_persistent": first_persistent,
               "injection_confirmed": next((e["timestamp"] for e in events if e["event"] == "injection_confirmed"), None),
               "cleanup_verified": next((e["timestamp"] for e in events if e["event"] == "cleanup_verified"), None),
               "recovery_verified": next((e.get("verified_at") for e in events
                                          if e["event"] == "recovery_verified"), None)}
    valid_evidence, evidence_reason = evidence_validity(path, result, inventory)
    classification = result["classification"]
    impact_audit = packet_loss_evidence(path) if result["scenario"] == "E" else None
    if (classification == "invalid" and impact_audit and impact_audit["confirmed"]
        and any(e["event"] == "recovery_verified" for e in events)):
        classification = "valid"
    if classification == "valid" and not valid_evidence:
        classification = "invalid"
    return {"trial_id": result["trial_id"], "scenario": result["scenario"],
            "classification": classification, "runner_classification": result["classification"],
            "packet_loss_audit": impact_audit,
            "reason": result.get("reason") or (evidence_reason if not valid_evidence else None),
            "ground_truth": sorted(truth), "inventory": inventory, "timings": timings,
            "algorithms": metrics, "workload_detection": confusion,
            "incident_evaluation": incident_evaluation(path, result, truth, start, end),
            "replay_default_mismatches": mismatch, "snapshot_count": len(ranked["anomaly_only"])}


def main():
    snapshots = sorted((json.loads(p.read_text()) for p in (OUT / "snapshots").glob("*.json")),
                       key=lambda s: s["timestamp"])
    trials = [evaluate_trial(p.parent, snapshots) for p in sorted((OUT / "trials").glob("*/result.json"))]
    valid = [t for t in trials if t["classification"] == "valid"]
    faults = [t for t in valid if t["scenario"] != "H"]
    single = [t for t in faults if t["scenario"] != "G"]
    multi = [t for t in faults if t["scenario"] == "G"]
    algorithms = {}
    for method in rca.METHODS:
        rows = [t["algorithms"][method] for t in single]
        algorithms[method] = {"single_fault_n": len(rows),
            "top1": ratio(sum(r["top1"] for r in rows), len(rows)),
            "top3": ratio(sum(r["top3"] for r in rows), len(rows)),
            "mrr": ratio(sum(r["reciprocal_rank"] for r in rows), len(rows)),
            "abstention_rate": ratio(sum(t["algorithms"][method]["abstained"] for t in faults), len(faults)),
            "candidate_coverage": stats([t["algorithms"][method]["candidate_coverage"] for t in faults]),
            "multi_n": len(multi), "multi_precision": stats([t["algorithms"][method]["root_precision"] or 0 for t in multi]),
            "multi_recall": stats([t["algorithms"][method]["root_recall"] or 0 for t in multi]),
            "multi_f1": stats([t["algorithms"][method]["root_f1"] or 0 for t in multi]),
            "multi_exact_set": ratio(sum(t["algorithms"][method]["exact_set"] for t in multi), len(multi)),
            "per_fault": {s: {"n": len(rs), "top1": ratio(sum(r["top1"] for r in rs), len(rs))}
                for s in "ABCDEF" if (rs := [t["algorithms"][method] for t in single if t["scenario"] == s])}}
    counts = Counter(t["classification"] for t in trials)
    confusion = {k: sum(t["workload_detection"][k] for t in valid) for k in ("tp", "fp", "fn", "tn", "excluded")}
    tp, fp, fn = (confusion[k] for k in ("tp", "fp", "fn"))
    controls = [t for t in valid if t["scenario"] == "H"]
    control_fp = sum(t["workload_detection"]["fp"] for t in controls)
    control_n = sum(t["workload_detection"]["fp"] + t["workload_detection"]["tn"] for t in controls)
    timings = {}
    for key in ("first_abnormal", "first_persistent"):
        timings[key + "_after_confirmation_window_start"] = stats([
            t["timings"][key] - t["timings"]["trial_start"] for t in faults
            if t["timings"][key] is not None and t["timings"]["trial_start"] is not None])
    for key, field in (("diagnosis", "first_localized_at"), ("correct_set", "first_correct_set_at")):
        timings[key] = {method: stats([t["algorithms"][method][field] - t["timings"]["injection_confirmed"]
            for t in faults if t["algorithms"][method][field] is not None
            and t["timings"]["injection_confirmed"] is not None]) for method in rca.METHODS}
    timings["recovery_after_cleanup_confirmation"] = stats([
        t["incident_evaluation"]["first_sampled_healthy_after_cleanup"] - t["timings"]["cleanup_verified"]
        for t in faults if t["incident_evaluation"]["first_sampled_healthy_after_cleanup"] is not None
        and t["timings"]["cleanup_verified"] is not None])
    incident_stats = {
        "fault_trials_with_incident": sum(bool(t["incident_evaluation"]["incidents"]) for t in faults),
        "fault_trials": len(faults),
        "overlapping_same_root_pairs": sum(len(t["incident_evaluation"]["overlapping_same_truth_pairs"]) for t in faults),
        "multi_root_merge_candidates": sum(t["incident_evaluation"]["merged_truth_candidates"] for t in multi),
        "resolved_incidents": sum(i["status"] == "Resolved" for t in valid for i in t["incident_evaluation"]["incidents"]),
        "recording_gaps_over_60s": sum(len(t["incident_evaluation"]["recording_gaps_over_60s"]) for t in trials),
        "baseline_changed_trials": sum(t["incident_evaluation"]["baseline_summaries_unchanged"] is False for t in valid)}
    sse = read_lines(OUT / "sse.jsonl")
    incident_stats["sse_events"] = dict(Counter(r["event"] for r in sse))
    timings["incident_creation_after_confirmation"] = stats([
        min(i["detected_at"] for i in t["incident_evaluation"]["incidents"]) - t["timings"]["injection_confirmed"]
        for t in faults if t["incident_evaluation"]["incidents"] and t["timings"]["injection_confirmed"] is not None])
    timings["incident_resolution_after_cleanup"] = stats([
        i["resolved_at"] - t["timings"]["cleanup_verified"]
        for t in faults if t["timings"]["cleanup_verified"] is not None
        for i in t["incident_evaluation"]["incidents"] if i["resolved_at"] is not None])
    summary = {"attempted": len(trials), "classifications": counts, "valid_faults": len(faults),
               "valid_controls": len(controls), "algorithms": algorithms, "workload_detection": {
               **confusion, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
               "f1": ratio(2 * tp, 2 * tp + fp + fn), "control_false_positive_rate": ratio(control_fp, control_n)},
               "timing_seconds": timings, "incident_management": incident_stats, "replay_default_mismatches": sum(t["replay_default_mismatches"] for t in trials),
               "trials": trials}
    dump(OUT / "summary.json", summary)
    with (OUT / "aggregate.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["trial", "scenario", "classification", "method", "abstained", "top1", "top3", "mrr"])
        for t in trials:
            for method, m in t["algorithms"].items():
                writer.writerow([t["trial_id"], t["scenario"], t["classification"], method,
                                 m["abstained"], m["top1"], m["top3"], m["reciprocal_rank"]])
    with (OUT / "algorithm-comparison.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["method", "n", "top1", "top3", "mrr", "abstention_rate"])
        for method, m in algorithms.items():
            writer.writerow([method, m["single_fault_n"], m["top1"], m["top3"], m["mrr"], m["abstention_rate"]])
    chart(algorithms)
    latency_chart(timings)
    print(json.dumps({k: summary[k] for k in ("attempted", "classifications", "valid_faults",
                    "valid_controls", "workload_detection", "replay_default_mismatches")}, indent=2))


def chart(algorithms):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="650" height="240" viewBox="0 0 650 240">',
             '<rect width="650" height="240" fill="#202624"/>',
             '<text x="15" y="23" fill="white" font-size="15">Top-1 accuracy · valid single-fault trials</text>']
    for i, (method, m) in enumerate(algorithms.items()):
        y = 43 + i * 37
        v = m["top1"]
        parts.append(f'<text x="15" y="{y+14}" fill="white" font-size="12">{escape(method)}</text>')
        if v is not None:
            parts.append(f'<rect x="205" y="{y}" width="{v*390}" height="18" fill="#83b89b"/>')
        parts.append(f'<text x="605" y="{y+14}" fill="white" font-size="12">{v:.0%}</text>' if v is not None
                     else f'<text x="205" y="{y+14}" fill="white">N/A</text>')
    (OUT / "accuracy.svg").write_text("".join(parts) + "</svg>\n")


def latency_chart(timings):
    rows = timings.get("diagnosis", {})
    maximum = max((r["mean"] or 0 for r in rows.values()), default=0)
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="650" height="240">',
             '<rect width="650" height="240" fill="#202624"/>',
             '<text x="15" y="23" fill="white" font-size="15">Mean first localization · seconds after injection confirmation</text>']
    for i, (name, row) in enumerate(rows.items()):
        y = 43 + 37 * i
        parts.append(f'<text x="15" y="{y+14}" fill="white" font-size="12">{escape(name)}</text>')
        if row["mean"] is not None and maximum:
            parts.append(f'<rect x="205" y="{y}" width="{row["mean"]/maximum*350}" height="18" fill="#83b89b"/>')
        label = f'{row["mean"]:.1f}s (n={row["count"]})' if row["mean"] is not None else "N/A"
        parts.append(f'<text x="565" y="{y+14}" fill="white" font-size="12">{label}</text>')
    (OUT / "latency.svg").write_text("".join(parts) + "</svg>\n")


if __name__ == "__main__":
    main()
