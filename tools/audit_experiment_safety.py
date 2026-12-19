"""Independent read-only scope and cleanup audit for the local validation runner."""
import json
import os
import subprocess
import sys
import time

from experimental_validation import (
    MARKER,
    NS,
    OUT,
    STOP,
    append,
    guard,
    inventory,
    network_probe,
    resources,
    run,
)


def main(parent):
    guard()
    inv = inventory()
    pods = {x["pod"] for x in inv.values()}
    services = {x["service_ip"] for x in inv.values()}
    was_armed = False
    while True:
        try:
            os.kill(parent, 0)
            alive = True
        except ProcessLookupError:
            alive = False
        try:
            if MARKER.exists():
                was_armed = True
                marker = json.loads(MARKER.read_text())
                owned = [o for o in resources() if o["metadata"].get("labels", {}).get(
                    "tracemesh-validation-run") == marker["owner"]]
                for obj in owned:
                    spec = obj["spec"]
                    selector = spec.get("selector", {})
                    selected = selector.get("pods", {}).get(NS, [])
                    if (obj["metadata"].get("namespace") != NS or selector.get("namespaces") != [NS]
                        or len(selected) != 1 or not set(selected) <= pods
                        or spec.get("remoteCluster") or spec.get("target") not in (None, "Response")
                        or not set(spec.get("externalTargets", [])) <= services):
                        raise RuntimeError("Experiment scope escaped the approved application")
                    for rec in obj.get("status", {}).get("experiment", {}).get("containerRecords", []):
                        identity = rec.get("id", "").split("/")
                        if len(identity) >= 2 and (identity[0] != NS or identity[1] not in selected):
                            raise RuntimeError("Unexpected injected container")
            elif was_armed:
                # Check only the dedicated application's pod network namespaces.
                for pod in pods:
                    qdisc = network_probe(pod)
                    if "qdisc netem" in qdisc:
                        raise RuntimeError("Residual network impairment in " + pod)
                processes = run(["docker", "exec", "tracemesh-test-control-plane",
                                 "ps", "-eo", "pid,args"])
                if any("stress-ng" in line for line in processes.splitlines()):
                    raise RuntimeError("Residual stress process on test node")
                append(OUT / "cleanup-audit.jsonl", {"event": "clean", "pods": sorted(pods)}, True)
                was_armed = False
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
            append(OUT / "cleanup-audit.jsonl", {"event": "safety_stop", "reason": str(exc)}, True)
            STOP.touch()
        if not alive:
            return
        time.sleep(5 if MARKER.exists() else 15)


if __name__ == "__main__":
    main(int(sys.argv[1]))
