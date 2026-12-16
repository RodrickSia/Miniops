"""Alert rules render into a PrometheusRule, an AlertmanagerConfig and a Secret in the project namespace."""

import uuid

import pytest

from app.models import AlertRule, Project
from app.security import encrypt
from app.services import alerts


def rule(kind, threshold=0.0, endpoint=None, channel="none", target=None, for_minutes=5, name="r"):
    return AlertRule(
        id=uuid.uuid4(),
        name=name,
        kind=kind,
        deployment=endpoint,
        threshold=threshold,
        for_minutes=for_minutes,
        channel=channel,
        target_encrypted=encrypt(target) if target else None,
        enabled=True,
    )


PROJECT = Project(id=uuid.uuid4(), slug="churn", name="Churn")


@pytest.mark.parametrize(
    "kind,endpoint,needle",
    [
        (
            "latency_p95",
            "churn-api",
            'mb_serving_request_seconds_bucket{namespace="proj-churn",endpoint="churn-api"}',
        ),
        ("error_rate", "churn-api", 'outcome!="ok"'),
        ("drift", "churn-api", 'minibricks_drift_share{project="churn",endpoint="churn-api"}'),
        ("job_failure", None, 'minibricks_project_failed_jobs_recent{project="churn"}'),
        ("machine_offline", None, 'min by (machine) (minibricks_machine_up{project="churn"}) == 0'),
    ],
)
def test_expressions(kind, endpoint, needle):
    expr = alerts.expression(rule(kind, 0.25, endpoint), "churn", "proj-churn")
    assert needle in expr


def test_endpoint_rules_reject_unsafe_endpoint_names():
    with pytest.raises(ValueError):
        alerts.expression(rule("latency_p95", 1, 'x"} or vector(1) #'), "churn", "proj-churn")


def test_render_routes_each_rule_to_its_channel_and_keeps_urls_in_the_secret():
    slack = rule(
        "latency_p95", 0.5, "churn-api", "slack", "https://hooks.slack.com/services/T/B/secret", name="slow"
    )
    discord = rule("drift", 0.3, "churn-api", "discord", "https://discord.com/api/webhooks/1/abc")
    email = rule("job_failure", 0, None, "email", "ops@example.com", for_minutes=0)
    quiet = rule("machine_offline")
    prom, am, secret = alerts.render(PROJECT, [slack, discord, email, quiet])

    assert prom["kind"] == "PrometheusRule" and prom["metadata"]["namespace"] == "proj-churn"
    rules = prom["spec"]["groups"][0]["rules"]
    assert [r["alert"] for r in rules] == [
        "MiniBricksEndpointLatencyHigh",
        "MiniBricksDataDrift",
        "MiniBricksJobFailed",
        "MiniBricksMachineOffline",
    ]
    for r in rules:
        assert r["labels"]["namespace"] == "proj-churn"  # Alertmanager's namespace matcher relies on this
        assert r["labels"]["project"] == "churn"
    assert rules[0]["labels"]["endpoint"] == "churn-api"
    assert rules[2]["for"] == "0m"

    receivers = {r["name"]: r for r in am["spec"]["receivers"]}
    assert receivers[alerts.rule_key(slack)]["slackConfigs"][0]["apiURL"] == {
        "name": "mb-alert-targets",
        "key": alerts.rule_key(slack),
    }
    assert "discordConfigs" in receivers[alerts.rule_key(discord)]
    assert receivers[alerts.rule_key(email)]["emailConfigs"][0]["to"] == "ops@example.com"
    assert set(receivers[alerts.rule_key(quiet)]) == {"name"}
    routes = am["spec"]["route"]["routes"]
    assert [r["matchers"][0]["value"] for r in routes] == [
        alerts.rule_key(x) for x in (slack, discord, email, quiet)
    ]

    assert secret["stringData"] == {
        alerts.rule_key(slack): "https://hooks.slack.com/services/T/B/secret",
        alerts.rule_key(discord): "https://discord.com/api/webhooks/1/abc",
    }
    assert "secret" not in str(prom) + str(am).replace("mb-alert-targets", "")


def test_descriptions_are_readable():
    assert alerts.describe(rule("error_rate", 0.05, "api")) == "error rate on api above 5%"
    assert alerts.describe(rule("latency_p95", 0.5, "api")) == "p95 latency on api above 0.5s"
