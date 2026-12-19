"""Add the example scrape job without replacing the other Prometheus jobs."""
import json
import subprocess
from pathlib import Path

import yaml

KUBECTL = ["kubectl", "--context", "kind-tracemesh-test"]
HERE = Path(__file__).resolve().parent
current = subprocess.check_output(["kubectl", "config", "current-context"], text=True).strip()
if current != "kind-tracemesh-test":
    raise SystemExit("Select kind-tracemesh-test before changing the scrape configuration")
node = subprocess.check_output(["docker", "inspect", "-f", "{{.State.Running}}",
                                "tracemesh-test-control-plane"], text=True).strip()
if node != "true":
    raise SystemExit("The dedicated test node is not running")
raw = subprocess.check_output(KUBECTL + ["-n", "observability-test", "get", "cm", "prometheus",
                                        "-o", "json"], text=True)
config = yaml.safe_load(json.loads(raw)["data"]["prometheus.yml"])
job = yaml.safe_load((HERE / "prometheus-scrape.yaml").read_text())
jobs = config["scrape_configs"]
existing = next((x for x in jobs if x["job_name"] == job["job_name"]), None)
if existing and existing != job:
    raise SystemExit("A different job with this name exists; review it before editing")
if not existing:
    jobs.append(job)
patch = json.dumps({"data": {"prometheus.yml": yaml.safe_dump(config, sort_keys=False)}})
subprocess.run(KUBECTL + ["-n", "observability-test", "patch", "cm", "prometheus", "--type", "merge",
                         "--patch", patch], check=True)
print("Wait for the projected configuration to update, then send SIGHUP to Prometheus.")
