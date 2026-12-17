"""The agent protocol end to end: register, heartbeat, claim, logs, status (spec 3.5)."""

from tests.integration.conftest import make_project, signup


def _register_machine(client, headers, slug, labels=("runner",)):
    resp = client.post(
        f"/api/projects/{slug}/machines",
        json={"name": "laptop", "type": "self_hosted", "labels": list(labels)},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["install_command"].startswith("docker run")
    reg = client.post(
        "/agent/v1/register",
        json={
            "registration_token": body["registration_token"],
            "specs": {"cpu_count": 8, "memory_mb": 16000},
        },
    )
    assert reg.status_code == 200, reg.text
    return body, {"Authorization": f"Bearer {reg.json()['agent_token']}"}


def test_full_agent_flow(client, mlflow, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(
        get_settings(), "runner_otlp_endpoint", "http://alloy.monitoring.svc.cluster.local:4318"
    )
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    client.put(f"/api/projects/{slug}/secrets/API_KEY", json={"value": "super-secret-value"}, headers=alice)
    created, agent = _register_machine(client, alice, slug)
    machine_id = created["machine"]["id"]

    # the registration token is one-time
    again = client.post("/agent/v1/register", json={"registration_token": created["registration_token"]})
    assert again.status_code == 401

    machines = client.get(f"/api/projects/{slug}/machines", headers=alice).json()
    assert machines[0]["status"] == "online" and machines[0]["specs"]["cpu_count"] == 8

    assert client.get("/agent/v1/claim?wait=0", headers=agent).status_code == 204

    job = client.post(
        f"/api/projects/{slug}/jobs",
        json={
            "name": "train",
            "source": {"type": "inline", "code": "print('hi')"},
            "entrypoint": "python main.py",
            "compute": {"type": "machine", "machine_id": machine_id},
            "secrets": ["API_KEY"],
            "params": {"lr": 0.1},
        },
        headers=alice,
    )
    assert job.status_code == 201, job.text
    run_id = job.json()["id"]

    claim = client.get("/agent/v1/claim?wait=0", headers=agent)
    assert claim.status_code == 200
    payload = claim.json()["run"]
    assert payload["id"] == run_id
    env = payload["env"]
    assert env["MB_SOURCE_CODE"] == "print('hi')"
    assert env["API_KEY"] == "super-secret-value"
    assert env["MLFLOW_TRACKING_URI"] == "https://mb.example.com/mlflow"
    assert env["MLFLOW_TRACKING_TOKEN"] == env["MB_TOKEN"]
    assert env["MLFLOW_RUN_ID"]  # pre-created MLflow run, linked to the job
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" not in env  # machines outside the cluster cannot reach the collector
    assert env["MB_PARAMS"] == '{"lr": 0.1}'

    # nothing else is claimable now
    assert client.get("/agent/v1/claim?wait=0", headers=agent).status_code == 204

    assert (
        client.post(f"/agent/v1/runs/{run_id}/status", json={"status": "running"}, headers=agent).status_code
        == 200
    )
    logs = {
        "lines": [
            {"line": "epoch 1"},
            {"line": "token=super-secret-value"},
            {"line": "oops", "stream": "stderr"},
        ]
    }
    assert client.post(f"/agent/v1/runs/{run_id}/logs", json=logs, headers=agent).json()["stored"] == 3
    done = client.post(
        f"/agent/v1/runs/{run_id}/status",
        json={"status": "succeeded", "exit_code": 0, "image_digest": "sha256:abc"},
        headers=agent,
    )
    assert done.json()["status"] == "succeeded"

    run = client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()
    assert run["status"] == "succeeded" and run["image_digest"] == "sha256:abc" and run["mlflow_run_id"]
    lines = [
        entry["line"]
        for entry in client.get(f"/api/projects/{slug}/runs/{run_id}/logs", headers=alice).json()["lines"]
    ]
    assert lines == ["epoch 1", "token=********", "oops"]  # secrets are masked

    hb = client.post(
        "/agent/v1/heartbeat", json={"running_runs": [], "metrics": {"cpu_percent": 12}}, headers=agent
    )
    assert hb.status_code == 200 and hb.json()["status"] == "online"


def test_cancel_is_delivered_through_heartbeat(client, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    created, agent = _register_machine(client, alice, slug)
    run_id = client.post(
        f"/api/projects/{slug}/jobs",
        json={"name": "long", "source": {"type": "inline", "code": "x"}, "compute": {"type": "machine"}},
        headers=alice,
    ).json()["id"]
    assert client.get("/agent/v1/claim?wait=0", headers=agent).status_code == 200
    client.post(f"/agent/v1/runs/{run_id}/status", json={"status": "running"}, headers=agent)
    client.post(f"/api/projects/{slug}/runs/{run_id}/cancel", headers=alice)
    hb = client.post("/agent/v1/heartbeat", json={"running_runs": [run_id]}, headers=agent).json()
    assert hb["cancel"] == [run_id]
    client.post(f"/agent/v1/runs/{run_id}/status", json={"status": "cancelled"}, headers=agent)
    assert client.get(f"/api/projects/{slug}/runs/{run_id}", headers=alice).json()["status"] == "cancelled"


def test_removed_machine_token_is_revoked(client):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    created, agent = _register_machine(client, alice, slug)
    resp = client.delete(f"/api/projects/{slug}/machines/{created['machine']['id']}", headers=alice)
    assert resp.json()["status"] == "terminated"
    assert client.post("/agent/v1/heartbeat", json={}, headers=agent).status_code == 401


def test_serverless_unavailable_is_reported(client):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    resp = client.post(
        f"/api/projects/{slug}/jobs",
        json={"name": "x", "source": {"type": "inline", "code": "x"}},
        headers=alice,
    )
    assert resp.status_code == 409 and "Serverless" in resp.json()["detail"]
