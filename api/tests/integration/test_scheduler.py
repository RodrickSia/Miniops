"""Scheduler ticks against a fake Kubernetes backend."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.backends.base import BackendStatus
from app.db import session_scope
from app.models import Environment, Machine, Run
from app.scheduler.loop import tick
from tests.integration.conftest import make_project, signup


def _submit(client, headers, slug, name="train", **extra):
    body = {"name": name, "source": {"type": "inline", "code": "print(1)"}, **extra}
    resp = client.post(f"/api/projects/{slug}/jobs", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_dispatch_and_reconcile_a_job(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    client.put(f"/api/projects/{slug}/secrets/TOKEN", json={"value": "abcd-1234"}, headers=alice)
    run_id = _submit(client, alice, slug, secrets=["TOKEN"])

    tick()
    assert len(backend.submitted) == 1
    payload = backend.submitted[0]
    assert payload.secret_env["TOKEN"] == "abcd-1234"
    assert "TOKEN" not in payload.env  # secrets travel in a Kubernetes Secret, not in the pod spec
    assert payload.env["MLFLOW_EXPERIMENT_NAME"] == f"/projects/{slug}/train"
    run = client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()
    assert run["status"] == "scheduled" and run["mlflow_run_id"]
    ref = f"run-{run_id.replace('-', '')[:12]}"

    backend.status_map[ref] = BackendStatus(
        "running", started_at=datetime.now(UTC), image_digest="sha256:feed"
    )
    tick()
    assert client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()["status"] == "running"

    backend.status_map[ref] = BackendStatus("succeeded", exit_code=0, finished_at=datetime.now(UTC))
    backend.logs[ref] = ["loading data", "secret abcd-1234 leaked", "accuracy=0.93"]
    tick()
    run = client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()
    assert run["status"] == "succeeded" and run["image_digest"] == "sha256:feed"
    lines = [
        x["line"]
        for x in client.get(f"/api/projects/{slug}/runs/{run_id}/logs", headers=alice).json()["lines"]
    ]
    assert lines == ["loading data", "secret ******** leaked", "accuracy=0.93"]
    assert ref in backend.cancelled  # finished Jobs are cleaned up


def test_quota_keeps_runs_queued(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    client.patch(f"/api/projects/{slug}", json={"max_concurrent_runs": 1}, headers=alice)
    first = _submit(client, alice, slug, name="a")
    second = _submit(client, alice, slug, name="b")
    tick()
    assert len(backend.submitted) == 1
    queued = client.get(f"/api/projects/{slug}/runs/{second}", headers=alice).json()
    assert queued["status"] == "queued" and "run slot" in queued["message"]
    ref = f"run-{first.replace('-', '')[:12]}"
    backend.status_map[ref] = BackendStatus("failed", exit_code=1, message="Error: boom")
    tick()  # first finishes and frees the slot...
    tick()  # ...so the second is dispatched
    assert len(backend.submitted) == 2


def test_cancel_running_job(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    run_id = _submit(client, alice, slug)
    tick()
    client.post(f"/api/projects/{slug}/runs/{run_id}/cancel", headers=alice)
    tick()
    assert client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()["status"] == "cancelled"


def test_environment_build_updates_environment(client, backend, s3):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    resp = client.post(
        f"/api/projects/{slug}/environments",
        json={"name": "nlp", "base": "py311-sklearn", "requirements": "transformers==4.50.0\n# comment\n"},
        headers=alice,
    )
    assert resp.status_code == 201, resp.text
    env = resp.json()
    assert env["status"] == "building"
    tick()
    payload = backend.submitted[0]
    assert payload.kind == "build" and payload.command[0] == "/kaniko/executor"
    ref = f"run-{env['build_run_id'].replace('-', '')[:12]}"
    backend.status_map[ref] = BackendStatus("succeeded", exit_code=0, image_digest="sha256:built")
    tick()
    with session_scope() as db:
        row = db.scalar(select(Environment).where(Environment.name == "nlp"))
        assert row.status == "ready" and row.image_digest == "sha256:built"
    # identical content is reused without a second build
    twin = client.post(
        f"/api/projects/{slug}/environments",
        json={"name": "nlp-copy", "base": "py311-sklearn", "requirements": "transformers==4.50.0"},
        headers=alice,
    ).json()
    assert twin["status"] == "ready" and twin["build_run_id"] is None


def test_ec2_machine_provisioning_and_cleanup(client, backend, monkeypatch):
    ecr = "123456789012.dkr.ecr.us-east-1.amazonaws.com"
    monkeypatch.setattr(
        "app.services.runctx.registry_auth",
        lambda image: {"registry": ecr, "username": "AWS", "password": "ecr-token"},
    )
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    no_role = client.post(
        f"/api/projects/{slug}/machines",
        json={"name": "gpu-box", "type": "ec2", "instance_type": "t3.small"},
        headers=alice,
    )
    assert no_role.status_code == 409
    client.patch(
        f"/api/projects/{slug}",
        json={"aws_role_arn": "arn:aws:iam::123456789012:role/MiniBricksAccess-x"},
        headers=alice,
    )
    created = client.post(
        f"/api/projects/{slug}/machines",
        json={"name": "trainer", "type": "ec2", "instance_type": "t3.small", "region": "us-east-1"},
        headers=alice,
    ).json()
    assert created["machine"]["status"] == "provisioning" and created["registration_token"] is None
    tick()
    tf = backend.submitted[0]
    assert tf.kind == "terraform" and tf.env["TF_ACTION"] == "apply"
    assert tf.env["TF_STATE_KEY"] == f"machines/{created['machine']['id']}.tfstate"
    assert tf.secret_env["TF_VAR_registration_token"].startswith("mbr_")
    assert tf.secret_env["TF_VAR_external_id"]
    # the machine logs in to the platform registry to pull the agent; the password stays secret
    assert tf.env["TF_VAR_registry"] == ecr and tf.secret_env["TF_VAR_registry_password"] == "ecr-token"
    assert "ecr-token" not in tf.env.values()
    assert tf.env["TF_VAR_serving_cidrs"] == "[]"  # no platform NAT addresses configured

    # apply fails -> the platform runs destroy to clean up
    with session_scope() as db:
        run = db.scalar(select(Run).where(Run.kind == "terraform"))
        ref = run.backend_ref
    backend.status_map[ref] = BackendStatus("failed", exit_code=1, message="quota exceeded")
    tick()
    tick()
    assert backend.submitted[-1].env["TF_ACTION"] == "destroy"
    with session_scope() as db:
        machine = db.scalar(select(Machine))
        assert machine.status == "error" and "Cleaning up" in machine.error
