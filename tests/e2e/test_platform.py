"""One project's life on a running MiniBricks, in order (FR-1 to FR-9).

The tests share a project and hand results along (state), so they run top to bottom and stop at the first
failure (-x): a model cannot be served if training failed.
"""

import json
import random

import httpx
import pytest

from conftest import URL, Api, wait

FEATURES = ["f0", "f1", "f2", "f3"]

TRAIN = """
import os
import mlflow
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split

df = pd.read_csv(os.environ["MB_DATASET_PATH"])
y = df.pop("label")
X_train, X_test, y_train, y_test = train_test_split(df, y, test_size=0.25, random_state=7)
C = float(os.environ.get("MB_PARAM_C", "1"))
# The job also gets C as a parameter: logging it again, as a float, must not clash (it used to).
mlflow.log_param("C", C)
model = LogisticRegression(C=C).fit(X_train, y_train)
accuracy = float((model.predict(X_test) == y_test).mean())
mlflow.log_metric("accuracy", accuracy)
mlflow.sklearn.log_model(model, name="model", input_example=X_test.head(3))
print("SECRET_SEEN", os.environ.get("E2E_SECRET") == "s3cret-value")
print("accuracy", accuracy)
"""


def csv_rows(n: int, shift: float = 0.0, seed: int = 1, label: bool = True) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        row = {f: round(rng.gauss(0, 1) + (shift if f in ("f0", "f1") else 0), 4) for f in FEATURES}
        if label:
            row["label"] = int(row["f0"] + row["f1"] > 0)
        rows.append(row)
    return rows


def to_csv(rows: list[dict]) -> bytes:
    cols = list(rows[0])
    lines = [",".join(cols)] + [",".join(str(r[c]) for c in cols) for r in rows]
    return ("\n".join(lines) + "\n").encode()


def upload(api: Api, name: str, data: bytes):
    return api.post("p/datasets", data={"name": name, "message": "e2e"}, files={"file": ("data.csv", data)})


# --- FR-1 identity, tokens and isolation ------------------------------------------------------------


def test_sign_in_and_tokens(alice, alice_login):
    username, password, _ = alice_login
    assert alice.ok("get", "/api/auth/me")["username"] == username
    bad = httpx.post(f"{URL}/api/auth/login", json={"username": username, "password": password + "x"})
    assert bad.status_code == 401
    good = httpx.post(f"{URL}/api/auth/login", json={"username": username, "password": password})
    assert good.status_code == 200 and good.json()["token"]
    assert httpx.get(f"{URL}/api/projects").status_code == 401

    token = alice.ok("post", "/api/tokens", 201, json={"name": "e2e", "expires_in_days": 1})
    as_token = httpx.get(f"{URL}/api/auth/me", headers={"Authorization": f"Bearer {token['token']}"})
    assert as_token.json()["username"] == username
    alice.ok("delete", f"/api/tokens/{token['id']}", 204)
    revoked = httpx.get(f"{URL}/api/auth/me", headers={"Authorization": f"Bearer {token['token']}"})
    assert revoked.status_code == 401


def test_projects_are_private_until_shared(alice, bob, project):
    slug = project["slug"]
    assert slug not in [p["slug"] for p in bob.ok("get", "/api/projects")]
    assert bob.get(f"/api/projects/{slug}").status_code == 404
    assert bob.get("p/runs").status_code == 404

    alice.ok("post", f"/api/projects/{slug}/members", 201, json={"username": bob.username, "role": "member"})
    assert bob.get(f"/api/projects/{slug}").status_code == 200
    assert bob.patch(f"/api/projects/{slug}", json={"gate_threshold": 0.1}).status_code == 403  # admins only
    bob_id = next(
        m["user"]["id"]
        for m in alice.ok("get", f"/api/projects/{slug}/members")
        if m["user"]["username"] == bob.username
    )
    alice.ok("delete", f"/api/projects/{slug}/members/{bob_id}", 204)
    assert bob.get(f"/api/projects/{slug}").status_code == 404


# --- FR-2 / FR-4 environments and compute -------------------------------------------------------------


