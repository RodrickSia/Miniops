"""Read-only clients for Prometheus and Loki, and the query templates behind the project monitoring page.

Users never send PromQL or LogQL. Every query is built here from a fixed template, and the project's
namespace is put into each selector on the server, so a project can only read its own series and logs
(FR-9.1, FR-9.5, D16).
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class TelemetryUnavailable(Exception):
    """Prometheus or Loki is not configured or not reachable."""


def check_name(value: str) -> str:
    """Endpoint and run names go into label matchers: only allow what the platform itself creates."""
    if not NAME_RE.match(value or ""):
        raise ValueError(f"invalid name {value!r}")
    return value


def logql_text(value: str) -> str:
    """A LogQL string literal for a user's search text."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


# --- PromQL templates --------------------------------------------------------------------------------


def _sel(namespace: str, endpoint: str | None = None, extra: str = "") -> str:
    parts = [f'namespace="{namespace}"']
    if endpoint:
        parts.append(f'endpoint="{check_name(endpoint)}"')
    if extra:
        parts.append(extra)
    return "{" + ",".join(parts) + "}"


def endpoint_queries(namespace: str, endpoint: str | None = None) -> dict[str, str]:
    """Serving pods are scraped with project, endpoint and model_version taken from their pod labels."""
    sel = _sel(namespace, endpoint)
    err = _sel(namespace, endpoint, 'outcome!="ok"')
    by = "endpoint, model_version"
    return {
        "rps": f"sum by ({by}) (rate(mb_serving_requests_total{sel}[5m]))",
        "error_rate": (
            f"sum by ({by}) (rate(mb_serving_requests_total{err}[5m]))"
            f" / clamp_min(sum by ({by}) (rate(mb_serving_requests_total{sel}[5m])), 1e-9)"
        ),
        "p50": f"histogram_quantile(0.5, sum by ({by}, le) (rate(mb_serving_request_seconds_bucket{sel}[5m])))",
        "p95": f"histogram_quantile(0.95, sum by ({by}, le) (rate(mb_serving_request_seconds_bucket{sel}[5m])))",
        "p99": f"histogram_quantile(0.99, sum by ({by}, le) (rate(mb_serving_request_seconds_bucket{sel}[5m])))",
    }


def prediction_queries(namespace: str, endpoint: str, window: str = "1h") -> dict[str, str]:
    sel = _sel(namespace, endpoint)
    return {
        # classifiers: one series per predicted class
        "classes": f"sum by (model_version, value) (increase(mb_serving_predictions_total{sel}[{window}]))",
        # regressors: a histogram whose buckets come from the model's first predictions
        "buckets": f"sum by (model_version, le) (increase(mb_serving_prediction_value_bucket{sel}[{window}]))",
    }


def workload_queries(namespace: str) -> dict[str, str]:
    """CPU and memory of the project's pods (cAdvisor) and its ResourceQuota (kube-state-metrics)."""
    sel = _sel(namespace, extra='container!="",container!="POD"')
    return {
        "cpu": f"sum by (pod) (rate(container_cpu_usage_seconds_total{sel}[5m]))",
        "memory": f"sum by (pod) (container_memory_working_set_bytes{sel})",
        "quota": f"kube_resourcequota{_sel(namespace)}",
    }


def machine_queries(slug: str) -> dict[str, str]:
    """BYO machine metrics pushed by the agent and exported by the API leader with a server-side project label."""
    sel = '{project="' + slug + '"}'
    return {
        "cpu": f"max by (machine) (minibricks_machine_cpu_percent{sel})",
        "memory": f"max by (machine) (minibricks_machine_memory_percent{sel})",
        "disk": f"max by (machine) (minibricks_machine_disk_percent{sel})",
        "up": f"max by (machine) (minibricks_machine_up{sel})",
    }


