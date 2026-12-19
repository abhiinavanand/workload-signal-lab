"""Allowlisted origins and environment-only integration credentials."""
import ipaddress
from urllib.parse import urlsplit

from .db import settings


def validate_origin(value, allowed_hosts):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or parsed.path not in ("", "/") or not port and parsed.netloc.endswith(":")):
            raise ValueError()
        allowed = {h.strip().lower() for h in allowed_hosts.split(",") if h.strip()}
        if host.lower() not in allowed:
            raise ValueError()
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip and (ip.is_link_local or ip.is_multicast or ip.is_unspecified):
            raise ValueError()
        return value.rstrip("/")
    except ValueError:
        raise ValueError("Use an approved HTTP(S) origin without credentials or query parameters") from None


def integration_headers(endpoint, kind):
    token = (settings.prometheus_bearer_token if kind == "prometheus"
             else settings.jaeger_bearer_token).get_secret_value()
    origin = (settings.prometheus_credential_origin if kind == "prometheus"
              else settings.jaeger_credential_origin)
    if token and endpoint != origin.rstrip("/"):
        raise ValueError("Integration credentials are bound to a configured origin")
    if token and urlsplit(endpoint).scheme != "https" and not settings.allow_insecure_integration_auth:
        raise ValueError("Integration credentials require HTTPS")
    return {"Authorization": "Bearer " + token} if token else {}