def test_base_environments_are_ready(alice, project):
    envs = {e["name"]: e for e in alice.ok("get", "p/environments")}
    assert envs["py311-sklearn"]["status"] == "ready"
    compute = alice.ok("get", "p/compute")
    assert compute, "the project lists its compute options"


# --- FR-7 datasets ------------------------------------------------------------------------------------


def test_dataset_versions(alice, project, state):
    rows = csv_rows(400)
    v1 = upload(alice, "e2e-train", to_csv(rows))
    assert v1.status_code == 201, v1.text
    assert v1.json()["version"] == 1
    same = upload(alice, "e2e-train", to_csv(rows))
    assert same.json()["version"] == 1, "identical content is not a new version"
    v2 = upload(alice, "e2e-train", to_csv(csv_rows(400, seed=2)))
    assert v2.json()["version"] == 2
    preview = alice.ok("get", "p/datasets/e2e-train/versions/2/preview")
    assert "f0" in json.dumps(preview)
    dvc = alice.get("p/datasets/e2e-train/versions/2/dvc")
    assert dvc.status_code == 200 and v2.json()["md5"] in dvc.text
    state["dataset_md5"] = v2.json()["md5"]


# --- FR-5 jobs ----------------------------------------------------------------------------------------


@pytest.mark.slow
def test_training_job(alice, project, state):
    alice.ok("put", "p/secrets/E2E_SECRET", json={"value": "s3cret-value"})
    job = alice.ok(
        "post",
        "p/jobs",
        201,
        json={
            "name": "train",
            "source": {"type": "inline", "code": TRAIN},
            "params": {"C": 1},
            "secrets": ["E2E_SECRET"],
            "dataset": {"name": "e2e-train"},
            "experiment": "e2e",
        },
    )
    run = alice.wait_run(job["id"])
    log = alice.run_log(job["id"])
    assert run["status"] == "succeeded", log[-3000:]
    assert "SECRET_SEEN True" in log and "s3cret-value" not in log
    assert run["mlflow_run_id"]
    mlflow_run = alice.ok("get", f"p/mlflow-runs/{run['mlflow_run_id']}")
    text = json.dumps(mlflow_run)
    assert "accuracy" in text and "e2e-train" in text, "metrics and dataset lineage are on the MLflow run"
    lineage = json.dumps(alice.ok("get", "p/lineage"))
    assert job["id"] in lineage or run["mlflow_run_id"] in lineage
    state["train_run"] = job["id"]
    state["mlflow_run"] = run["mlflow_run_id"]


@pytest.mark.slow
def test_failing_and_cancelled_jobs(alice, project):
    failing = alice.ok(
        "post",
        "p/jobs",
        201,
        json={
            "name": "fails",
            "source": {"type": "inline", "code": "raise SystemExit(3)"},
        },
    )
    sleeper = alice.ok(
        "post",
        "p/jobs",
        201,
        json={
            "name": "sleeps",
            "source": {"type": "inline", "code": "import time\ntime.sleep(900)"},
        },
    )
    failed = alice.wait_run(failing["id"])
    assert failed["status"] == "failed" and failed["exit_code"] == 3
    wait(
        lambda: alice.get(f"p/runs/{sleeper['id']}").json(),
        lambda r: r["status"] in ("running", "scheduled"),
        600,
    )
    alice.ok("post", f"p/runs/{sleeper['id']}/cancel")
    assert alice.wait_run(sleeper["id"], timeout=300)["status"] == "cancelled"


@pytest.mark.slow
def test_rerun_uses_the_current_image(alice, project, state):
    again = alice.ok("post", f"p/runs/{state['train_run']}/rerun", 201)
    env = next(e for e in alice.ok("get", "p/environments") if e["name"] == "py311-sklearn")
    assert again["image"] == env["image"]
    assert alice.wait_run(again["id"])["status"] == "succeeded", alice.run_log(again["id"])[-3000:]


# --- FR-6 model registry and promotion gate ------------------------------------------------------------