def drift_query(slug: str, endpoint: str) -> str:
    return (
        'max by (feature) (minibricks_drift_score{project="'
        + slug
        + f'",endpoint="{check_name(endpoint)}"'
        + "})"
    )


def firing_alerts_query(namespace: str) -> str:
    return 'ALERTS{alertstate="firing",' + f'namespace="{namespace}"' + "}"


def logs_query(namespace: str, text: str = "", run: str = "", endpoint: str = "", kind: str = "") -> str:
    labels = [f'namespace="{namespace}"']
    if run:
        labels.append(f'run_id="{check_name(run)}"')
    if endpoint:
        labels.append(f'endpoint="{check_name(endpoint)}"')
    if kind:
        labels.append(f'kind="{check_name(kind)}"')
    query = "{" + ",".join(labels) + "}"
    if text:
        query += f" |= {logql_text(text)}"
    return query


# --- clients -----------------------------------------------------------------------------------------


@dataclass
class Series:
    labels: dict
    values: list[tuple[float, float]]


class Telemetry:
    def __init__(self, prometheus_url: str, loki_url: str, timeout: float = 10.0) -> None:
        self.prometheus_url = prometheus_url.rstrip("/")
        self.loki_url = loki_url.rstrip("/")
        self.timeout = timeout

    @property
    def metrics_enabled(self) -> bool:
        return bool(self.prometheus_url)

    @property
    def logs_enabled(self) -> bool:
        return bool(self.loki_url)

    def _get(self, base: str, path: str, params: dict) -> dict:
        if not base:
            raise TelemetryUnavailable("not configured")
        try:
            resp = httpx.get(base + path, params=params, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise TelemetryUnavailable(str(exc)) from exc
        if resp.status_code >= 400:
            raise TelemetryUnavailable(f"{resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        if body.get("status") != "success":
            raise TelemetryUnavailable(str(body.get("error") or body)[:200])
        return body["data"]

    def query(self, promql: str) -> list[Series]:
        data = self._get(self.prometheus_url, "/api/v1/query", {"query": promql})
        return [
            Series(labels=r["metric"], values=[(float(r["value"][0]), _num(r["value"][1]))])
            for r in data.get("result", [])
        ]

    def query_range(self, promql: str, seconds: int, step: int | None = None) -> list[Series]:
        end = time.time()
        step = step or max(15, seconds // 120)
        data = self._get(
            self.prometheus_url,
            "/api/v1/query_range",
            {"query": promql, "start": end - seconds, "end": end, "step": step},
        )
        return [
            Series(labels=r["metric"], values=[(float(t), _num(v)) for t, v in r.get("values", [])])
            for r in data.get("result", [])
        ]

    def logs(self, logql: str, seconds: int, limit: int) -> list[dict]:
        end = time.time_ns()
        data = self._get(
            self.loki_url,
            "/loki/api/v1/query_range",
            {
                "query": logql,
                "start": end - seconds * 1_000_000_000,
                "end": end,
                "limit": limit,
                "direction": "backward",
            },
        )
        lines = []
        for stream in data.get("result", []):
            labels = stream.get("stream", {})
            for ts, line in stream.get("values", []):
                lines.append(
                    {
                        "ts": int(ts) / 1e9,
                        "line": line,
                        "pod": labels.get("pod"),
                        "container": labels.get("container"),
                        "run_id": labels.get("run_id"),
                        "endpoint": labels.get("endpoint"),
                        "kind": labels.get("kind"),
                    }
                )
        lines.sort(key=lambda item: item["ts"], reverse=True)
        return lines[:limit]


def _num(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if number != number else number  # NaN (no traffic) reads as 0


_telemetry: Telemetry | None = None


def get_telemetry() -> Telemetry:
    global _telemetry
    if _telemetry is None:
        s = get_settings()
        _telemetry = Telemetry(s.prometheus_url, s.loki_url)
    return _telemetry


def set_telemetry(telemetry: Telemetry | None) -> None:
    global _telemetry
    _telemetry = telemetry
