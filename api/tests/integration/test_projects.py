from sqlalchemy import select

from app.db import session_scope
from app.models import ProjectSecret
from tests.integration.conftest import make_project, signup


def test_project_isolation_and_roles(client):
    org_admin = signup(client, "root")
    alice = signup(client, "alice")
    bob = signup(client, "bob")
    project = make_project(client, alice)
    slug = project["slug"]

    # bob is not a member: the project is invisible to him
    assert client.get(f"/api/projects/{slug}", headers=bob).status_code == 404
    assert client.get(f"/api/projects/{slug}/runs", headers=bob).status_code == 404
    assert slug not in [p["slug"] for p in client.get("/api/projects", headers=bob).json()]

    # the org admin sees every project
    assert client.get(f"/api/projects/{slug}", headers=org_admin).status_code == 200

    # alice adds bob as a member
    resp = client.post(
        f"/api/projects/{slug}/members", json={"username": "bob", "role": "member"}, headers=alice
    )
    assert resp.status_code == 201
    assert client.get(f"/api/projects/{slug}", headers=bob).json()["role"] == "member"

    # members cannot change project settings or membership
    assert client.patch(f"/api/projects/{slug}", json={"gate_threshold": 0.5}, headers=bob).status_code == 403
    assert (
        client.post(f"/api/projects/{slug}/members", json={"username": "root"}, headers=bob).status_code
        == 403
    )

    # admins can
    resp = client.patch(
        f"/api/projects/{slug}", json={"gate_threshold": 0.9, "max_concurrent_runs": 2}, headers=alice
    )
    assert resp.status_code == 200 and resp.json()["gate_threshold"] == 0.9


def test_last_admin_cannot_be_removed(client):
    alice = signup(client, "alice")
    project = make_project(client, alice)
    me = client.get("/api/auth/me", headers=alice).json()
    resp = client.delete(f"/api/projects/{project['slug']}/members/{me['id']}", headers=alice)
    assert resp.status_code == 409


def test_secrets_are_encrypted_and_never_returned(client):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    resp = client.put(
        f"/api/projects/{slug}/secrets/DB_PASSWORD", json={"value": "hunter2-secret"}, headers=alice
    )
    assert resp.status_code == 200
    listed = client.get(f"/api/projects/{slug}/secrets", headers=alice).json()
    assert listed[0]["name"] == "DB_PASSWORD" and "value" not in listed[0]
    with session_scope() as db:
        row = db.scalar(select(ProjectSecret))
        assert b"hunter2-secret" not in row.value_encrypted
    assert (
        client.put(f"/api/projects/{slug}/secrets/MB_TOKEN", json={"value": "x"}, headers=alice).status_code
        == 422
    )
    assert (
        client.put(f"/api/projects/{slug}/secrets/lower", json={"value": "x"}, headers=alice).status_code
        == 422
    )


def test_aws_access_snippet_contains_external_id(client):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    aws = client.get(f"/api/projects/{slug}/aws", headers=alice).json()
    assert aws["external_id"] in aws["cloudformation_template"]
    bad = client.patch(f"/api/projects/{slug}", json={"aws_role_arn": "not-an-arn"}, headers=alice)
    assert bad.status_code == 422
    ok = client.patch(
        f"/api/projects/{slug}",
        json={"aws_role_arn": "arn:aws:iam::123456789012:role/MiniBricksAccess"},
        headers=alice,
    )
    assert ok.status_code == 200