def test_register_and_promotion_gate(alice, project, state):
    slug = project["slug"]
    v1 = alice.ok("post", "p/models", 201, json={"name": "e2e-clf", "run_id": state["mlflow_run"]})
    v2 = alice.ok("post", "p/models", 201, json={"name": "e2e-clf", "run_id": state["mlflow_run"]})
    assert (v1["version"], v2["version"]) == ("1", "2")

    alice.ok("patch", f"/api/projects/{slug}", json={"gate_metric": "accuracy", "gate_threshold": 1.01})
    refused = alice.post("p/models/e2e-clf/versions/1/promote", json={"alias": "production"})
    assert 400 <= refused.status_code < 500 and "gate" in refused.text
    alice.ok("post", "p/models/e2e-clf/versions/1/promote", json={"alias": "staging"})  # not gated
    alice.ok("patch", f"/api/projects/{slug}", json={"gate_threshold": 0.6})
    alice.ok("post", "p/models/e2e-clf/versions/1/promote", json={"alias": "production"})
    assert alice.ok("get", "p/models/e2e-clf/aliases/production")["version"] == "1"
    history = json.dumps(alice.ok("get", "p/models/e2e-clf"))
    assert "production" in history and "staging" in history


# --- FR-8 serving ---------------------------------------------------------------------------------------


def endpoint(alice: Api) -> dict:
    return alice.get("p/deployments/e2e-api").json()["deployment"]


def wait_ready(alice: Api, version: str, timeout: float = 900) -> dict:
    return wait(
        lambda: endpoint(alice),
        lambda d: d["status"] == "ready" and d["model_version"] == version,
        timeout,
        every=10,
    )


def predict(alice: Api, key: str | None, rows: list[dict]) -> httpx.Response:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.post(
        f"{URL}/serving/{alice.slug}/e2e-api/predict",
        json={"dataframe_records": rows},
        headers=headers,
        timeout=60,
    )


@pytest.mark.slow
def test_deploy_predict_update_and_rollback(alice, bob, project, state):
    created = alice.ok(
        "post",
        "p/deployments",
        201,
        json={
            "name": "e2e-api",
            "model": "e2e-clf",
            "alias": "production",
            "replicas": 1,
        },
    )
    key = created["api_key"]
    state["key"] = key
    wait_ready(alice, "1")

    rows = csv_rows(5, label=False)
    resp = predict(alice, key, rows)
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["predictions"]) == 5
    assert predict(alice, None, rows).status_code == 401
    assert predict(alice, key + "x", rows).status_code == 401
    assert bob.get("p/deployments/e2e-api").status_code == 404

    alice.ok("post", "p/deployments/e2e-api/update", json={"version": "2"})
    wait_ready(alice, "2")
    assert predict(alice, key, rows).status_code == 200
    rolled = alice.ok("post", "p/deployments/e2e-api/rollback", json={})
    assert rolled["model_version"] == "1"
    wait_ready(alice, "1")
    revisions = alice.ok("get", "p/deployments/e2e-api")["revisions"]
    assert [r["reason"] for r in revisions][:3] == ["rollback", "update", "deploy"]


# --- FR-9 monitoring -------------------------------------------------------------------------------------


@pytest.mark.slow
def test_inference_logging_and_drift(alice, project, state):
    settings = alice.ok(
        "put",
        "p/monitoring/endpoints/e2e-api/settings",
        json={"sample_rate": 1.0, "pii_fields": [], "drift_enabled": True},
    )
    assert settings["sample_rate"] == 1.0
    wait_ready(alice, "1")  # the pods restart with the new sampling settings

    for seed in range(4):  # 80 rows that moved: f0 and f1 shifted by 3 standard deviations
        resp = predict(alice, state["key"], csv_rows(20, shift=3.0, seed=100 + seed, label=False))
        assert resp.status_code == 200, resp.text
    detail = wait(
        lambda: alice.ok("get", "p/monitoring/endpoints/e2e-api"),
        lambda d: d["logged_rows_24h"] >= 80,
        timeout=300,
        every=10,
    )
    assert detail["settings"]["sample_rate"] == 1.0

    started = alice.ok("post", "p/monitoring/drift/e2e-api/run", 202)
    run = alice.wait_run(started["run_id"], timeout=900)
    assert run["status"] == "succeeded", alice.run_log(started["run_id"])[-3000:]
    reports = alice.ok("get", "p/monitoring/drift")["reports"]
    report = next(r for r in reports if r["run_id"] == started["run_id"])
    assert report["dataset_drift"] is True and report["current_rows"] >= 80
    drifted = {name for name, info in report["features"].items() if info["drifted"]}
    assert {"f0", "f1"} <= drifted
    full = alice.ok("get", f"p/monitoring/drift/{report['id']}")
    html = httpx.get(full["report_url"], timeout=60)
    assert html.status_code == 200 and "<html" in html.text[:2000].lower()


