"""Independent, bounded read-only integration probes and last-success timestamps."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import httpx

from . import kube
from .credentials import integration_headers
from .prometheus import validate_endpoint

_last = {}
_lock = Lock()


def health(context, prometheus, jaeger):
    def remote(endpoint, path, kind):
        if not endpoint:
            return {"state": "not_configured", "message": "Configure this integration in Settings."}
        try:
            endpoint = validate_endpoint(endpoint)
            with httpx.Client(timeout=6, trust_env=False, follow_redirects=False) as client:
                response = client.get(endpoint + path, headers=integration_headers(endpoint, kind))
                response.raise_for_status()
            return {"state": "healthy", "message": "Endpoint is reachable."}
        except (httpx.HTTPError, ValueError):
            return {
                "state": "unavailable",
                "message": "Endpoint could not be reached or rejected the request.",
                "action": "Check the configured URL, port-forward and backend allowlist.",
            }

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {
            "kubernetes": pool.submit(kube.probe, context),
            "prometheus": pool.submit(remote, prometheus, "/-/ready", "prometheus"),
            "jaeger": pool.submit(remote, jaeger, "/api/services", "jaeger"),
        }
        results = {name: job.result() for name, job in jobs.items()}
    with _lock:
        for name, result in results.items():
            key = (name, {"kubernetes": context, "prometheus": prometheus, "jaeger": jaeger}[name])
            if result["state"] in ("healthy", "limited"):
                _last[key] = time.time()
            result["last_success"] = _last.get(key)
    return results
