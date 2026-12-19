"""Seed operator-provided integration settings without overwriting saved configuration."""
from sqlalchemy import select

from .db import Connection, PrometheusConfig, Session, TracingConfig, settings
from .prometheus import validate_endpoint


def approved_endpoints():
    endpoints = [(PrometheusConfig, settings.prometheus_endpoint),
                 (TracingConfig, settings.jaeger_endpoint)]
    return [(model, validate_endpoint(value)) for model, value in endpoints if value]


def configure_installation():
    approved = approved_endpoints()
    with Session.begin() as s:
        for model, endpoint in approved:
            if not s.get(model, 1):
                s.add(model(id=1, endpoint=endpoint))
        if settings.auto_connect_in_cluster and settings.kube_in_cluster_only:
            if not s.scalar(select(Connection.context).limit(1)):
                s.add(Connection(context="in-cluster"))