@pytest.mark.slow
def test_endpoint_metrics_reach_prometheus(alice, project, state):
    for _ in range(10):
        predict(alice, state["key"], csv_rows(3, label=False))

    def requests_seen(d):
        return any(point[1] > 0 for series in d.get("rps") or [] for point in series.get("points", []))

    detail = wait(
        lambda: alice.ok("get", "p/monitoring/endpoints/e2e-api?minutes=30"),
        requests_seen,
        timeout=300,
        every=15,
    )
    assert detail["metrics_error"] is None


def test_alert_rules(alice, bob, project):
    rule = alice.ok(
        "post",
        "p/monitoring/alerts",
        201,
        json={
            "name": "slow-e2e",
            "kind": "latency_p95",
            "endpoint": "e2e-api",
            "threshold": 0.5,
            "for_minutes": 5,
            "channel": "none",
        },
    )
    listed = alice.ok("get", "p/monitoring/alerts")["rules"]
    assert [r["name"] for r in listed] == ["slow-e2e"]
    assert listed[0]["sync_error"] is None, listed[0]["sync_error"]
    patched = alice.ok(
        "patch", f"p/monitoring/alerts/{rule['id']}", json={"threshold": 1.5, "enabled": False}
    )
    assert patched["threshold"] == 1.5 and patched["enabled"] is False
    assert bob.get("p/monitoring/alerts").status_code == 404
    bad = alice.post("p/monitoring/alerts", json={"name": "x", "kind": "latency_p95", "endpoint": "nope"})
    assert 400 <= bad.status_code < 500
    alice.ok("delete", f"p/monitoring/alerts/{rule['id']}", 204)


@pytest.mark.slow
def test_log_search_is_scoped_to_the_project(alice, bob, project, state):
    def found(result):
        return any("accuracy" in line["line"] for line in result.get("lines", []))

    result = wait(
        lambda: alice.ok("get", f"p/monitoring/logs?run={state['train_run']}&minutes=240&q=accuracy"),
        found,
        timeout=180,
        every=15,
    )
    assert result["error"] is None
    assert bob.get(f"p/monitoring/logs?run={state['train_run']}").status_code == 404
    injected = alice.get('p/monitoring/logs?run=x"} or {namespace=~".%2B')
    assert injected.status_code == 422


def test_monitoring_overview(alice, project):
    overview = alice.ok("get", "p/monitoring/overview")
    text = json.dumps(overview)
    assert "e2e-api" in text
    assert alice.ok("get", "p/monitoring/jobs")
    assert alice.get("p/monitoring/models").status_code == 200
    assert alice.get("p/monitoring/compute").status_code == 200


# --- FR-3 notebooks ---------------------------------------------------------------------------------------


@pytest.mark.slow
def test_notebook_server_starts_and_stops(alice, project):
    server = alice.ok("post", "p/notebook-servers", 201, json={})
    running = wait(
        lambda: alice.get(f"p/notebook-servers/{server['id']}").json(),
        lambda s: s["status"] in ("running", "failed", "lost"),
        timeout=600,
        every=10,
    )
    assert running["status"] == "running"
    stopped = alice.ok("post", f"p/notebook-servers/{server['id']}/stop")
    assert stopped["status"] in ("cancelled", "succeeded") or alice.wait_run(server["id"], 300)


# --- cleanup is checked too ---------------------------------------------------------------------------------


def test_deleting_the_endpoint(alice, project, state):
    alice.ok("delete", "p/deployments/e2e-api", 204)
    assert alice.get("p/deployments/e2e-api").status_code == 404
    gone = httpx.post(
        f"{URL}/serving/{alice.slug}/e2e-api/predict",
        json={"inputs": [[0, 0, 0, 0]]},
        headers={"Authorization": f"Bearer {state['key']}"},
        timeout=30,
    )
    assert gone.status_code in (401, 404, 502, 503)
