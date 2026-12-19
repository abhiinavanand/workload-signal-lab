"""Offline checks for the validation harness and evidence replay."""
import json
import sys
from pathlib import Path

import pytest

from app import validation_evidence

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools import evaluate_experiments as evaluation  # noqa: E402
from tools import experimental_validation as harness  # noqa: E402


@pytest.mark.parametrize("scenario", list("ABCDEF"))
def test_manifest_is_scoped_to_selected_pods(scenario):
    inventory = {"orders": {"pod": "orders-1", "service_ip": "10.96.0.1"},
                 "payments": {"pod": "payments-1", "service_ip": "10.96.0.2"}}
    obj = harness.manifest(scenario, "orders", inventory, "0123456789abcdef")
    assert obj["metadata"]["namespace"] == "demo-app"
    assert obj["spec"]["selector"] == {
        "namespaces": ["demo-app"], "pods": {"demo-app": ["orders-1"]}}
    assert obj["spec"]["duration"] == ("60s" if scenario == "D" else "120s")
    if scenario in "CE":
        assert obj["spec"]["externalTargets"] == ["10.96.0.2"]
    if scenario == "F":
        assert obj["spec"]["request_headers"] == {"X-Validation-Error": "1"}
        assert obj["spec"]["replace"]["code"] == 500


def test_snapshot_capture_is_opt_in(monkeypatch, tmp_path):
    monkeypatch.delenv("TRACEMESH_VALIDATION_SNAPSHOT_DIR", raising=False)
    validation_evidence.capture(123, {})
    monkeypatch.setenv("TRACEMESH_VALIDATION_SNAPSHOT_DIR", str(tmp_path))
    combined = {"observations": {}, "nodes": [], "verified_edges": [], "candidates": [],
                "suspected_roots": [], "telemetry_states": {}, "coverage": {}}
    validation_evidence.capture(123, combined)
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["timestamp"] == 123


def test_replay_uses_identical_evidence_and_falls_back_without_edges():
    snap = {"observations": {"uid": {"metrics": {}, "lifecycle": [], "evaluated_at": 123}},
            "verified_edges": []}
    results = evaluation.replay(snap)
    assert set(results) == set(evaluation.rca.METHODS)
    assert all(r["algorithm"] == "anomaly_only" and not r["candidates"] for r in results.values())


def test_no_division_by_zero_or_invented_timing():
    assert evaluation.ratio(0, 0) is None
    assert evaluation.stats([])["mean"] is None
