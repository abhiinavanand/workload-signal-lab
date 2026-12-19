"""Synthetic fixtures checked against the original JS research engine."""
import json
from pathlib import Path

import networkx as nx

from app.rca import METHODS, rank
from app.research import research_observations


def test_research_golden():
    fixture = json.loads((Path(__file__).parent / "fixtures/rca_research_golden.json").read_text())
    topology = fixture["topology"]
    graph = nx.DiGraph()
    graph.add_nodes_from(d["name"] for d in topology["deployments"])
    graph.add_edges_from((e["source"], e["target"]) for e in topology["inferredDependencies"])
    for method in METHODS:
        observations = research_observations(fixture["frames"], fixture["baseline"],
                                             2 if method == "evidence_topology_aware" else 1)
        result = rank(observations, graph, method, research_compatible=True)
        expected = fixture["expected"][method]
        assert [c["uid"] for c in result["candidates"]] == expected["order"]
        for candidate in result["candidates"]:
            scores = expected["scores"][candidate["uid"]]
            for key, js_key in (("score", "total"), ("anomaly_score", "anomalyScore"),
                                ("propagation_score", "propagationScore"), ("temporal_score", "temporalScore")):
                assert abs(candidate[key] - scores[js_key]) <= 0.00011
