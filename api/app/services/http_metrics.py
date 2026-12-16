"""HTTP request metrics for the API (FR-10.1): rate, errors and latency per route template."""

import time

from prometheus_client import Counter, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUESTS = Counter(
    "minibricks_http_requests_total",
    "API requests by route template and status class",
    ["method", "route", "status"],
)
LATENCY = Histogram(
    "minibricks_http_request_duration_seconds",
    "API request latency by route template",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
SKIP = ("/metrics", "/healthz", "/readyz")


class HttpMetricsMiddleware:
    """Pure ASGI, so streamed responses (log streams, the notebook proxy) are not buffered."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") in SKIP:
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = {"code": 500}

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = scope.get("route")
            # the route template keeps cardinality bounded; unmatched paths share one label
            template = getattr(route, "path", None) or "unmatched"
            method = scope.get("method", "GET")
            REQUESTS.labels(method, template, f"{status['code'] // 100}xx").inc()
            LATENCY.labels(method, template).observe(time.perf_counter() - started)
