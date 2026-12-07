import json
import os
import random
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

traces_url = os.getenv(
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "http://otel-collector-opentelemetry-collector.monitoring.svc.cluster.local:4318/v1/traces",
)
service_name = os.getenv("OTEL_SERVICE_NAME", "api-gateway-sim")

endpoints = [
    {"route": "/api/health",   "error_prob": 0.00, "err_code": 503, "err_msg": "DependencyUnavailable"},
    {"route": "/api/orders",   "error_prob": 0.15, "err_code": 500, "err_msg": "OrderDbWriteTimeout"},
    {"route": "/api/payments", "error_prob": 0.50, "err_code": 502, "err_msg": "PaymentUpstreamError"},
]


def send_span(route: str, status_code: int, is_error: bool, err_msg: str, latency_ms: float, error_prob: float) -> str:
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    now_ns = time.time_ns()
    start_ns = now_ns - int(latency_ms * 1_000_000)

    attributes = [
        {"key": "http.method", "value": {"stringValue": "POST"}},
        {"key": "http.route", "value": {"stringValue": route}},
        {"key": "http.status_code", "value": {"intValue": str(status_code)}},
        {"key": "api.error_rate_target", "value": {"doubleValue": error_prob}},
    ]
    if is_error:
        attributes.append({"key": "error.type", "value": {"stringValue": err_msg}})

    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": service_name}},
                        {"key": "deployment.environment", "value": {"stringValue": "k3d-lab"}},
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "api.sim.tracer"},
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": span_id,
                                "name": f"HTTP {route}",
                                "kind": 2,
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(now_ns),
                                "attributes": attributes,
                                "status": {
                                    "code": 2 if is_error else 1,
                                    "message": err_msg if is_error else "",
                                },
                            }
                        ],
                    }
                ],
            }
        ]
    }

    req = urllib.request.Request(
        traces_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        resp.read()
    return trace_id


while True:
    ep = random.choice(endpoints)
    is_error = random.random() < ep["error_prob"]
    status_code = ep["err_code"] if is_error else 200
    latency_ms = random.uniform(80, 260) if is_error else random.uniform(12, 65)

    time.sleep(latency_ms / 1000.0)

    try:
        trace_id = send_span(
            route=ep["route"],
            status_code=status_code,
            is_error=is_error,
            err_msg=ep["err_msg"],
            latency_ms=latency_ms,
            error_prob=ep["error_prob"],
        )
        export_ok = True
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        trace_id = ""
        export_ok = False
        print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "export_error": str(exc)}), flush=True)

    log_record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "service": service_name,
        "route": ep["route"],
        "status": status_code,
        "error": is_error,
        "latency_ms": round(latency_ms, 1),
        "trace_id": trace_id,
        "exported": export_ok,
    }
    print(json.dumps(log_record), flush=True)
    time.sleep(max(0.0, 1.0 - (latency_ms / 1000.0)))
