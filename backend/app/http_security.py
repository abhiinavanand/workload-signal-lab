"""Bound request bodies, identify requests and audit configuration mutations."""
import asyncio
import logging
import time
from uuid import uuid4

from starlette.responses import JSONResponse

from .db import Session
from .security import audit

log = logging.getLogger("tracemesh.requests")
MAX_BODY = 65536


def action_for(path):
    if path.startswith("/monitoring/") or path == "/monitoring":
        return "monitoring_configuration"
    if path in ("/connection", "/prometheus", "/tracing"):
        return "integration_configuration"
    if path.startswith("/notifications"):
        return "notification_configuration"
    if path.startswith("/retention"):
        return "retention_configuration"
    if path.startswith("/workloads/") and path.endswith("/baselines"):
        return "baseline_capture"
    return None


class RequestSecurity:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        state = scope.setdefault("state", {})
        rid = state["request_id"] = str(uuid4())
        start = time.monotonic()
        method, path = scope["method"], scope["path"]
        headers = dict(scope["headers"])
        status = 500
        async def send_response(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-request-id", rid.encode()), (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-store")]
                action = action_for(path)
                if method in ("POST", "PUT", "DELETE", "PATCH") and action and state.get("user"):
                    from types import SimpleNamespace
                    def record():
                        request = SimpleNamespace(state=SimpleNamespace(request_id=rid))
                        with Session.begin() as s:
                            audit(s, request, state["user"]["id"], action,
                                  "success" if status < 400 else "failed")
                    try:
                        await asyncio.to_thread(record)
                    except Exception:
                        log.error("audit write failed")
            await send(message)
        try:
            if method not in ("GET", "HEAD", "OPTIONS"):
                origin = headers.get(b"origin")
                if origin:
                    from urllib.parse import urlsplit
                    parsed = urlsplit(origin.decode("latin1"))
                    host = headers.get(b"host", b"").decode("latin1")
                    if parsed.scheme != scope.get("scheme") or parsed.netloc != host:
                        return await JSONResponse({"detail": "Origin rejected"}, 403)(scope, receive, send_response)
                body = bytearray()
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > MAX_BODY:
                        return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, send_response)
                    if not message.get("more_body", False):
                        break
                original = receive
                sent = False
                async def replay():
                    nonlocal sent
                    if not sent:
                        sent = True
                        return {"type": "http.request", "body": bytes(body), "more_body": False}
                    return await original()
                receive = replay
            await self.app(scope, receive, send_response)
        finally:
            log.info("http_request", extra={"request": {
                "request_id": rid, "method": method, "status": status,
                "elapsed_ms": round((time.monotonic()-start)*1000, 2)}})
