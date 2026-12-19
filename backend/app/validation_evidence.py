"""Opt-in local capture of the exact monitoring inputs for offline evaluation."""
import json
import os
from pathlib import Path
from uuid import uuid4


def capture(now, combined):
    directory = os.environ.get("TRACEMESH_VALIDATION_SNAPSHOT_DIR")
    if not directory:
        return
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    name = f"{now:.6f}-{uuid4()}"
    temporary = path / (name + ".tmp")
    with temporary.open("x") as f:
        json.dump({"timestamp": now, "observations": combined["observations"],
                   "nodes": combined["nodes"], "verified_edges": combined["verified_edges"],
                   "candidates": combined["candidates"],
                   "suspected_roots": combined["suspected_roots"],
                   "telemetry_states": combined["telemetry_states"],
                   "coverage": combined["coverage"]}, f, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    temporary.rename(path / (name + ".json"))
