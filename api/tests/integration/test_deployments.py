"""Serving endpoints: deploy, rolling update, rollback, key rotation (FR-8)."""

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Run
from app.scheduler.loop import tick
from app.security import sha256
from tests.integration.conftest import make_project, signup


def _model_with_versions(client, headers, mlflow, slug, n=2):
    for i in range(n):
        run_id = mlflow.add_run(slug, {"accuracy": 0.9 + i / 100})
        client.post(f"/api/projects/{slug}/models", json={"name": "churn", "run_id": run_id}, headers=headers)


def test_deploy_update_and_rollback(client, backend, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    _model_with_versions(client, alice, mlflow, slug)
    mlflow.set_alias(f"{slug}.churn", "production", "1")

    created = client.post(
        f"/api/projects/{slug}/deployments",
        json={"name": "churn-api", "model": "churn", "alias": "production", "replicas": 2},
        headers=alice,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    key = body["api_key"]
    assert key.startswith("mbk_") and body["deployment"]["model_version"] == "1"
    assert body["deployment"]["url"] == f"https://mb.example.com/serving/{slug}/churn-api/predict"

    tick()
    payload, replicas, revision = backend.deployments["churn-api"]
    assert replicas == 2 and revision == 1
    assert payload.env["MB_MODEL_URI"] == f"models:/{slug}.churn/1"
    assert payload.env["MB_API_KEY_SHA256"] == sha256(key)
    tick(slow=True)
    assert (
        client.get(f"/api/projects/{slug}/deployments/churn-api", headers=alice).json()["deployment"][
            "status"
        ]
        == "ready"
    )

    client.post(f"/api/projects/{slug}/deployments/churn-api/update", json={"version": "2"}, headers=alice)
    tick()
    assert backend.deployments["churn-api"][0].env["MB_MODEL_VERSION"] == "2"

    rolled = client.post(
        f"/api/projects/{slug}/deployments/churn-api/rollback", json={}, headers=alice
    ).json()
    assert rolled["model_version"] == "1" and rolled["current_revision"] == 3
    tick()
    assert backend.deployments["churn-api"][2] == 3
    revisions = client.get(f"/api/projects/{slug}/deployments/churn-api", headers=alice).json()["revisions"]
    assert [(r["revision"], r["model_version"], r["reason"]) for r in revisions] == [
        (3, "1", "rollback"),
        (2, "2", "update"),
        (1, "1", "deploy"),
    ]

    rotated = client.post(f"/api/projects/{slug}/deployments/churn-api/rotate-key", headers=alice).json()
    tick()
    assert backend.deployments["churn-api"][0].env["MB_API_KEY_SHA256"] == sha256(rotated["api_key"])

    assert client.delete(f"/api/projects/{slug}/deployments/churn-api", headers=alice).status_code == 204
    assert "churn-api" not in backend.deployments


def test_deploy_to_a_byo_serving_machine(client, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    _model_with_versions(client, alice, mlflow, slug, n=1)
    machine = client.post(
        f"/api/projects/{slug}/machines",
        json={"name": "edge-box", "type": "self_hosted", "labels": ["serving"]},
        headers=alice,
    ).json()
    agent_token = client.post(
        "/agent/v1/register", json={"registration_token": machine["registration_token"]}
    ).json()["agent_token"]
    agent = {"Authorization": f"Bearer {agent_token}"}
    resp = client.post(
        f"/api/projects/{slug}/deployments",
        json={
            "name": "edge",
            "model": "churn",
            "version": "1",
            "compute": {"type": "machine", "machine_id": machine["machine"]["id"]},
        },
        headers=alice,
    )
    assert resp.status_code == 201, resp.text
    tick()  # creates a serving run for the agent
    claim = client.get("/agent/v1/claim?wait=0", headers=agent).json()["run"]
    assert claim["kind"] == "serving" and claim["command"] == ["mb-serve"]
    assert claim["env"]["MB_ROOT_PATH"] == f"/serving/{slug}/edge"
    client.post(
        f"/agent/v1/runs/{claim['id']}/status",
        json={"status": "running", "address": "10.1.2.3:18080"},
        headers=agent,
    )
    tick(slow=True)
    detail = client.get(f"/api/projects/{slug}/deployments/edge", headers=alice).json()["deployment"]
    assert detail["status"] == "ready" and detail["machine_address"] == "10.1.2.3:18080"

    # a new revision starts next to the old one; the old one is stopped once the new one runs
    client.post(f"/api/projects/{slug}/deployments/edge/update", json={"version": "1"}, headers=alice)
    tick()
    second = client.get("/agent/v1/claim?wait=0", headers=agent).json()["run"]
    client.post(
        f"/agent/v1/runs/{second['id']}/status",
        json={"status": "running", "address": "10.1.2.3:18081"},
        headers=agent,
    )
    tick(slow=True)
    with session_scope() as db:
        old = db.get(Run, claim["id"].replace("-", "") and __import__("uuid").UUID(claim["id"]))
        assert old.cancel_requested is True
        assert db.scalar(
            select(Run).where(Run.kind == "serving", Run.cancel_requested.is_(False))
        ).address.endswith("18081")


class _Upstream:
    """Stands in for the shared httpx client the API uses to reach serving replicas."""

    def __init__(self, reply):
        self.reply = reply
        self.calls: list[tuple[str, dict]] = []

    async def get(self, url, headers=None):
        self.calls.append((url, headers or {}))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(200, json={"payload": {"inputs": [[1, 2]]}}), {"inputs": [[1, 2]]}),
        (httpx.Response(404, json={"detail": "Not Found"}), None),  # serving image without /example
        (httpx.ConnectError("refused"), None),
    ],
)
def test_endpoint_example_is_fetched_with_the_endpoint_key(client, mlflow, monkeypatch, reply, expected):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    _model_with_versions(client, alice, mlflow, slug, n=1)
    machine = client.post(
        f"/api/projects/{slug}/machines",
        json={"name": "edge-box", "type": "self_hosted", "labels": ["serving"]},
        headers=alice,
    ).json()
    agent_token = client.post(
        "/agent/v1/register", json={"registration_token": machine["registration_token"]}
    ).json()["agent_token"]
    agent = {"Authorization": f"Bearer {agent_token}"}
    created = client.post(
        f"/api/projects/{slug}/deployments",
        json={
            "name": "edge",
            "model": "churn",
            "version": "1",
            "compute": {"type": "machine", "machine_id": machine["machine"]["id"]},
        },
        headers=alice,
    ).json()
    url = f"/api/projects/{slug}/deployments/edge/example"
    assert client.get(url, headers=alice).status_code == 409  # no running replica yet

    tick()
    run = client.get("/agent/v1/claim?wait=0", headers=agent).json()["run"]
    client.post(
        f"/agent/v1/runs/{run['id']}/status",
        json={"status": "running", "address": "10.1.2.3:18080"},
        headers=agent,
    )
    upstream = _Upstream(reply)
    monkeypatch.setattr("app.routers.deployments.client", lambda: upstream)

    resp = client.get(url, headers=alice)
    assert resp.status_code == 200 and resp.json() == {"payload": expected}
    assert upstream.calls == [
        (
            f"http://10.1.2.3:18080/serving/{slug}/edge/example",
            {"Authorization": f"Bearer {created['api_key']}"},
        )
    ]
    outsider = signup(client, "mallory")
    assert client.get(url, headers=outsider).status_code in (403, 404)
