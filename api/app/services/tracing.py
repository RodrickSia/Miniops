"""OpenTelemetry tracing for the API (FR-10.5).

Off unless OTEL_EXPORTER_OTLP_ENDPOINT (or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT) is set. When on:

- every incoming HTTP request becomes a trace, with child spans for its SQL queries, outgoing HTTP calls
  (httpx, requests: MLflow, Prometheus, Loki) and AWS calls (botocore: S3, EKS, STS);
- spans go over OTLP/HTTP to the collector (Alloy in the monitoring namespace), which forwards them to
  Tempo;
- log lines written during a request end with ``trace_id=<id>``, so Grafana can jump from a log line in
  Loki to its trace in Tempo, and back.

The standard OTEL_* variables configure the rest (OTEL_SERVICE_NAME, OTEL_RESOURCE_ATTRIBUTES, ...).
Background work (the scheduler loop, its database polling) starts no traces of its own: only requests
do, so Tempo holds what users did rather than a span every few seconds.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import Decision, ParentBased, Sampler, SamplingResult
from opentelemetry.trace import Link, SpanKind, Status, StatusCode
from opentelemetry.util.types import Attributes

log = logging.getLogger(__name__)

# Probes and scrapes arrive every few seconds and tell nothing about what users do.
EXCLUDED_URLS = "healthz,readyz,metrics"


def enabled() -> bool:
    return bool(
        os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    )


class RequestRootSampler(Sampler):
    """Start a trace only for incoming requests (SERVER spans). Child spans follow their parent through
    ParentBased, so a request's SQL and HTTP calls are kept and background polling is dropped."""

    def should_sample(
        self,
        parent_context,
        trace_id: int,
        name: str,
        kind: SpanKind | None = None,
        attributes: Attributes = None,
        links: Sequence[Link] | None = None,
        trace_state=None,
    ) -> SamplingResult:
        if kind == SpanKind.SERVER:
            return SamplingResult(Decision.RECORD_AND_SAMPLE, attributes)
        return SamplingResult(Decision.DROP)

    def get_description(self) -> str:
        return "RequestRootSampler"


class TraceIdFilter(logging.Filter):
    """Adds ``trace_suffix`` (" trace_id=<32 hex>" inside a sampled span, else "") to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = trace.get_current_span().get_span_context()
        record.trace_suffix = (
            f" trace_id={ctx.trace_id:032x}" if ctx.is_valid and ctx.trace_flags.sampled else ""
        )
        return True


def _trace_sql(tracer: trace.Tracer) -> None:
    """One CLIENT span per SQL statement run inside a traced request, through SQLAlchemy's engine events
    (registered on the Engine class, so engines created later are covered). Statements outside a request
    (the scheduler's polling) are skipped. The opentelemetry SQLAlchemy instrumentor is not used: it also
    patches the asyncio engine, which needs greenlet, an extra the API does not install."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    if getattr(_trace_sql, "done", False):
        return
    _trace_sql.done = True

    @event.listens_for(Engine, "before_cursor_execute")
    def _start(conn, cursor, statement, parameters, context, executemany):
        if context is None or not trace.get_current_span().get_span_context().is_valid:
            return
        verb = (statement or "SQL").split(None, 1)[0].upper()
        context._mb_span = tracer.start_span(
            f"{verb} {conn.engine.url.database or ''}".strip(),
            kind=SpanKind.CLIENT,
            attributes={
                "db.system": "postgresql",
                "db.name": conn.engine.url.database or "",
                "db.statement": (statement or "")[:2000],
                "server.address": conn.engine.url.host or "",
            },
        )

    @event.listens_for(Engine, "after_cursor_execute")
    def _end(conn, cursor, statement, parameters, context, executemany):
        span = getattr(context, "_mb_span", None)
        if span is not None:
            span.end()
            context._mb_span = None

    @event.listens_for(Engine, "handle_error")
    def _error(exception_context):
        span = getattr(exception_context.execution_context, "_mb_span", None)
        if span is not None:
            span.record_exception(exception_context.original_exception)
            span.set_status(Status(StatusCode.ERROR))
            span.end()
            exception_context.execution_context._mb_span = None


def _add_trace_ids_to_logs() -> None:
    """The root handler (app logs) and uvicorn's access log end each line with the trace ID."""
    trace_filter = TraceIdFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(trace_filter)
        if handler.formatter is not None and "%(trace_suffix)s" not in (handler.formatter._fmt or ""):
            handler.setFormatter(
                logging.Formatter((handler.formatter._fmt or "%(message)s") + "%(trace_suffix)s")
            )
    try:
        from uvicorn.logging import AccessFormatter
    except ImportError:  # pragma: no cover - uvicorn is always installed with the API
        return
    for handler in logging.getLogger("uvicorn.access").handlers:
        handler.addFilter(trace_filter)
        fmt = handler.formatter._fmt if handler.formatter is not None else None
        if fmt and "%(trace_suffix)s" not in fmt:
            handler.setFormatter(AccessFormatter(fmt=fmt + "%(trace_suffix)s", use_colors=False))


def runner_env(service: str, namespace: str, **attributes: str) -> dict[str, str]:
    """OTEL_* variables for a job or an endpoint in a project namespace, or {} when no collector is set.

    Only for work running in the cluster: machines outside it cannot reach the collector. The namespace goes
    into the resource so Grafana can jump from a span to that namespace's logs.
    """
    from app.config import get_settings

    endpoint = get_settings().runner_otlp_endpoint
    if not endpoint:
        return {}
    resource = {"k8s.namespace.name": namespace, **{k: v for k, v in attributes.items() if v}}
    return {
        "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
        "OTEL_SERVICE_NAME": service,
        # values are slugs, names and versions; commas and equals signs would break the list
        "OTEL_RESOURCE_ATTRIBUTES": ",".join(
            f"{k}={str(v).replace(',', '_').replace('=', '_')}" for k, v in resource.items()
        ),
    }


def setup(app: FastAPI, exporter: SpanExporter | None = None) -> bool:
    """Instrument the app. Returns False (and changes nothing) when tracing is off and no exporter is given.

    SQL spans come from engine events, so engines created before or after this call are both covered.
    """
    if exporter is None and not enabled():
        return False
    from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor

    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter()  # endpoint and headers from the OTEL_EXPORTER_OTLP_* variables
    # Resource.create reads OTEL_SERVICE_NAME and OTEL_RESOURCE_ATTRIBUTES; the default name is the API's.
    resource = Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", "minibricks-api")})
    provider = TracerProvider(resource=resource, sampler=ParentBased(root=RequestRootSampler()))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls=EXCLUDED_URLS)
    _trace_sql(provider.get_tracer(__name__))
    HTTPXClientInstrumentor().instrument(tracer_provider=provider)
    RequestsInstrumentor().instrument(tracer_provider=provider)
    BotocoreInstrumentor().instrument(tracer_provider=provider)
    _add_trace_ids_to_logs()
    log.info(
        "tracing on: spans go to %s", os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "the given exporter")
    )
    return True
