"""Workspace notebooks and notebook servers (FR-4)."""

import json

from app.scheduler.loop import tick
from tests.integration.conftest import make_project, signup


def test_workspace_tree_and_autosave_conflicts(client):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    items = client.get(f"/api/projects/{slug}/workspace", headers=alice).json()
    assert [i["name"] for i in items] == ["Quickstart"]  # new projects start with a runnable example

    folder = client.post(
        f"/api/projects/{slug}/workspace", json={"type": "folder", "name": "Experiments"}, headers=alice
    ).json()
    nb = client.post(
        f"/api/projects/{slug}/workspace",
        json={"type": "notebook", "name": "EDA", "parent_id": folder["id"]},
        headers=alice,
    ).json()
    assert nb["content"]["cells"][0]["cell_type"] == "code" and nb["revision"] == 1

    cells = {"cells": [{"cell_type": "code", "source": "1+1", "metadata": {}, "outputs": []}]}
    saved = client.patch(
        f"/api/projects/{slug}/workspace/{nb['id']}", json={"content": cells, "revision": 1}, headers=alice
    )
    assert saved.json()["revision"] == 2
    stale = client.patch(
        f"/api/projects/{slug}/workspace/{nb['id']}", json={"content": cells, "revision": 1}, headers=alice
    )
    assert stale.status_code == 409

    # a folder cannot move into a notebook or into itself
    bad = client.patch(
        f"/api/projects/{slug}/workspace/{folder['id']}",
        json={"move": True, "parent_id": folder["id"]},
        headers=alice,
    )
    assert bad.status_code == 422

    exported = client.get(f"/api/projects/{slug}/workspace/{nb['id']}/export", headers=alice)
    assert exported.headers["content-disposition"].endswith('EDA.ipynb"')
    imported = client.post(
        f"/api/projects/{slug}/workspace/import",
        files={"file": ("Copy.ipynb", exported.content, "application/json")},
        headers=alice,
    ).json()
    assert imported["name"] == "Copy" and imported["content"]["cells"][0]["source"] == "1+1"
    assert json.loads(exported.content)["nbformat"] == 4


def test_notebook_server_lifecycle(client, backend):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    resp = client.post(
        f"/api/projects/{slug}/notebook-servers", json={"compute": {"size": "medium"}}, headers=alice
    )
    assert resp.status_code == 201, resp.text
    server = resp.json()
    assert "token_enc" not in server["spec"]
    again = client.post(f"/api/projects/{slug}/notebook-servers", json={}, headers=alice)
    assert (
        again.status_code == 409
    )  # one serverless server per person (its workspace volume is single-writer)

    tick()
    payload = backend.submitted[0]
    assert payload.command == ["mb-notebook"]
    assert (
        payload.env["MB_NOTEBOOK_BASE_URL"] == f"/api/projects/{slug}/notebook-servers/{server['id']}/proxy/"
    )
    assert payload.secret_env["MB_NOTEBOOK_TOKEN"]
    assert payload.extra["workspace_claim"].startswith("ws-")
    assert payload.env["MLFLOW_TRACKING_URI"]

    # attach a notebook to the server
    nb = client.get(f"/api/projects/{slug}/workspace", headers=alice).json()[0]
    attached = client.patch(
        f"/api/projects/{slug}/workspace/{nb['id']}",
        json={"attach": True, "attached_server_id": server["id"]},
        headers=alice,
    )
    assert attached.json()["attached_server_id"] == server["id"]

    # the proxy refuses until the server is running
    assert (
        client.get(
            f"/api/projects/{slug}/notebook-servers/{server['id']}/proxy/api/kernels", headers=alice
        ).status_code
        == 409
    )

    stopped = client.post(f"/api/projects/{slug}/notebook-servers/{server['id']}/stop", headers=alice).json()
    assert stopped["id"] == server["id"]
    tick()
    assert (
        client.get(f"/api/projects/{slug}/notebook-servers/{server['id']}", headers=alice).json()["status"]
        == "cancelled"
    )
