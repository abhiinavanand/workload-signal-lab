"""Bounded, resumable validation of the dedicated local test cluster.

The watchdog is a separate process. Only resources carrying this run's label
may be deleted. Ground truth stays in the recorder's files, outside TraceMesh.
"""
import argparse
import ipaddress
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test-results/m7"
LOCAL = ROOT / ".local"
MARKER = LOCAL / "m7-watchdog.json"
STOP = LOCAL / "m7-stop"
CTX = "kind-tracemesh-test"
NS = "demo-app"
K = ["kubectl", "--kubeconfig", str(LOCAL / "tracemesh-test.kubeconfig"), "--context", CTX]
KINDS = "stresschaos,networkchaos,podchaos,httpchaos,iochaos,timechaos"
API = "http://127.0.0.1:8004"
PROM = "http://127.0.0.1:19090"
GATEWAY = "http://127.0.0.1:18080/"
LABEL = "tracemesh-validation-run"
RETRY_INVALID = set()
END = threading.Event()
LOCK = threading.Lock()
PLAN = {"A": ("stresschaos", 120), "B": ("stresschaos", 120),
        "C": ("networkchaos", 120), "D": ("podchaos", 60),
        "E": ("networkchaos", 120), "F": ("httpchaos", 120),
        "G": ("mixed", 120), "H": ("control", 120)}


def run(args, data=None, timeout=15, check=True):
    p = subprocess.run(args, input=data, capture_output=True, text=True, timeout=timeout, check=False)
    if check and p.returncode:
        raise RuntimeError(f"{args[0]} failed: {p.stderr[-1000:]}")
    return p.stdout.strip()


