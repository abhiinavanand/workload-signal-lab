"""Independent instrumented HTTP chain. No fault injection or TraceMesh integration."""
import os
import time

import requests
from flask import Flask, Response, jsonify, request
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.propagate import set_global_textmap
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import Counter, Histogram, CONTENT_TYPE_LATEST, generate_latest

name = os.environ["SERVICE_NAME"]
provider = TracerProvider(resource=Resource.create({"service.name": name}))
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(insecure=True)))
trace.set_tracer_provider(provider)
set_global_textmap(TraceContextTextMapPropagator())
app = Flask(__name__)
FlaskInstrumentor().instrument_app(app, excluded_urls="health,metrics")
RequestsInstrumentor().instrument()
count = Counter("http_requests_total", "Completed application requests", ["status"])
duration = Histogram("http_request_duration_seconds", "Application request duration", ["status"])


@app.before_request
def start():
    from flask import g
    g.started = time.monotonic()


@app.after_request
def record(response):
    from flask import g
    if request.path == "/":
        status = str(response.status_code)
        count.labels(status).inc()
        duration.labels(status).observe(time.monotonic() - g.started)
    return response


@app.get("/health")
def health():
    return "ok"


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)


@app.get("/")
def chain():
    downstream = {"gateway": "http://orders:8080/", "orders": "http://payments:8080/"}
    if name in downstream:
        try:
            response = requests.get(downstream[name], timeout=3)
            response.raise_for_status()
            return jsonify(service=name, downstream=response.json())
        except requests.RequestException:
            return jsonify(service=name, error="downstream unavailable"), 502
    return jsonify(service=name, result="payment accepted")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, threaded=True)
