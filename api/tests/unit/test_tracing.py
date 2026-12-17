"""OpenTelemetry tracing (FR-10.5): off by default; on, requests become traces and logs carry the trace ID."""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import Decision
from opentelemetry.trace import SpanKind

from app.services import tracing


def test_off_without_an_otlp_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    assert not tracing.enabled()
    assert tracing.setup(FastAPI()) is False


def test_on_with_an_otlp_endpoint(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://alloy.monitoring:4318")
    assert tracing.enabled()


def test_only_incoming_requests_start_a_trace():
    sampler = tracing.RequestRootSampler()
    assert (
        sampler.should_sample(None, 1, "GET /api/projects", SpanKind.SERVER).decision
        == Decision.RECORD_AND_SAMPLE
    )
    # the scheduler's background queries and calls have no parent request: dropped
    assert sampler.should_sample(None, 1, "SELECT", SpanKind.CLIENT).decision == Decision.DROP
    assert sampler.should_sample(None, 1, "work", SpanKind.INTERNAL).decision == Decision.DROP


def test_log_records_outside_a_span_get_no_trace_id():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
    assert tracing.TraceIdFilter().filter(record)
    assert record.trace_suffix == ""


@pytest.fixture(scope="module")
def traced_app():
    """Set up once: OpenTelemetry allows a single global tracer provider per process, as in the app."""
    from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor

    app = FastAPI()
    seen = {}

    @app.get("/api/ping")
    def ping():
        record = logging.LogRecord("minibricks", logging.INFO, __file__, 1, "inside", None, None)
        tracing.TraceIdFilter().filter(record)
        seen["suffix"] = record.trace_suffix
        return {"ok": True}

    @app.get("/api/sql")
    def sql():
        from sqlalchemy import create_engine, text

        with create_engine("sqlite://").connect() as conn:
            return {"one": conn.execute(text("SELECT 1")).scalar()}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    exporter = InMemorySpanExporter()
    root = logging.getLogger()
    handlers_before = {h: (h.formatter, list(h.filters)) for h in root.handlers}
    assert tracing.setup(app, exporter=exporter)
    yield app, exporter, seen
    FastAPIInstrumentor.uninstrument_app(app)
    for instrumentor in (
        HTTPXClientInstrumentor,
        RequestsInstrumentor,
        BotocoreInstrumentor,
    ):
        instrumentor().uninstrument()
    for handler, (formatter, filters) in handlers_before.items():
        handler.setFormatter(formatter)
        handler.filters = filters


def test_a_request_becomes_a_trace_and_its_logs_carry_the_trace_id(traced_app):
    app, exporter, seen = traced_app
    exporter.clear()
    client = TestClient(app)
    assert client.get("/api/ping").status_code == 200
    assert client.get("/healthz").status_code == 200  # probes are not traced

    from opentelemetry import trace

    trace.get_tracer_provider().force_flush()
    servers = [s for s in exporter.get_finished_spans() if s.kind == SpanKind.SERVER]
    assert [s.attributes.get("http.route") for s in servers] == ["/api/ping"]
    assert seen["suffix"] == f" trace_id={servers[0].context.trace_id:032x}"


def test_sql_inside_a_request_is_a_child_span(traced_app):
    app, exporter, _ = traced_app
    exporter.clear()
    assert TestClient(app).get("/api/sql").json() == {"one": 1}

    from opentelemetry import trace

    trace.get_tracer_provider().force_flush()
    spans = exporter.get_finished_spans()
    server = next(s for s in spans if s.kind == SpanKind.SERVER)
    sql = [s for s in spans if s.attributes.get("db.statement") == "SELECT 1"]
    assert len(sql) == 1
    assert sql[0].parent.span_id == server.context.span_id
    assert sql[0].context.trace_id == server.context.trace_id


def test_jobs_and_endpoints_get_no_tracing_without_a_collector(monkeypatch):
    from app.backends.kubernetes import otlp_egress
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "runner_otlp_endpoint", "")
    assert tracing.runner_env("minibricks-job", "proj-churn", **{"mb.project": "churn"}) == {}
    assert otlp_egress(get_settings()) == []


def test_jobs_and_endpoints_send_traces_to_the_collector(monkeypatch):
    from app.backends.kubernetes import otlp_egress
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "runner_otlp_endpoint", "http://alloy.monitoring.svc.cluster.local:4318")
    env = tracing.runner_env(
        "minibricks-serving", "proj-churn", **{"mb.project": "churn", "mb.model": "a,b=c:1", "mb.empty": ""}
    )
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://alloy.monitoring.svc.cluster.local:4318"
    assert env["OTEL_SERVICE_NAME"] == "minibricks-serving"
    assert (
        env["OTEL_RESOURCE_ATTRIBUTES"] == "k8s.namespace.name=proj-churn,mb.project=churn,mb.model=a_b_c:1"
    )
    # the namespace may reach the collector's pods on the OTLP port, nothing else in monitoring
    [rule] = otlp_egress(s)
    assert rule["ports"] == [{"protocol": "TCP", "port": 4318}]
    assert rule["to"] == [
        {
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "monitoring"}},
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": "alloy"}},
        }
    ]
