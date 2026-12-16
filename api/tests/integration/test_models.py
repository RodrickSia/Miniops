"""Model registry and the promotion gate (FR-6.4)."""

from tests.integration.conftest import make_project, signup


def test_register_and_gated_promotion(client, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    client.patch(
        f"/api/projects/{slug}", json={"gate_metric": "accuracy", "gate_threshold": 0.9}, headers=alice
    )
    weak = mlflow.add_run(slug, {"accuracy": 0.82})
    strong = mlflow.add_run(slug, {"accuracy": 0.95})

    for run_id in (weak, strong):
        resp = client.post(
            f"/api/projects/{slug}/models", json={"name": "churn", "run_id": run_id}, headers=alice
        )
        assert resp.status_code == 201, resp.text
    assert mlflow.models[f"{slug}.churn"]["versions"].keys() == {"1", "2"}

    # staging is not gated
    ok = client.post(
        f"/api/projects/{slug}/models/churn/versions/1/promote", json={"alias": "staging"}, headers=alice
    )
    assert ok.status_code == 200 and ok.json()["passed"] is True

    # production is gated: v1 fails, v2 passes
    blocked = client.post(
        f"/api/projects/{slug}/models/churn/versions/1/promote", json={"alias": "production"}, headers=alice
    )
    assert blocked.status_code == 409
    assert "0.82 < 0.9" in blocked.json()["detail"]["message"]
    assert "production" not in mlflow.models[f"{slug}.churn"]["aliases"]
    passed = client.post(
        f"/api/projects/{slug}/models/churn/versions/2/promote", json={"alias": "production"}, headers=alice
    )
    assert passed.status_code == 200
    assert mlflow.models[f"{slug}.churn"]["aliases"]["production"] == "2"

    detail = client.get(f"/api/projects/{slug}/models/churn", headers=alice).json()
    assert [p["passed"] for p in detail["promotions"]] == [True, False, True]  # newest first, all recorded
    assert detail["versions"][0]["aliases"] == ["production"]


def test_runs_from_other_projects_cannot_be_registered(client, mlflow):
    alice = signup(client, "alice")
    mine = make_project(client, alice, "Mine")["slug"]
    other = make_project(client, alice, "Other")["slug"]
    foreign_run = mlflow.add_run(other, {"accuracy": 1.0})
    resp = client.post(
        f"/api/projects/{mine}/models", json={"name": "m", "run_id": foreign_run}, headers=alice
    )
    assert resp.status_code == 422


def test_missing_metric_blocks_production(client, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    run_id = mlflow.add_run(slug, {"f1": 0.99})
    client.post(f"/api/projects/{slug}/models", json={"name": "fraud", "run_id": run_id}, headers=alice)
    resp = client.post(
        f"/api/projects/{slug}/models/fraud/versions/1/promote", json={"alias": "production"}, headers=alice
    )
    assert resp.status_code == 409 and "no 'accuracy' metric" in resp.json()["detail"]["message"]
