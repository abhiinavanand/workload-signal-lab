"""Independent HTTP example using standard OpenTelemetry instrumentation."""
import os

import requests
from flask import Flask, jsonify
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.propagate import set_global_textmap

name = os.environ["SERVICE_NAME"]
provider = TracerProvider(resource=Resource.create({"service.name": name}))
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(insecure=True)))
trace.set_tracer_provider(provider)
set_global_textmap(TraceContextTextMapPropagator())
app = Flask(__name__)
FlaskInstrumentor().instrument_app(app, excluded_urls="health")
RequestsInstrumentor().instrument()


@app.get("/health")
def health():
    return "ok"


@app.get("/")
def request_chain():
    downstream = {"gateway": os.getenv("ORDERS_URL", "http://orders:8080/"),
                  "orders": os.getenv("PAYMENTS_URL", "http://payments:8080/")}
    if name in downstream:
        response = requests.get(downstream[name], timeout=5)
        response.raise_for_status()
        return jsonify(service=name, downstream=response.json())
    return jsonify(service=name, result="payment accepted")


if __name__ == "__main__":
    app.run(host=os.getenv("BIND_HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8080")), threaded=True)
