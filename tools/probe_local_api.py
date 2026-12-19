"""Exercise the current API and SSE against the disposable M9 database."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx


def main():
    if "/tracemesh_m9_validation_" not in os.environ.get("DATABASE_URL", ""):
        raise SystemExit("Use the disposable M9 validation database")
    root = Path(__file__).resolve().parents[1]
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
        "--host", "127.0.0.1", "--port", "18005", "--no-access-log"], cwd=root / "backend",
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        with httpx.Client(base_url="http://127.0.0.1:18005", timeout=20, trust_env=False) as client:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("API process exited")
                try:
                    if client.get("/ready").is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("API did not become ready")
            for path in ("/ready", "/monitoring/policy", "/monitoring", "/discovery?namespace=independent-demo"):
                start = time.perf_counter()
                response = client.get(path)
                results.append({"path": path, "status": response.status_code,
                                "seconds": time.perf_counter() - start})
                response.raise_for_status()
            with client.stream("GET", "/events") as response:
                response.raise_for_status()
                first = next(response.iter_lines())
                results.append({"path": "/events", "status": response.status_code, "first_line": first})
            usage = subprocess.check_output(
                ["ps", "-o", "rss=,time=", "-p", str(process.pid)], text=True).strip().split()
            results.append({"process_rss_bytes": int(usage[0]) * 1024, "process_cpu_time": usage[1],
                            "note": "One short-lived API process after the probe"})
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    (root / "test-results/m9/api-probe.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
