"""Project monitoring (FR-9): scoped queries, job statistics, inference logging, drift, alert rules."""

import io
import json
import uuid
from datetime import timedelta

import pandas as pd
import pytest
from prometheus_client import generate_latest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope, utcnow
from app.models import DatasetVersion, DriftReport, InferenceBatch, Project, Run
from app.scheduler.loop import tick
from app.security import TOKEN_DEPLOYMENT, create_run_token, decode_token
from app.services import drift, platform_metrics
from app.services.telemetry import Series
from tests.integration.conftest import make_project, signup

CSV = b"age,plan,churned\n" + b"".join(
    f"{20 + i % 40},{'pro' if i % 3 else 'free'},{i % 2}\n".encode() for i in range(60)
)


def parquet(rows: list[dict]) -> bytes:
    buffer = io.BytesIO()
    pd.DataFrame(rows).to_parquet(buffer, index=False)
    return buffer.getvalue()


@pytest.fixture
def deployed(client, backend, mlflow, s3, telemetry):
    """alice's project with a dataset, a job trained on it, a registered model and a ready endpoint."""
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    up = client.post(
        f"/api/projects/{slug}/datasets",
        data={"name": "customers"},
        files={"file": ("customers.csv", CSV, "text/csv")},
        headers=alice,
    )
    assert up.status_code == 201, up.text
    mlflow_run = mlflow.add_run(slug, {"accuracy": 0.91})
    with session_scope() as db:
        project = db.scalar(select(Project).where(Project.slug == slug))
        version = db.scalar(select(DatasetVersion))
        db.add(
            Run(
                project_id=project.id,
                kind="job",
                name="train",
                status="succeeded",
                image="x",
                mlflow_run_id=mlflow_run,
                dataset_version_id=version.id,
            )
        )
        db.commit()
    client.post(f"/api/projects/{slug}/models", json={"name": "churn", "run_id": mlflow_run}, headers=alice)
    created = client.post(
        f"/api/projects/{slug}/deployments",
        json={"name": "churn-api", "model": "churn", "version": "1"},
        headers=alice,
    )
    assert created.status_code == 201, created.text
    tick()
    tick(slow=True)
    return {"headers": alice, "slug": slug, "payload": backend.deployments["churn-api"][0]}


def test_serving_pods_get_a_deployment_token_and_logging_options(deployed):
    payload = deployed["payload"]
    claims = decode_token(payload.secret_env["MB_TOKEN"])
    assert claims["typ"] == TOKEN_DEPLOYMENT
    assert payload.env["MB_LOG_SAMPLE_RATE"] == "1.0"
    assert json.loads(payload.env["MB_PII_FIELDS"]) == []
    assert payload.env["MB_API_URL"] == get_settings().internal_url


def test_inference_upload_is_stored_per_project(client, deployed, s3):
    token = deployed["payload"].secret_env["MB_TOKEN"]
    body = parquet([{"age": 30, "plan": "pro", "_prediction": 1}])
    headers = {"Authorization": f"Bearer {token}", "X-MB-Rows": "1", "X-MB-Model-Version": "1"}
    resp = client.post("/api/serving/inference", content=body, headers=headers)
    assert resp.status_code == 200, resp.text
    key = resp.json()["key"]
    assert key.startswith(f"{deployed['slug']}/inference/churn-api/date=") and key.endswith(".parquet")
    stored = s3.get_object(Bucket=get_settings().s3_data_bucket, Key=key)["Body"].read()
    assert stored == body

    assert client.post("/api/serving/inference", content=b"not parquet", headers=headers).status_code == 422
    bad = {**headers, "Authorization": "Bearer nope"}
    assert client.post("/api/serving/inference", content=body, headers=bad).status_code == 401
    user = {**headers, **deployed["headers"]}  # a user's own token is not a serving token
    assert client.post("/api/serving/inference", content=body, headers=user).status_code == 401


