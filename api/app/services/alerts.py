"""Project alert rules (FR-9.4) rendered into Prometheus Operator objects in the project's namespace.

- PrometheusRule `mb-alerts`: one alert per rule, with expressions built here from fixed templates. Every
  alert carries `namespace=<project namespace>`, set by the rule's labels, which override series labels.
- AlertmanagerConfig `mb-alerts`: one route per rule to that rule's channel. The operator adds a
  `namespace=<project namespace>` matcher to every route, so a project only ever receives its own alerts.
- Secret `mb-alert-targets`: the webhook URLs, which never appear in the other two objects.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backends import get_serverless_backend
from app.config import get_settings
from app.models import AlertRule, Project
from app.models.monitoring import (
    ALERT_DRIFT,
    ALERT_ERROR_RATE,
    ALERT_JOB_FAILURE,
    ALERT_LATENCY_P95,
    ALERT_MACHINE_OFFLINE,
)
from app.security import decrypt
from app.services.telemetry import check_name

log = logging.getLogger(__name__)

OBJECT_NAME = "mb-alerts"
SECRET_NAME = "mb-alert-targets"
ALERT_NAMES = {
    ALERT_LATENCY_P95: "MiniBricksEndpointLatencyHigh",
    ALERT_ERROR_RATE: "MiniBricksEndpointErrorsHigh",
    ALERT_DRIFT: "MiniBricksDataDrift",
    ALERT_JOB_FAILURE: "MiniBricksJobFailed",
    ALERT_MACHINE_OFFLINE: "MiniBricksMachineOffline",
}


def rule_key(rule: AlertRule) -> str:
    return "rule-" + rule.id.hex[:12]


def expression(rule: AlertRule, slug: str, namespace: str) -> str:
    t = repr(float(rule.threshold))
    if rule.kind in (ALERT_LATENCY_P95, ALERT_ERROR_RATE, ALERT_DRIFT):
        endpoint = check_name(rule.deployment or "")
        sel = f'namespace="{namespace}",endpoint="{endpoint}"'
        if rule.kind == ALERT_LATENCY_P95:
            return f"histogram_quantile(0.95, sum by (le) (rate(mb_serving_request_seconds_bucket{{{sel}}}[5m]))) > {t}"
        if rule.kind == ALERT_ERROR_RATE:
            return (
                f'(sum(rate(mb_serving_requests_total{{{sel},outcome!="ok"}}[5m]))'
                f" / sum(rate(mb_serving_requests_total{{{sel}}}[5m]))) > {t}"
            )
        return f'max(minibricks_drift_share{{project="{slug}",endpoint="{endpoint}"}}) > {t}'
    if rule.kind == ALERT_JOB_FAILURE:
        return f'max(minibricks_project_failed_jobs_recent{{project="{slug}"}}) > {t}'
    if rule.kind == ALERT_MACHINE_OFFLINE:
        return f'min by (machine) (minibricks_machine_up{{project="{slug}"}}) == 0'
    raise ValueError(f"unknown alert kind {rule.kind}")


def describe(rule: AlertRule) -> str:
    target = f" on {rule.deployment}" if rule.deployment else ""
    return {
        ALERT_LATENCY_P95: f"p95 latency{target} above {rule.threshold:g}s",
        ALERT_ERROR_RATE: f"error rate{target} above {rule.threshold:.0%}",
        ALERT_DRIFT: f"drifted features{target} above {rule.threshold:.0%}",
        ALERT_JOB_FAILURE: "a job failed",
        ALERT_MACHINE_OFFLINE: "a machine went offline",
    }[rule.kind]


def render(project: Project, rules: list[AlertRule]) -> tuple[dict, dict, dict]:
    s = get_settings()
    namespace = f"{s.namespace_prefix}{project.slug}"
    alerts = []
    receivers = [{"name": "none"}]
    routes = []
    targets: dict[str, str] = {}
    for rule in rules:
        key = rule_key(rule)
        labels = {
            "namespace": namespace,
            "project": project.slug,
            "mb_rule": key,
            "severity": "warning",
        }
        if rule.deployment:
            labels["endpoint"] = rule.deployment
        alerts.append(
            {
                "alert": ALERT_NAMES[rule.kind],
                "expr": expression(rule, project.slug, namespace),
                "for": f"{max(0, int(rule.for_minutes))}m",
                "labels": labels,
                "annotations": {
                    "summary": f"[{project.slug}] {rule.name}: {describe(rule)}",
                    "description": "Value: {{ $value }}",
                    "rule_name": rule.name,
                },
            }
        )
        receiver: dict = {"name": key}
        selector = {"name": SECRET_NAME, "key": key}
        target = decrypt(rule.target_encrypted) if rule.target_encrypted else ""
        if rule.channel == "slack" and target:
            receiver["slackConfigs"] = [{"apiURL": selector, "sendResolved": True}]
            targets[key] = target
        elif rule.channel == "discord" and target:
            receiver["discordConfigs"] = [{"apiURL": selector, "sendResolved": True}]
            targets[key] = target
        elif rule.channel == "webhook" and target:
            receiver["webhookConfigs"] = [{"urlSecret": selector, "sendResolved": True}]
            targets[key] = target
        elif rule.channel == "email" and target:
            receiver["emailConfigs"] = [{"to": target, "sendResolved": True}]
        receivers.append(receiver)
        routes.append(
            {
                "receiver": key,
                "matchers": [{"name": "mb_rule", "value": key, "matchType": "="}],
                "continue": False,
            }
        )
    meta = {"name": OBJECT_NAME, "namespace": namespace, "labels": {"minibricks.io/managed": "true"}}
    prometheus_rule = {
        "apiVersion": "monitoring.coreos.com/v1",
        "kind": "PrometheusRule",
        "metadata": meta,
        "spec": {"groups": [{"name": f"minibricks-{project.slug}", "interval": "30s", "rules": alerts}]},
    }
    alertmanager_config = {
        "apiVersion": "monitoring.coreos.com/v1alpha1",
        "kind": "AlertmanagerConfig",
        "metadata": meta,
        "spec": {
            "route": {
                "receiver": "none",
                "groupBy": ["alertname", "mb_rule"],
                "groupWait": "30s",
                "groupInterval": "5m",
                "repeatInterval": "4h",
                "routes": routes,
            },
            "receivers": receivers,
        },
    }
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": SECRET_NAME, "namespace": namespace, "labels": meta["labels"]},
        "type": "Opaque",
        "stringData": targets,
    }
    return prometheus_rule, alertmanager_config, secret


def sync(db: Session, project: Project) -> str | None:
    """Write the project's enabled rules to the cluster. Returns an error message, or None."""
    s = get_settings()
    rules = list(
        db.scalars(
            select(AlertRule)
            .where(AlertRule.project_id == project.id, AlertRule.enabled.is_(True))
            .order_by(AlertRule.created_at)
        )
    )
    backend = get_serverless_backend()
    error = None
    if s.alert_crds_enabled and backend is not None and hasattr(backend, "apply_alerting"):
        try:
            if rules:
                backend.apply_alerting(project.slug, *render(project, rules))
            else:
                backend.delete_alerting(project.slug)
        except Exception as exc:  # noqa: BLE001
            log.exception("could not write the alert rules of %s", project.slug)
            error = f"Could not apply the alert rules: {exc}"[:500]
    for rule in db.scalars(select(AlertRule).where(AlertRule.project_id == project.id)):
        rule.sync_error = error
    db.commit()
    return error
