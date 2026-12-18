"""Dev-only read-only Jaeger bridge when kind port-forward is unreliable."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

from kubernetes import client, config

config.load_kube_config(config_file=".local/dev-kubeconfig", context="kind-tracemesh-dev",
                        persist_config=False)
api = client.ApiClient()
prefix = "/api/v1/namespaces/boutique-dev/services/http:jaeger:16686/proxy"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in ("/api/services", "/api/traces", "/api/operations"):
            self.send_error(404)
            return
        params = parse_qsl(url.query)
        if any(k not in ("service", "start", "end", "limit", "tags", "operation") for k, _ in params):
            self.send_error(400)
            return
        try:
            body = api.call_api(prefix + url.path, "GET", query_params=params,
                                auth_settings=["BearerToken"], response_type="object",
                                _return_http_data_only=True, _request_timeout=(5, 25))
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
        except Exception:
            self.send_error(502, "Jaeger service proxy unavailable")


ThreadingHTTPServer(("127.0.0.1", 16687), Handler).serve_forever()
