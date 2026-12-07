import json
import os
import random
import time
from datetime import datetime, timezone
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.trace import Status, StatusCode

endpoint = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "otel-collector-opentelemetry-collector.monitoring.svc.cluster.local:4317",
)
service_name = os.getenv("OTEL_SERVICE_NAME", "api-gateway-sim")

resource = Resource.create({
    "service.name": service_name,
    "deployment.environment": "k3d-lab",
})
provider = TracerProvider(resource=resource)
exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
provider.add_span_processor(BatchSpanProcessor(exporter))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("api.sim.tracer")

endpoints = [
    {"route": "/api/health",   "error_prob": 0.00, "err_code": 503, "err_msg": "DependencyUnavailable"},
    {"route": "/api/orders",   "error_prob": 0.15, "err_code": 500, "err_msg": "OrderDbWriteTimeout"},
    {"route": "/api/payments", "error_prob": 0.50, "err_code": 502, "err_msg": "PaymentUpstreamError"},
]

req_num = 0
while True:
    req_num += 1
    ep = random.choice(endpoints)
    is_error = random.random() < ep["error_prob"]
    status_code = ep["err_code"] if is_error else 200
    latency_ms = random.uniform(80, 260) if is_error else random.uniform(12, 65)

    with tracer.start_as_current_span(f"HTTP {ep['route']}") as span:
        ctx = span.get_span_context()
        trace_id = format(ctx.trace_id, "032x")
        span.set_attribute("http.method", "POST")
        span.set_attribute("http.route", ep["route"])
        span.set_attribute("http.status_code", status_code)
        span.set_attribute("api.error_rate_target", ep["error_prob"])

        time.sleep(latency_ms / 1000.0)

        if is_error:
            span.set_status(Status(StatusCode.ERROR, ep["err_msg"]))
            span.set_attribute("error.type", ep["err_msg"])
        else:
            span.set_status(Status(StatusCode.OK))

    log_record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "service": service_name,
        "route": ep["route"],
        "status": status_code,
        "error": is_error,
        "latency_ms": round(latency_ms, 1),
        "trace_id": trace_id,
    }
    print(json.dumps(log_record), flush=True)
    time.sleep(max(0.0, 1.0 - (latency_ms / 1000.0)))
