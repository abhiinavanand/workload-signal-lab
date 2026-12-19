"""Bounded read-only traffic for the independent application via local kubectl proxy."""
import argparse
import json
import time
from pathlib import Path

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--seconds", type=int, default=180)
args = parser.parse_args()
if not 1 <= args.seconds <= 600:
    parser.error("seconds must be 1..600")
base = "http://127.0.0.1:18086/api/v1/namespaces/independent-demo/services/http:frontend:8080/proxy"
routes = ["/", "/api/products", "/api/recommendations?productIds=OLJCESPC7Z", "/product/OLJCESPC7Z", "/product/66VCHSJNUP"]
out = Path("test-results/m8/traffic.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
deadline = time.monotonic() + args.seconds
with httpx.Client(timeout=10) as client, out.open("a") as f:
    i = 0
    while time.monotonic() < deadline:
        route = routes[i % len(routes)]
        start = time.time()
        try:
            response = client.get(base + route)
            code, error = response.status_code, None
        except httpx.HTTPError as exc:
            code, error = None, str(exc)
        f.write(json.dumps({"timestamp": start, "route": route, "status": code,
                            "elapsed_seconds": time.time() - start, "error": error}) + "\n")
        f.flush()
        i += 1
        time.sleep(max(0, min(2, deadline - time.monotonic())))
