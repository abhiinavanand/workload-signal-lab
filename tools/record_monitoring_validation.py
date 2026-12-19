"""External recorder for the explicitly approved test-cluster CPU acceptance trial.

This tool never creates a fault. An armed marker allows emergency removal of
the one named test fault if pressure is severe or the recording times out.
"""
import datetime
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test-results/m5-cpu-acceptance"
MARKER = ROOT / ".local/m5-cpu-trial-armed"
CTX = "kind-tracemesh-test"
K = ["kubectl", "--context", CTX]
stop = threading.Event()
mutex = threading.Lock()


def run(args, timeout=15, check=True):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=check).stdout.strip()


def log(name, data):
    with mutex, (OUT / name).open("a") as f:
        f.write(json.dumps({"monotonic_ns": time.monotonic_ns(), "process_id": os.getpid(), "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(),
                            "timestamp": time.time(), **data}, allow_nan=False) + "\n")
        if name in ("operations.jsonl", "monitoring.jsonl", "incident-details.jsonl", "pressure.jsonl", "recorder-heartbeat.jsonl"):
            f.flush()
            os.fsync(f.fileno())


def get(url, timeout=12):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def pressure():
    raw = run(["docker", "exec", "tracemesh-db-1", "sh", "-c",
               "cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io"], timeout=8)
    return [float(line.split("avg10=")[1].split()[0]) for line in raw.splitlines()]


def emergency_cleanup():
    if not MARKER.exists():
        return
    if run(["docker", "inspect", "-f",
            '{{ index .Config.Labels "io.x-k8s.kind.cluster" }}',
            "tracemesh-test-control-plane"]) != "tracemesh-test":
        log("operations.jsonl", {"event": "cleanup_blocked", "reason": "wrong cluster"})
        return
    try:
        run(K + ["-n", "demo-app", "delete", "stresschaos", "m5-payments-cpu-trial",
                 "--ignore-not-found", "--wait=true", "--timeout=40s"], timeout=50)
        MARKER.unlink(missing_ok=True)
        log("operations.jsonl", {"event": "emergency_cleanup"})
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log("operations.jsonl", {"event": "cleanup_error", "error": str(e)})


def traffic():
    while not stop.is_set():
        start = time.monotonic()
        try:
            with urllib.request.urlopen("http://127.0.0.1:18080/", timeout=5) as r:
                r.read()
                log("traffic.jsonl", {"status": r.status, "duration": time.monotonic() - start})
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log("traffic.jsonl", {"error": str(e)})
        stop.wait(max(0, 1 - (time.monotonic() - start)))


def sse():
    while not stop.is_set():
        try:
            with urllib.request.urlopen("http://127.0.0.1:8002/events", timeout=12) as r:
                event = None
                for raw in r:
                    if stop.is_set():
                        return
                    line = raw.decode().strip()
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:") and event:
                        log("sse.jsonl", {"event": event, "data": json.loads(line[5:])})
                        event = None
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log("sse.jsonl", {"event": "connection_error", "error": str(e)})
            stop.wait(2)


def prometheus():
    pod = 'namespace="demo-app"'
    app = pod + ',container="app"'
    queries = {
        "cpu_cores_1m": f"sum by (pod) (rate(container_cpu_usage_seconds_total{{{app}}}[1m]))",
        "throttle_seconds_per_second": f"sum by (pod) (rate(container_cpu_cfs_throttled_seconds_total{{{app}}}[1m]))",
        "throttle_period_ratio": f"sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{{{app}}}[1m])) / sum by (pod) (rate(container_cpu_cfs_periods_total{{{app}}}[1m]))",
        "throughput_rps": f"sum by (pod) (rate(http_requests_total{{{pod}}}[1m]))",
        "error_ratio": f'(sum by (pod) (rate(http_requests_total{{{pod},status=~"5.."}}[1m])) or (0 * sum by (pod) (rate(http_requests_total{{{pod},status!=""}}[1m])))) / sum by (pod) (rate(http_requests_total{{{pod},status!=""}}[1m]))',
        "latency_seconds": f"sum by (pod) (rate(http_request_duration_seconds_sum{{{pod}}}[1m])) / sum by (pod) (rate(http_request_duration_seconds_count{{{pod}}}[1m]))",
    }
    result = {}
    for key, query in queries.items():
        url = "http://127.0.0.1:19090/api/v1/query?" + urllib.parse.urlencode({"query": query})
        try:
            data = get(url)
            result[key] = {"query": query, "result": data.get("data", {}).get("result"),
                           "status": data.get("status")}
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            result[key] = {"query": query, "error": str(e)}
    return result


def main():
    OUT.mkdir(exist_ok=True)
    if run(["kubectl", "config", "current-context"]) != CTX:
        raise RuntimeError("Wrong context")
    if run(["docker", "inspect", "-f", "{{.State.Running}}",
            "tracemesh-dev-control-plane", "rca-research-control-plane"]).split() != ["false", "false"]:
        raise RuntimeError("Original containers must be stopped")
    for fn in (traffic, sse):
        threading.Thread(target=fn, daemon=True).start()
    log("operations.jsonl", {"event": "recorder_start", "maximum_seconds": 900,
                             "traffic_limit": "one GET per second"})
    start = time.monotonic()
    last_cycle = None
    details = {}
    previous_wall = time.time()
    previous_monotonic = time.monotonic()
    try:
        while time.monotonic() - start < 900:
            try:
                wall, mono = time.time(), time.monotonic()
                log("recorder-heartbeat.jsonl", {"wall_gap_seconds": wall - previous_wall,
                    "monotonic_gap_seconds": mono - previous_monotonic})
                previous_wall, previous_monotonic = wall, mono
                p = pressure()
                log("pressure.jsonl", {"avg10_cpu_some_full_memory_some_full_io_some_full": p})
                if p[0] > 75 or p[1] > 20 or p[3] > 5 or p[5] > 10:
                    raise RuntimeError("severe infrastructure pressure")
                d = get("http://127.0.0.1:8002/monitoring")
                m = d["monitoring"]
                if m["last_success"] != last_cycle:
                    last_cycle = m["last_success"]
                    log("monitoring.jsonl", d)
                for incident in d["incidents"]:
                    key = incident["id"]
                    signature = json.dumps(incident, sort_keys=True)
                    if details.get(key) != signature:
                        log("incident-details.jsonl", get("http://127.0.0.1:8002/incidents/" + key))
                        details[key] = signature
                log("prometheus.jsonl", prometheus())
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                log("operations.jsonl", {"event": "safety_stop", "error": str(e)})
                stop.set()
                emergency_cleanup()
                raise
            stop.wait(5)
    finally:
        stop.set()
        emergency_cleanup()
        log("operations.jsonl", {"event": "recorder_stop"})


if __name__ == "__main__":
    main()