def get(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w") as f:
        json.dump(value, f, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def append(path, value, durable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with LOCK, path.open("a") as f:
        f.write(json.dumps({"timestamp": time.time(), "monotonic_ns": time.monotonic_ns(),
                            "pid": os.getpid(), **value}, allow_nan=False) + "\n")
        f.flush()
        if durable:
            os.fsync(f.fileno())


def k(*args, data=None, timeout=15):
    return run(K + list(args), data, timeout)


def kj(*args):
    return json.loads(k(*args, "-o", "json"))


def pressure():
    raw = run(["docker", "exec", "tracemesh-db-1", "sh", "-c",
               "cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io"], timeout=8)
    p = [float(x.split("avg10=")[1].split()[0]) for x in raw.splitlines()]
    if len(p) != 6 or p[0] > 75 or p[1] > 20 or p[3] > 5 or p[5] > 10:
        raise RuntimeError(f"Severe VM pressure: {p}")
    return p


def identity_guard():
    if run(["kubectl", "--kubeconfig", str(LOCAL / "tracemesh-test.kubeconfig"),
            "config", "current-context"]) != CTX:
        raise RuntimeError("Wrong kubeconfig context")
    if run(["docker", "inspect", "-f", "{{.State.Running}}",
            "tracemesh-dev-control-plane", "rca-research-control-plane"]).split() != ["false", "false"]:
        raise RuntimeError("Original clusters must remain stopped")
    if run(["docker", "inspect", "-f", '{{ index .Config.Labels "io.x-k8s.kind.cluster" }}',
            "tracemesh-test-control-plane"]) != "tracemesh-test":
        raise RuntimeError("Wrong kind container")

def guard():
    identity_guard()
    if k("get", "--raw", "/readyz") != "ok":
        raise RuntimeError("API not ready")
    nodes = kj("get", "nodes")["items"]
    if not nodes or any(not any(c["type"] == "Ready" and c["status"] == "True"
                                for c in n["status"]["conditions"]) for n in nodes):
        raise RuntimeError("Node not Ready")
    return pressure()


def resources():
    return kj("get", KINDS, "-A")["items"]


def cleanup(record):
    """Never delete a resource without checking its unique ownership label."""
    if run(["docker", "inspect", "-f", '{{ index .Config.Labels "io.x-k8s.kind.cluster" }}',
            "tracemesh-test-control-plane"]) != "tracemesh-test":
        raise RuntimeError("Cleanup blocked by wrong test container")
    if run(["kubectl", "--kubeconfig", str(LOCAL / "tracemesh-test.kubeconfig"),
            "config", "current-context"]) != CTX:
        raise RuntimeError("Cleanup blocked by wrong context")
    for obj in resources():
        meta = obj["metadata"]
        if meta.get("namespace") != NS or meta.get("labels", {}).get(LABEL) != record["owner"]:
            continue
        kind, name = obj["kind"], meta["name"]
        k("-n", NS, "delete", kind, name, "--ignore-not-found", "--wait=true", "--timeout=35s", timeout=45)
    if any(o["metadata"].get("labels", {}).get(LABEL) == record["owner"] for o in resources()):
        raise RuntimeError("Owned chaos resources remain")
    if record.get("annotation_owned"):
        ns = kj("get", "namespace", NS)
        if ns["metadata"].get("annotations", {}).get("chaos-mesh.org/inject") == "enabled":
            k("annotate", "namespace", NS, "chaos-mesh.org/inject-")
    MARKER.unlink(missing_ok=True)


def watchdog(parent):
    while True:
        try:
            os.kill(parent, 0)
            alive = True
        except ProcessLookupError:
            alive = False
        if MARKER.exists():
            try:
                record = json.loads(MARKER.read_text())
                emergency = not alive or STOP.exists() or time.time() > record["deadline"]
                try:
                    pressure()
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    emergency = True
                if emergency:
                    append(OUT / "watchdog.jsonl", {"event": "emergency_cleanup", "record": record}, True)
                    STOP.touch()
                    cleanup(record)
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as e:
                append(OUT / "watchdog.jsonl", {"event": "cleanup_error", "error": str(e)}, True)
        if not alive and not MARKER.exists():
            return
        time.sleep(2)


def inventory():
    pods = kj("-n", NS, "get", "pods")["items"]
    deps = kj("-n", NS, "get", "deployments")["items"]
    names = {d["metadata"]["name"]: d for d in deps}
    services = {s["metadata"]["name"]: s for s in kj("-n", NS, "get", "services")["items"]}
    endpoints = {e["metadata"]["name"]: e for e in kj("-n", NS, "get", "endpoints")["items"]}
    result = {}
    for name in ("gateway", "orders", "payments"):
        dep = names[name]
        matches = [p for p in pods if p["metadata"].get("labels", {}).get("app") == name]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one {name} pod")
        pod = matches[0]
        if pod["status"]["phase"] != "Running" or not all(
                c["ready"] for c in pod["status"].get("containerStatuses", [])):
            raise RuntimeError(f"{name} not healthy")
        if dep["spec"]["selector"]["matchLabels"] != {"app": name}:
            raise RuntimeError("Unexpected deployment selector")
        service = services[name]
        ip = ipaddress.IPv4Address(service["spec"]["clusterIP"])
        addresses = [a for subset in endpoints[name].get("subsets", []) for a in subset.get("addresses", [])]
        if (not ip.is_private or service["spec"].get("selector") != {"app": name}
            or len(addresses) != 1 or addresses[0].get("targetRef", {}).get("uid") != pod["metadata"]["uid"]):
            raise RuntimeError(f"Unexpected service endpoint for {name}")
        result[name] = {"service_ip": str(ip), "pod": pod["metadata"]["name"], "pod_uid": pod["metadata"]["uid"],
                        "workload_uid": dep["metadata"]["uid"],
                        "limits": dep["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]}
    return result


def prometheus():
    pod = 'namespace="demo-app",container="app"'
    app = 'namespace="demo-app"'
    q = {
        "cpu_cores": f"sum by (pod) (rate(container_cpu_usage_seconds_total{{{pod}}}[1m]))",
        "throttled_seconds_per_second": f"sum by (pod) (rate(container_cpu_cfs_throttled_seconds_total{{{pod}}}[1m]))",
        "memory_bytes": f"sum by (pod) (container_memory_working_set_bytes{{{pod}}})",
        "requests_per_second": f"sum by (pod) (rate(http_requests_total{{{app}}}[1m]))",
        "error_ratio": f'(sum by (pod) (rate(http_requests_total{{{app},status=~"5.."}}[1m])) or (0 * sum by (pod) (rate(http_requests_total{{{app},status!=""}}[1m])))) / sum by (pod) (rate(http_requests_total{{{app},status!=""}}[1m]))',
        "latency_seconds": f"sum by (pod) (rate(http_request_duration_seconds_sum{{{app}}}[1m])) / sum by (pod) (rate(http_request_duration_seconds_count{{{app}}}[1m]))"}
    import urllib.parse
    return {name: {"query": query, "response": get(PROM + "/api/v1/query?" +
            urllib.parse.urlencode({"query": query}))} for name, query in q.items()}


class ReadinessPending(RuntimeError):
    pass


def check_preflight():
    p = guard()
    inv = inventory()
    if resources():
        raise RuntimeError("Existing chaos resources present")
    health = get(API + "/integrations")
    if health["context"] != CTX or any(v["state"] != "healthy" for v in health["integrations"].values()):
        raise RuntimeError("Integration unhealthy")
    m = get(API + "/monitoring")
    cfg = m["monitoring"]
    if not cfg["enabled"] or cfg["namespaces"] != [NS] or cfg["last_error"] or not cfg["last_success"] or time.time() - cfg["last_success"] > 60:
        raise RuntimeError("Monitoring unavailable or stale")
    if cfg["cycle_summary"]["analysis_status"] != "no_anomalies":
        raise RuntimeError("Monitoring not healthy")
    if any(i["status"] != "Resolved" for i in m["incidents"]):
        raise RuntimeError("Active incident remains")
    ready = get(API + "/onboarding/readiness?namespace=" + NS, 30)
    if ready["trace"].get("verified_edges", 0) < 2 or ready["trace"].get("verified_workloads", 0) < 3:
        raise ReadinessPending("Verified topology unavailable")
    workloads = {w["uid"]: w for w in ready["workloads"]}
    for name, item in inv.items():
        w = workloads.get(item["workload_uid"])
        if not w or w["identity"] != "verified" or not all(w["baselines"][k]["ready"] for k in ("cpuMillicores", "memoryMb", "latencyMs", "errorRate", "throughputRps")):
            raise ReadinessPending(f"{name} baseline or identity unavailable")
        if not all(v["state"] == "healthy" for v in w["metrics"].values()):
            raise ReadinessPending(f"{name} telemetry incomplete")
    return {"pressure": p, "inventory": inv, "integrations": health, "readiness": ready,
            "monitoring": m, "prometheus": prometheus()}


def preflight():
    deadline = time.monotonic() + 90
    while True:
        try:
            return check_preflight()
        except ReadinessPending as exc:
            append(OUT / "readiness-retries.jsonl", {"reason": str(exc)}, True)
            if time.monotonic() >= deadline or STOP.exists():
                raise
            END.wait(5)


def manifest(scenario, target, inv, owner, index=0):
    name = f"m7-{owner}-{index}"
    pod = inv[target]["pod"]
    selector = {"namespaces": [NS], "pods": {NS: [pod]}}
    meta = {"name": name, "namespace": NS, "labels": {LABEL: owner}}
    base = {"mode": "one", "selector": selector, "duration": "120s"}
    if scenario in ("A", "B"):
        kind = "StressChaos"
        base.update(containerNames=["app"], stressors=(
            {"cpu": {"workers": 1, "load": 50}} if scenario == "A" else
            {"memory": {"workers": 1, "size": "32MB"}}))
    elif scenario in ("C", "E"):
        kind = "NetworkChaos"
        destination = "orders" if target == "gateway" else "payments"
        ip = ipaddress.IPv4Address(inv[destination]["service_ip"])
        if not ip.is_private:
            raise RuntimeError("Network destination must be a private demo service IP")
        # The app connects to the Service IP before kube-proxy DNAT.
        base.update(action="delay" if scenario == "C" else "loss", direction="to",
                    externalTargets=[str(ip)])
        base.update({"delay": {"latency": "500ms", "correlation": "0", "jitter": "0ms"}}
                    if scenario == "C" else {"loss": {"loss": "20", "correlation": "0"}})
    elif scenario == "D":
        kind = "PodChaos"
        base.update(action="pod-failure", duration="60s")
    elif scenario == "F":
        kind = "HTTPChaos"
        base.update(target="Response", port=8080, method="GET", path="/",
                    request_headers={"X-Validation-Error": "1"}, replace={"code": 500})
    else:
        raise ValueError(scenario)
    return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": kind,
            "metadata": meta, "spec": base}


def network_probe(pod):
    containers = json.loads(run(["docker", "exec", "tracemesh-test-control-plane",
                                 "crictl", "ps", "-o", "json"]))["containers"]
    matches = [c for c in containers if c["labels"].get("io.kubernetes.pod.namespace") == NS
               and c["labels"].get("io.kubernetes.pod.name") == pod
               and c["metadata"]["name"] == "app"]
    if len(matches) != 1:
        raise RuntimeError("Cannot identify the selected app container for network evidence")
    detail = json.loads(run(["docker", "exec", "tracemesh-test-control-plane",
                             "crictl", "inspect", matches[0]["id"]]))
    pid = str(int(detail["info"]["pid"]))
    return run(["docker", "exec", "tracemesh-test-control-plane", "nsenter", "-t", pid,
                "-n", "tc", "-s", "qdisc", "show", "dev", "eth0"])



def traffic():
    n = 0
    forward = None
    try:
        while not END.is_set():
            if forward is None:
                # Service proxy traffic enters the pod network interface, unlike port-forward.
                forward = subprocess.Popen(K + ["proxy", "--address", "127.0.0.1", "--port", "18082"],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                append(OUT / "forward-events.jsonl", {"event": "started", "pid_forward": forward.pid}, True)
                for _ in range(20):
                    if forward.poll() is not None:
                        break
                    try:
                        with socket.create_connection(("127.0.0.1", 18082), timeout=0.5):
                            break
                    except OSError:
                        END.wait(0.5)
            if forward.poll() is not None:
                append(OUT / "forward-events.jsonl", {"event": "exited", "code": forward.returncode}, True)
                forward = None
                END.wait(2)
                continue
            start = time.monotonic()
            headers = {"X-Validation-Error": "1"} if n % 10 < 3 else {}
            request = urllib.request.Request("http://127.0.0.1:18082/api/v1/namespaces/demo-app/"
                "services/http:gateway:8080/proxy/", headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    response.read()
                    status = response.status
                error = None
            except urllib.error.HTTPError as exc:
                status, error = exc.code, None
            except (OSError, ValueError) as exc:
                status, error = None, str(exc)
            append(OUT / "traffic.jsonl", {"status": status, "error": error,
                   "duration_seconds": time.monotonic() - start, "eligible": n % 10 < 3})
            n += 1
            END.wait(max(0, 1 - (time.monotonic() - start)))
    finally:
        if forward is not None and forward.poll() is None:
            forward.terminate()
            try:
                forward.wait(timeout=5)
            except subprocess.TimeoutExpired:
                forward.kill()
                forward.wait()
            append(OUT / "forward-events.jsonl", {"event": "stopped"}, True)


def sse():
    while not END.is_set():
        try:
            with urllib.request.urlopen(API + "/events", timeout=15) as response:
                event = None
                for raw in response:
                    if END.is_set():
                        return
                    line = raw.decode().strip()
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:") and event:
                        append(OUT / "sse.jsonl", {"event": event, "data": json.loads(line[5:])})
                        event = None
        except (OSError, ValueError) as exc:
            append(OUT / "sse.jsonl", {"event": "disconnected", "error": str(exc)}, True)
            END.wait(2)


def sample(directory, phase):
    now = time.time()
    p = pressure()
    m = get(API + "/monitoring")
    cfg = m["monitoring"]
    if not cfg["enabled"] or cfg["last_error"] or not cfg["last_success"] or now - cfg["last_success"] > 60:
        raise RuntimeError("Monitoring interrupted or stale")
    data = {"phase": phase, "pressure": p, "monitoring": m, "prometheus": prometheus(),
            "cycles": get(API + "/monitoring/cycles?limit=20"),
            "pods": kj("-n", NS, "get", "pods")["items"],
            "targets": get(PROM + "/api/v1/targets")["data"]["activeTargets"]}
    if any(v["response"].get("status") != "success" for v in data["prometheus"].values()):
        raise RuntimeError("Prometheus collection failed")
    if any(t["health"] != "up" for t in data["targets"] if t["labels"].get("job") == "kubelet-cadvisor"):
        raise RuntimeError("Infrastructure scrape target unavailable")
    append(directory / "observations.jsonl", data, True)
    for incident in m["incidents"]:
        if incident["status"] != "Resolved":
            append(directory / "incident-history.jsonl",
                   get(API + "/incidents/" + incident["id"]), True)
    return data


def healthy(data):
    m = data["monitoring"]
    return (m["monitoring"]["cycle_summary"]["analysis_status"] == "no_anomalies"
            and all(i["status"] == "Resolved" for i in m["incidents"])
            and all(w["state"] == "Healthy" for w in m["monitoring"]["snapshot"].values()))


def observe_healthy(directory, minimum, timeout, phase):
    start = time.monotonic()
    consecutive = 0
    last = None
    first = None
    while time.monotonic() - start < timeout:
        if STOP.exists():
            raise RuntimeError("Watchdog requested stop")
        data = sample(directory, phase)
        stamp = data["monitoring"]["monitoring"]["last_success"]
        if stamp != last:
            consecutive = consecutive + 1 if healthy(data) else 0
            last = stamp
            if consecutive == 1:
                first = time.time()
            if not consecutive:
                first = None
        if time.monotonic() - start >= minimum and consecutive >= 3:
            return {"first_verified_healthy": first, "verified_at": time.time(),
                    "distinct_healthy_cycles": consecutive}
        END.wait(15)
    raise RuntimeError(f"{phase} did not recover within {timeout}s")


def targets_for(scenario, repetition):
    names = ["payments", "orders", "gateway"]
    if scenario in ("C", "E"):
        return ["orders" if repetition != 2 else "gateway"]
    if scenario == "F":
        return ["gateway"]
    if scenario == "G":
        return [names[repetition % 3], names[(repetition + 1) % 3]]
    return [] if scenario == "H" else [names[repetition % 3]]


def memory_headroom(target, inv, prom):
    pod = inv[target]["pod"]
    rows = prom["memory_bytes"]["response"]["data"]["result"]
    values = [float(r["value"][1]) for r in rows if r["metric"].get("pod") == pod]
    # The deployment's 128Mi limit is verified before using this bound.
    if inv[target]["limits"].get("memory") != "128Mi" or len(values) != 1:
        raise ScenarioBlocked("Memory limit or measurement unavailable")
    if 128 * 1024**2 - values[0] < 56 * 1024**2:
        raise ScenarioBlocked("Insufficient memory headroom for 32 MiB plus 24 MiB reserve")


class ScenarioBlocked(RuntimeError):
    pass


def fault_impact(directory, record, inventory):
    """Independent evidence checks. These do not consult anomaly or RCA results."""
    rows = [json.loads(line) for line in (directory / "observations.jsonl").read_text().splitlines()]
    before = [r for r in rows if r["phase"] == "pre_fault"]
    during = [r for r in rows if r["phase"] == "fault"]
    if not before or not during:
        return {"confirmed": False, "reason": "Missing observation window"}
    def values(window, metric, pod):
        return [float(v["value"][1]) for row in window
                for v in row["prometheus"][metric]["response"]["data"]["result"]
                if v["metric"].get("pod") == pod]
    def med(v):
        import statistics
        return statistics.median(v) if v else None
    import statistics
    traffic_rows = [json.loads(line) for line in (OUT / "traffic.jsonl").read_text().splitlines()]
    begin = next(e["timestamp"] for e in record["events"] if e["event"] == "create_requested")
    end = next(e["timestamp"] for e in record["events"] if e["event"] == "fault_window_end")
    traffic_window = [r for r in traffic_rows if begin <= r["timestamp"] <= end]
    pre_traffic = [r for r in traffic_rows if before[0]["monotonic_ns"] <= r["monotonic_ns"]
                   < before[-1]["monotonic_ns"]]
    lat_before = med([r["duration_seconds"] for r in pre_traffic if r["status"] == 200])
    lat_after = med([r["duration_seconds"] for r in traffic_window if r["status"] == 200])
    errors = sum(r["status"] is not None and r["status"] >= 500 for r in traffic_window)
    checks = []
    for index, target in enumerate(record["targets"]):
        scenario = ("A" if index == 0 else "B") if record["scenario"] == "G" else record["scenario"]
        pod = inventory[target]["pod"]
        if scenario in ("A", "B"):
            metric = "cpu_cores" if scenario == "A" else "memory_bytes"
            a, b = values(before, metric, pod), values(during, metric, pod)
            threshold = 0.02 if scenario == "A" else 16 * 1024**2
            observed = bool(a and b and max(b) - statistics.median(a) >= threshold)
            detail = {"metric": metric, "before_median": med(a), "fault_max": max(b) if b else None,
                      "minimum_change": threshold}
        elif scenario == "D":
            observed = any(p["metadata"]["name"] == pod and
                not all(c["ready"] for c in p.get("status", {}).get("containerStatuses", []))
                for r in during for p in r["pods"])
            detail = {"pod_readiness_loss": observed}
        elif scenario == "F":
            observed = any(r["eligible"] and r["status"] == 500 for r in traffic_window)
            detail = {"eligible_http_500_observed": observed, "http_5xx": errors}
        else:
            observed = bool(lat_before is not None and lat_after is not None and
                            (lat_after - lat_before >= (0.25 if scenario == "C" else 0.05)
                             or errors > 0))
            detail = {"traffic_median_before": lat_before, "traffic_median_fault": lat_after,
                      "http_5xx": errors}
        checks.append({"target": target, "scenario": scenario, "observed": observed, **detail})
    return {"confirmed": all(c["observed"] for c in checks), "checks": checks,
            "traffic_requests": len(traffic_window), "http_5xx": errors}


def trial(scenario, repetition):
    base_id = f"{scenario}{repetition + 1}"
    trial_id = base_id
    attempt = 1
    while True:
        directory = OUT / "trials" / trial_id
        result_file = directory / "result.json"
        if not result_file.exists():
            break
        previous = json.loads(result_file.read_text())
        if attempt == 1 and base_id in RETRY_INVALID and previous["classification"] == "invalid":
            attempt += 1
            trial_id = f"{base_id}-r{attempt}"
            continue
        if (previous["classification"] == "aborted"
            and not any(e["event"] == "create_requested" for e in previous["events"])
            and (any(e["event"] == "emergency_cleanup_verified" for e in previous["events"])
                 or not MARKER.exists())
            or (previous["classification"] == "aborted"
                and previous.get("reason") in ("Monitoring interrupted or stale", "recovery did not recover within 720s")
                and any(e["event"] in ("emergency_cleanup_verified", "cleanup_verified") for e in previous["events"]))):
            attempt += 1
            trial_id = f"{base_id}-r{attempt}"
            continue
        return previous
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "started.json").exists():
        raise RuntimeError(f"{trial_id} has incomplete evidence; review before resuming")
    owner = uuid4().hex[:16]
    record = {"trial_id": trial_id, "owner": owner, "scenario": scenario,
              "targets": targets_for(scenario, repetition), "started_at": time.time(),
              "classification": "aborted", "events": []}
    write(directory / "started.json", record)
    def event(event_name, **values):
        entry = {"event": event_name, "timestamp": time.time(), **values}
        record["events"].append(entry)
        append(directory / "operations.jsonl", entry, True)
    armed = False
    try:
        event("preflight_start")
        pre = preflight()
        write(directory / "preflight.json", pre)
        inv = pre["inventory"]
        if scenario in ("B", "G"):
            memory_headroom(record["targets"][-1], inv, pre["prometheus"])
        observe_healthy(directory, 45, 180, "pre_fault")
        if scenario == "H":
            event("control_start")
            end = time.monotonic() + PLAN[scenario][1]
            while time.monotonic() < end:
                sample(directory, "control")
                END.wait(15)
            event("control_end")
        else:
            # Recheck immediately before enabling injection.
            pre = preflight()
            if scenario in ("B", "G"):
                memory_headroom(record["targets"][-1], pre["inventory"], pre["prometheus"])
            ns = kj("get", "namespace", NS)
            annotation = ns["metadata"].get("annotations", {}).get("chaos-mesh.org/inject")
            if annotation not in (None, "enabled"):
                raise RuntimeError("Unexpected namespace injection annotation")
            manifests = []
            for index, target in enumerate(record["targets"]):
                kind = ("A" if index == 0 else "B") if scenario == "G" else scenario
                obj = manifest(kind, target, pre["inventory"], owner, index)
                if scenario == "G" and index == 0:
                    obj["spec"]["duration"] = "90s"
                k("create", "--dry-run=server", "-f", "-", data=json.dumps(obj))
                manifests.append(obj)
            write(directory / "manifests.json", manifests)
            write(MARKER, {"owner": owner, "annotation_owned": annotation is None,
                           "deadline": time.time() + 190})
            armed = True
            if annotation is None:
                k("annotate", "namespace", NS, "chaos-mesh.org/inject=enabled")
            for obj in manifests:
                event("create_requested", kind=obj["kind"], name=obj["metadata"]["name"])
                k("create", "-f", "-", data=json.dumps(obj))
            start = time.monotonic()
            injected = set()
            while time.monotonic() - start < 125:
                if STOP.exists():
                    raise RuntimeError("Watchdog requested stop")
                current = resources()
                owned = [o for o in current if o["metadata"].get("labels", {}).get(LABEL) == owner]
                if len(owned) != len(manifests):
                    raise RuntimeError("Unexpected missing or escaped experiment resource")
                for obj in owned:
                    name = obj["metadata"]["name"]
                    conditions = {c["type"]: c["status"] for c in obj.get("status", {}).get("conditions", [])}
                    append(directory / "chaos-status.jsonl", obj)
                    if conditions.get("AllInjected") == "True" and name not in injected:
                        injected.add(name)
                        event("injection_confirmed", name=name, status=obj.get("status"))
                if not injected and time.monotonic() - start > 45:
                    raise RuntimeError("Chaos injection not confirmed within 45 seconds")
                if len(injected) < len(manifests) and time.monotonic() - start > 45:
                    raise RuntimeError("Not all faults confirmed within 45 seconds")
                sample(directory, "fault")
                if scenario in ("C", "E"):
                    append(directory / "network-qdisc.jsonl",
                           {"pod": inv[record["targets"][0]]["pod"],
                            "qdisc": network_probe(inv[record["targets"][0]]["pod"])}, True)
                END.wait(10)
            if len(injected) != len(manifests):
                raise RuntimeError("Injection confirmation incomplete")
            event("fault_window_end")
            cleanup(json.loads(MARKER.read_text()))
            armed = False
            event("cleanup_verified", remaining_chaos=len(resources()))
        recovery = observe_healthy(directory, 300, 720, "recovery")
        event("recovery_verified", **recovery)
        if resources():
            raise RuntimeError("Chaos remains after recovery")
        if scenario == "H":
            record["classification"] = "valid"
        else:
            impact = fault_impact(directory, record, inv)
            write(directory / "independent-impact.json", impact)
            record["classification"] = "valid" if impact["confirmed"] else "invalid"
            if not impact["confirmed"]:
                record["reason"] = "Intended fault impact could not be independently confirmed"
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        record["reason"] = str(exc)
        event("trial_stopped", reason=str(exc))
        if isinstance(exc, ScenarioBlocked):
            record["classification"] = "blocked"
        elif not any(e["event"] == "create_requested" for e in record["events"]):
            record["classification"] = "aborted"
        else:
            record["classification"] = "aborted"
    finally:
        if armed and MARKER.exists():
            try:
                cleanup(json.loads(MARKER.read_text()))
                event("emergency_cleanup_verified")
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                event("cleanup_failed", reason=str(exc))
                STOP.touch()
        record["finished_at"] = time.time()
        write(result_file, record)
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watchdog", type=int)
    parser.add_argument("--execute-approved", action="store_true")
    parser.add_argument("--only", help="Optional comma-separated trial IDs for a bounded run")
    parser.add_argument("--retry-invalid", default="", help="Explicitly retry invalid trials after a documented correction")
    args = parser.parse_args()
    RETRY_INVALID.update(filter(None, args.retry_invalid.split(",")))
    OUT.mkdir(parents=True, exist_ok=True)
    if args.watchdog:
        watchdog(args.watchdog)
        return
    if not args.execute_approved:
        raise SystemExit("Pass --execute-approved only with explicit test-cluster approval")
    if MARKER.exists() or STOP.exists():
        raise SystemExit("Existing stop/armed marker requires operator review")
    guard()
    if resources():
        raise SystemExit("Existing chaos resources; refusing to start")
    wd = subprocess.Popen([sys.executable, __file__, "--watchdog", str(os.getpid())],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True)
    threads = [threading.Thread(target=fn, daemon=True) for fn in (traffic, sse)]
    for thread in threads:
        thread.start()
    schedule = [("H", i) for i in range(3)]
    schedule += [(s, i) for s in "ABCDEFG" for i in range(3)]
    schedule += [("H", i) for i in range(3, 6)]
    write(OUT / "configuration.json", {"context": CTX, "namespace": NS, "plan": PLAN,
          "schedule": [f"{s}{i+1}" for s, i in schedule], "traffic_limit": "1 request/s",
          "recovery_minimum_seconds": 300, "recovery_timeout_seconds": 720,
          "monitoring_api": API, "ground_truth_location": "trial result files only"})
    try:
        observe_healthy(OUT / "session", 60, 600, "warmup")
        for scenario, i in schedule:
            tid = f"{scenario}{i+1}"
            if args.only and tid not in args.only.split(","):
                continue
            print(time.strftime("%H:%M:%S"), "starting", tid, flush=True)
            result = trial(scenario, i)
            print(time.strftime("%H:%M:%S"), tid, result["classification"],
                  result.get("reason", ""), flush=True)
            if result["classification"] == "aborted" or STOP.exists():
                # Any incomplete recovery or infrastructure failure ends the batch.
                break
    finally:
        END.set()
        for thread in threads:
            thread.join(timeout=6)
        if MARKER.exists():
            cleanup(json.loads(MARKER.read_text()))
        wd.terminate()
        wd.wait(timeout=10)


if __name__ == "__main__":
    main()