def test_endpoint_settings_roll_pods_with_new_options(client, deployed, backend):
    slug, alice = deployed["slug"], deployed["headers"]
    resp = client.put(
        f"/api/projects/{slug}/monitoring/endpoints/churn-api/settings",
        json={"sample_rate": 0.25, "pii_fields": ["email", " email ", "name"], "drift_enabled": False},
        headers=alice,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["pii_fields"] == ["email", "name"]
    tick()
    env = backend.deployments["churn-api"][0].env
    assert env["MB_LOG_SAMPLE_RATE"] == "0.25"
    assert json.loads(env["MB_PII_FIELDS"]) == ["email", "name"]
    bad = client.put(
        f"/api/projects/{slug}/monitoring/endpoints/churn-api/settings",
        json={"sample_rate": 2},
        headers=alice,
    )
    assert bad.status_code == 422


def _log_rows(client, deployed, n, shift=0):
    token = deployed["payload"].secret_env["MB_TOKEN"]
    rows = [{"age": 20 + (i % 40) + shift, "plan": "pro", "_prediction": i % 2} for i in range(n)]
    resp = client.post(
        "/api/serving/inference",
        content=parquet(rows),
        headers={"Authorization": f"Bearer {token}", "X-MB-Rows": str(n), "X-MB-Model-Version": "1"},
    )
    assert resp.status_code == 200, resp.text


def test_drift_job_lifecycle(client, deployed, backend, s3):
    slug, alice = deployed["slug"], deployed["headers"]
    too_few = client.post(f"/api/projects/{slug}/monitoring/drift/churn-api/run", headers=alice)
    assert too_few.status_code == 409 and "logged requests" in too_few.json()["detail"]

    _log_rows(client, deployed, 40)
    started = client.post(f"/api/projects/{slug}/monitoring/drift/churn-api/run", headers=alice)
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    again = client.post(f"/api/projects/{slug}/monitoring/drift/churn-api/run", headers=alice)
    assert again.json()["run_id"] == run_id  # one drift job per endpoint at a time

    tick()
    payload = next(p for p in backend.submitted if p.run_id == run_id)
    assert payload.command == ["mb-drift"] and payload.env["MB_DRIFT_DEPLOYMENT"] == "churn-api"
    assert payload.image.endswith("/monitor:" + get_settings().image_tag) or "monitor" in payload.image
    token = payload.secret_env["MB_TOKEN"]
    run_headers = {"Authorization": f"Bearer {token}"}

    inputs = client.get("/api/run/drift/inputs", headers=run_headers)
    assert inputs.status_code == 200, inputs.text
    inputs = inputs.json()
    assert (
        inputs["reference"]["name"] == "customers:v1" and inputs["reference"]["filename"] == "customers.csv"
    )
    assert len(inputs["current"]) == 1 and inputs["current_rows"] == 40

    result = {
        "features": {
            "age": {"score": 0.99, "drifted": True, "method": "K-S p_value"},
            "plan": {"score": 0.1},
        },
        "drift_share": 0.5,
        "dataset_drift": True,
        "reference": "customers:v1",
        "reference_rows": 60,
        "current_rows": 40,
    }
    saved = client.post(
        "/api/run/drift/result",
        files={
            "result": ("r.json", json.dumps(result)),
            "report": ("r.html", b"<html>report</html>", "text/html"),
        },
        headers=run_headers,
    )
    assert saved.status_code == 200, saved.text

    reports = client.get(f"/api/projects/{slug}/monitoring/drift?endpoint=churn-api", headers=alice).json()[
        "reports"
    ]
    assert len(reports) == 1 and reports[0]["dataset_drift"] and reports[0]["features"]["age"]["drifted"]
    detail = client.get(f"/api/projects/{slug}/monitoring/drift/{reports[0]['id']}", headers=alice).json()
    assert detail["report_url"].startswith("http")

    # only drift jobs may call these endpoints
    with session_scope() as db:
        job = db.scalar(select(Run).where(Run.name == "train"))
        job_token = create_run_token(job.id, job.project_id)
    assert (
        client.get("/api/run/drift/inputs", headers={"Authorization": f"Bearer {job_token}"}).status_code
        == 403
    )


def test_scheduler_starts_drift_jobs_on_its_own(client, deployed, monkeypatch):
    _log_rows(client, deployed, 40)
    with session_scope() as db:
        assert drift.schedule(db) == 1
        assert drift.schedule(db) == 0  # the interval has not passed
    monkeypatch.setattr(get_settings(), "drift_interval_minutes", 0)
    with session_scope() as db:
        run = db.scalar(select(Run).where(Run.kind == "drift"))
        run.status, run.created_at = "succeeded", utcnow() - timedelta(minutes=5)
        db.commit()
        assert drift.schedule(db) == 1


def test_overview_counts_jobs_from_the_database(client, deployed, telemetry):
    slug, alice = deployed["slug"], deployed["headers"]
    now = utcnow()
    with session_scope() as db:
        project = db.scalar(select(Project).where(Project.slug == slug))
        for status, minutes in (("succeeded", 60), ("succeeded", 120), ("failed", 30), ("queued", 0)):
            db.add(
                Run(
                    project_id=project.id,
                    kind="job",
                    name="j",
                    status=status,
                    image="x",
                    created_at=now - timedelta(minutes=minutes + 2),
                    started_at=now - timedelta(minutes=minutes) if status != "queued" else None,
                    finished_at=now - timedelta(minutes=minutes - 1) if status != "queued" else None,
                )
            )
        db.commit()
    telemetry.instant["ALERTS"] = [Series({"alertname": "MiniBricksJobFailed"}, [(0, 1.0)])]
    body = client.get(f"/api/projects/{slug}/monitoring/overview?hours=24", headers=alice).json()
    jobs = body["jobs"]
    assert jobs["by_status"]["succeeded"] == 3  # including the training job of the fixture
    assert jobs["by_status"]["failed"] == 1 and jobs["by_status"]["queued"] == 1
    assert jobs["failure_rate"] == pytest.approx(1 / 4)
    assert jobs["duration_seconds"]["mean"] == pytest.approx(60.0)
    assert jobs["queue_wait_seconds"]["mean"] == pytest.approx(120.0)
    assert body["endpoints"][0]["name"] == "churn-api"
    assert body["alerts"]["firing"] == 1
    assert body["grafana_path"] == "/grafana"  # alice signed up first: org admin


def test_endpoint_metrics_queries_stay_inside_the_project(client, deployed, telemetry):
    slug, alice = deployed["slug"], deployed["headers"]
    telemetry.instant["mb_serving_requests_total"] = [Series({"model_version": "1"}, [(1, 2.0), (2, 3.0)])]
    body = client.get(f"/api/projects/{slug}/monitoring/endpoints/churn-api?minutes=30", headers=alice).json()
    assert body["rps"][0]["points"] == [[1, 2.0], [2, 3.0]]
    assert telemetry.queries and all(f'namespace="proj-{slug}"' in q for q in telemetry.queries)

    bob = signup(client, "bob")
    assert client.get(f"/api/projects/{slug}/monitoring/endpoints/churn-api", headers=bob).status_code == 404
    assert client.get(f"/api/projects/{slug}/monitoring/overview", headers=bob).status_code == 404
    assert client.get(f"/api/projects/{slug}/monitoring/logs", headers=bob).status_code == 404


def test_log_search_is_scoped_and_validated(client, deployed, telemetry):
    slug, alice = deployed["slug"], deployed["headers"]
    telemetry.lines = [{"ts": 1.0, "line": "hello", "pod": "p"}]
    body = client.get(
        f"/api/projects/{slug}/monitoring/logs?q=hel%22lo&endpoint=churn-api", headers=alice
    ).json()
    assert body["lines"][0]["line"] == "hello"
    assert telemetry.queries[-1] == f'{{namespace="proj-{slug}",endpoint="churn-api"}} |= "hel\\"lo"'
    bad = client.get(f"/api/projects/{slug}/monitoring/logs?run=x%22%7D", headers=alice)
    assert bad.status_code == 422


def test_alert_rules_crud_and_sync(client, deployed, backend, monkeypatch):
    monkeypatch.setattr(get_settings(), "alert_crds_enabled", True)
    slug, alice = deployed["slug"], deployed["headers"]
    url = f"/api/projects/{slug}/monitoring/alerts"
    hook = "https://hooks.slack.com/services/T000/B000/abcdef"

    assert client.post(url, json={"name": "x", "kind": "nope"}, headers=alice).status_code == 422
    assert client.post(url, json={"name": "x", "kind": "latency_p95"}, headers=alice).status_code == 422
    assert (
        client.post(
            url,
            json={"name": "x", "kind": "error_rate", "endpoint": "churn-api", "threshold": 5},
            headers=alice,
        ).status_code
        == 422
    )
    assert (
        client.post(
            url,
            json={"name": "x", "kind": "job_failure", "channel": "slack", "target": "nope"},
            headers=alice,
        ).status_code
        == 422
    )
    assert (
        client.post(
            url, json={"name": "x", "kind": "latency_p95", "endpoint": "missing"}, headers=alice
        ).status_code
        == 404
    )

    created = client.post(
        url,
        json={
            "name": "Slow API",
            "kind": "latency_p95",
            "endpoint": "churn-api",
            "threshold": 0.5,
            "channel": "slack",
            "target": hook,
        },
        headers=alice,
    )
    assert created.status_code == 201, created.text
    rule = created.json()
    assert rule["target_hint"] == "hooks.slack.com/…" and hook not in json.dumps(rule)
    assert rule["sync_error"] is None
    prom, am, secret = backend.alerting[slug]
    assert prom["spec"]["groups"][0]["rules"][0]["labels"]["namespace"] == f"proj-{slug}"
    assert list(secret["stringData"].values()) == [hook]

    patched = client.patch(f"{url}/{rule['id']}", json={"enabled": False}, headers=alice).json()
    assert patched["enabled"] is False and slug not in backend.alerting  # no enabled rules left
    client.patch(f"{url}/{rule['id']}", json={"enabled": True, "threshold": 1.5}, headers=alice)
    assert "> 1.5" in backend.alerting[slug][0]["spec"]["groups"][0]["rules"][0]["expr"]

    carol = signup(client, "carol")
    member = client.post(
        f"/api/projects/{slug}/members", json={"username": "carol", "role": "member"}, headers=alice
    )
    assert member.status_code in (200, 201), member.text
    assert client.get(url, headers=carol).status_code == 200
    assert client.post(url, json={"name": "x", "kind": "job_failure"}, headers=carol).status_code == 403
    assert client.delete(f"{url}/{rule['id']}", headers=carol).status_code == 403

    assert client.delete(f"{url}/{rule['id']}", headers=alice).status_code == 204
    assert slug not in backend.alerting
    assert client.get(url, headers=alice).json()["rules"] == []


def test_alert_sync_errors_are_reported(client, deployed, backend, monkeypatch):
    monkeypatch.setattr(get_settings(), "alert_crds_enabled", True)

    def broken(*args):
        raise RuntimeError("no CRDs")

    monkeypatch.setattr(backend, "apply_alerting", broken)
    slug, alice = deployed["slug"], deployed["headers"]
    rule = client.post(
        f"/api/projects/{slug}/monitoring/alerts", json={"name": "jobs", "kind": "job_failure"}, headers=alice
    ).json()
    assert "no CRDs" in rule["sync_error"]


def test_platform_metrics_are_exported_by_the_leader_only(client, deployed):
    _log_rows(client, deployed, 5)
    with session_scope() as db:
        project = db.scalar(select(Project).where(Project.slug == deployed["slug"]))
        db.add(
            DriftReport(
                project_id=project.id,
                deployment="churn-api",
                model_version="1",
                reference="customers:v1",
                drift_share=0.5,
                dataset_drift=True,
                features={"age": {"score": 0.97, "drifted": True}},
            )
        )
        db.commit()
    platform_metrics.register()
    platform_metrics.set_leader(False)
    with session_scope() as db:
        platform_metrics.refresh(db)
    assert b"minibricks_drift_share" not in generate_latest()
    platform_metrics.set_leader(True)
    with session_scope() as db:
        platform_metrics.refresh(db)
    text = generate_latest().decode()
    slug = deployed["slug"]
    assert f'minibricks_drift_share{{endpoint="churn-api",project="{slug}"}} 0.5' in text
    assert f'minibricks_drift_score{{endpoint="churn-api",feature="age",project="{slug}"}} 0.97' in text
    assert f'minibricks_inference_rows_logged{{endpoint="churn-api",project="{slug}"}} 5.0' in text
    assert (
        f'minibricks_deployment_ready{{endpoint="churn-api",model_version="1",project="{slug}",status="ready"}} 1.0'
        in text
    )
    platform_metrics.set_leader(False)


def test_http_metrics_and_admin_forward_auth(client, deployed):
    alice = deployed["headers"]
    client.get("/api/auth/me", headers=alice)
    text = generate_latest().decode()
    assert 'minibricks_http_requests_total{method="GET",route="/api/auth/me",status="2xx"}' in text

    ok = client.get("/api/auth/verify-admin", headers=alice)
    assert ok.status_code == 200 and ok.headers["x-mb-user"] == "alice"
    bob = signup(client, "bob")
    assert client.get("/api/auth/verify-admin", headers=bob).status_code == 403
    assert client.get("/api/auth/verify-admin").status_code == 401


def test_inference_batches_are_counted(client, deployed):
    _log_rows(client, deployed, 3)
    _log_rows(client, deployed, 4)
    with session_scope() as db:
        assert sorted(b.rows for b in db.scalars(select(InferenceBatch))) == [3, 4]
    body = client.get(
        f"/api/projects/{deployed['slug']}/monitoring/endpoints/churn-api", headers=deployed["headers"]
    ).json()
    assert body["logged_rows_24h"] == 7
    assert body["settings"] == {"sample_rate": 1.0, "pii_fields": [], "drift_enabled": True}
    uuid.UUID(body.get("id", str(uuid.uuid4())))
