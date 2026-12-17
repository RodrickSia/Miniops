"""Training jobs (FR-5): submission, parameters, lifecycle, cancel, logs, rerun, isolation."""

import json

from sqlalchemy import select

from app.backends.base import BackendStatus
from app.db import session_scope
from app.models import Environment, Run
from app.scheduler.loop import tick
from tests.integration.conftest import make_project, signup

CODE = "print('hello')\n"


def submit(client, headers, slug, **extra):
    body = {"name": "train", "source": {"type": "inline", "code": CODE}, **extra}
    return client.post(f"/api/projects/{slug}/jobs", json=body, headers=headers)


def test_job_runs_through_its_lifecycle_with_params_and_logs(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    created = submit(
        client,
        alice,
        slug,
        params={"C": 1, "kernel": "rbf"},
        env={"MY_FLAG": "1"},
        compute={"size": "medium"},
    )
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["status"] == "queued" and run["image"].endswith(
        "py311-sklearn:" + run["image"].rsplit(":", 1)[1]
    )

    tick()
    payload = backend.submitted[-1]
    assert payload.command == ["mb-run"] and payload.size == "medium"
    assert json.loads(payload.env["MB_PARAMS"]) == {"C": 1, "kernel": "rbf"}
    assert payload.env["MB_SOURCE_CODE"] == CODE and payload.env["MY_FLAG"] == "1"
    assert payload.env["MLFLOW_RUN_ID"]  # every job is linked to exactly one MLflow run (FR-5.3)
    assert payload.secret_env["MB_TOKEN"]
    detail = client.get(f"/api/projects/{slug}/runs/{run['id']}", headers=alice).json()
    assert detail["status"] == "scheduled" and detail["mlflow_run_id"] == payload.env["MLFLOW_RUN_ID"]

    ref = detail["backend_ref"] if "backend_ref" in detail else f"run-{payload.run_id.replace('-', '')[:12]}"
    backend.status_map[ref] = BackendStatus("running")
    tick()
    assert client.get(f"/api/projects/{slug}/runs/{run['id']}", headers=alice).json()["status"] == "running"
    backend.logs[ref] = ["epoch 1", "accuracy 0.93"]
    backend.status_map[ref] = BackendStatus("succeeded", exit_code=0)
    tick()
    done = client.get(f"/api/projects/{slug}/runs/{run['id']}", headers=alice).json()
    assert done["status"] == "succeeded" and done["exit_code"] == 0
    lines = client.get(f"/api/projects/{slug}/runs/{run['id']}/logs", headers=alice).json()
    text = json.dumps(lines)
    assert "accuracy 0.93" in text


def test_invalid_jobs_are_rejected(client, backend):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    assert (
        client.post(
            f"/api/projects/{slug}/jobs",
            json={"name": "x", "source": {"type": "inline", "code": " "}},
            headers=alice,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/projects/{slug}/jobs", json={"name": "x", "source": {"type": "git"}}, headers=alice
        ).status_code
        == 422
    )
    assert submit(client, alice, slug, env={"MB_TOKEN": "steal"}).status_code == 422
    assert submit(client, alice, slug, env={"MLFLOW_TRACKING_URI": "http://evil"}).status_code == 422
    assert submit(client, alice, slug, environment="does-not-exist").status_code in (404, 422)
    assert submit(client, alice, slug, timeout_seconds=5).status_code == 422


def test_cancel_before_and_while_running(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    queued = submit(client, alice, slug).json()
    cancelled = client.post(f"/api/projects/{slug}/runs/{queued['id']}/cancel", headers=alice).json()
    assert cancelled["status"] == "cancelled"

    running = submit(client, alice, slug).json()
    tick()
    client.post(f"/api/projects/{slug}/runs/{running['id']}/cancel", headers=alice)
    tick()
    assert backend.cancelled, "the backend was asked to stop the job"


def test_rerun_uses_the_environments_current_image(client, backend, mlflow):
    """A rerun of a job from before a platform release must get the release's fixes (the launcher)."""
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    first = submit(client, alice, slug, params={"C": 1}).json()
    with session_scope() as db:
        env = db.scalar(select(Environment).where(Environment.name == "py311-sklearn"))
        old_image = env.image
        env.image = old_image.rsplit(":", 1)[0] + ":newer"
        db.commit()
    again = client.post(f"/api/projects/{slug}/runs/{first['id']}/rerun", headers=alice)
    assert again.status_code == 201, again.text
    again = again.json()
    assert again["image"].endswith(":newer") and again["image"] != first["image"]
    with session_scope() as db:
        rerun = db.get(Run, __import__("uuid").UUID(again["id"]))
        assert rerun.spec["params"] == {"C": 1} and rerun.image_digest is None
        db.scalar(select(Environment).where(Environment.name == "py311-sklearn")).image = old_image
        db.commit()


def test_other_users_cannot_see_or_touch_jobs(client, backend):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    run = submit(client, alice, slug).json()
    bob = signup(client, "bob")
    for method, path in (
        ("get", f"/api/projects/{slug}/runs"),
        ("get", f"/api/projects/{slug}/runs/{run['id']}"),
        ("get", f"/api/projects/{slug}/runs/{run['id']}/logs"),
        ("post", f"/api/projects/{slug}/runs/{run['id']}/cancel"),
        ("post", f"/api/projects/{slug}/runs/{run['id']}/rerun"),
    ):
        assert getattr(client, method)(path, headers=bob).status_code == 404, path
    assert submit(client, bob, slug).status_code == 404


def test_jobs_in_the_cluster_send_traces_to_the_collector(client, backend, mlflow, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(
        get_settings(), "runner_otlp_endpoint", "http://alloy.monitoring.svc.cluster.local:4318"
    )
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    run = submit(client, alice, slug).json()
    tick()
    env = backend.submitted[-1].env
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://alloy.monitoring.svc.cluster.local:4318"
    assert env["OTEL_SERVICE_NAME"] == "minibricks-job"
    assert f"k8s.namespace.name=proj-{slug}" in env["OTEL_RESOURCE_ATTRIBUTES"]
    assert f"mb.run_id={run['id']}" in env["OTEL_RESOURCE_ATTRIBUTES"]
