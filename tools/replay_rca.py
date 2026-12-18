"""Read-only replay of saved research frames. Ground truth is used only for evaluation."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.rca import METHODS, evaluation, rank
from app.research import research_observations


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("research", type=Path, help="Read-only Kubernetes-RCA checkout")
    parser.add_argument("--compare-js", action="store_true")
    args = parser.parse_args()
    root = args.research.resolve()
    data = root / "research-results/kubernetes"
    config = json.loads((data / "config.json").read_text())
    baseline = json.loads((data / "k8s_baseline_stats.json").read_text())
    trials = [json.loads(line) for line in (data / "trials.jsonl").read_text().splitlines()]
    trials = [t for t in trials if t["status"] == "complete"]
    topology = config["topologySnapshot"]
    graph = nx.DiGraph()
    graph.add_nodes_from(d["name"] for d in topology["deployments"])
    graph.add_edges_from((e["source"], e["target"]) for e in topology["inferredDependencies"])
    oracle = None
    if args.compare_js:
        payload = {"trials": [t["frames"] for t in trials], "baseline": baseline, "topology": topology}
        proc = subprocess.run(["node", str(Path(__file__).with_name("rca_oracle.cjs")), str(root)],
                              input=json.dumps(payload), capture_output=True, text=True, check=True)
        oracle = json.loads(proc.stdout)
    records = {m: [] for m in METHODS}
    mismatches = []
    for i, trial in enumerate(trials):
        for method in METHODS:
            obs = research_observations(trial["frames"], baseline,
                                        2 if method == "evidence_topology_aware" else 1)
            result = rank(obs, graph, method, research_compatible=True)
            ranking = [c["uid"] for c in result["candidates"]]
            records[method].append({"target": None if trial["isHealthyControl"] else trial["targetService"],
                                    "ranking": ranking})
            if oracle is not None:
                js = oracle[i].get(method, {})
                for c in result["candidates"]:
                    expected = js.get("scores", {}).get(c["uid"], {})
                    for pykey, jskey in [("score", "total"), ("anomaly_score", "anomalyScore"),
                                         ("propagation_score", "propagationScore"),
                                         ("temporal_score", "temporalScore")]:
                        if jskey not in expected or abs(c[pykey] - expected[jskey]) > 0.00011:
                            mismatches.append([trial["experimentId"], method, c["uid"], pykey,
                                               c[pykey], expected.get(jskey)])
                js_order = [c["service"] for c in js.get("candidates", [])]
                if js_order != ranking:
                    mismatches.append([trial["experimentId"], method, "order", ranking, js_order])
    print(json.dumps({"complete_trials": len(trials), "metrics": {m: evaluation(r) for m,r in records.items()},
                      "js_comparison": {"enabled": args.compare_js, "mismatch_count": len(mismatches),
                                        "examples": mismatches[:15]}}, indent=2))
    return bool(mismatches)


if __name__ == "__main__":
    sys.exit(main())
