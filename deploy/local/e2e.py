#!/usr/bin/env python3
"""End-to-end check of the ML lifecycle against a running stack (spec §8, steps 2-6):

  train on a machine -> MLflow run -> register -> promote through the gate -> deploy -> predict
  -> train v2 -> deploy v2 -> roll back -> lineage -> another user cannot see the project.

Expects the demo seed (deploy/local/demo.py) to have run. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from demo import Api  # noqa: E402

TRAIN = """\
import os

import mlflow
import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

df = pd.read_csv(os.environ["MB_DATASET_PATH"])
y = df.pop("churned")
X_train, X_test, y_train, y_test = train_test_split(df, y, test_size=0.25, random_state=7, stratify=y)

n_estimators = int(os.environ.get("MB_PARAM_N_ESTIMATORS", "100"))
max_depth = int(os.environ.get("MB_PARAM_MAX_DEPTH", "5"))
encode = make_column_transformer((OneHotEncoder(handle_unknown="ignore"), ["contract"]), remainder="passthrough")
model = make_pipeline(encode, RandomForestClassifier(n_estimators=n_estimators, max_depth=max_depth, random_state=7))
model.fit(X_train, y_train)

proba = model.predict_proba(X_test)[:, 1]
pred = (proba >= 0.5).astype(int)
metrics = {
    "accuracy": accuracy_score(y_test, pred),
    "f1": f1_score(y_test, pred),
    "roc_auc": roc_auc_score(y_test, proba),
}
mlflow.log_params({"n_estimators": n_estimators, "max_depth": max_depth})
mlflow.log_metrics(metrics)
# Tree models are saved with skops; trusting their node storage is explicit (and recorded with the model).
mlflow.sklearn.log_model(
    model, name="model", input_example=X_test.head(3), skops_trusted_types=["sklearn.tree._tree.Tree"]
)
print("metrics", {k: round(v, 4) for k, v in metrics.items()})
"""

CUSTOMERS = [
    {"tenure_months": 2, "monthly_charges": 104.5, "support_calls": 5, "contract": "month"},
    {"tenure_months": 60, "monthly_charges": 35.0, "support_calls": 0, "contract": "two_year"},
]


class Check:
    def __init__(self) -> None:
        self.started = time.monotonic()
        self.step_started = self.started

    def step(self, title: str) -> None:
        print(f"\n▸ {title}", flush=True)
        self.step_started = time.monotonic()

    def ok(self, message: str) -> None:
        print(f"  ✓ {message} ({time.monotonic() - self.step_started:.0f}s)", flush=True)

    @staticmethod
    def fail(message: str) -> None:
        print(f"  ✗ {message}", flush=True)
        sys.exit(1)


def wait_until(predicate, timeout: float, interval: float = 2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def run_job(api: Api, check: Check, slug: str, compute: dict, name: str, params: dict) -> dict:
    run = api.ok(
        "POST",
        f"/api/projects/{slug}/jobs",
        {
            "name": name,
            "source": {"type": "inline", "code": TRAIN},
            "entrypoint": "python main.py",
            "environment": "py311-sklearn",
            "compute": compute,
            "params": params,
            "dataset": {"name": "churn"},
            "experiment": "churn",
            "timeout_seconds": 1800,
        },
    )
    seen = None

    def finished():
        nonlocal seen
        current = api.ok("GET", f"/api/projects/{slug}/runs/{run['id']}")
        if current["status"] != seen:
            seen = current["status"]
            print(f"    {seen}", flush=True)
        return current if current["status"] in ("succeeded", "failed", "cancelled") else None

    done = wait_until(finished, timeout=900)
    if not done or done["status"] != "succeeded":
        logs = api.ok("GET", f"/api/projects/{slug}/runs/{run['id']}/logs?limit=200")
        print("\n".join("    | " + line["line"] for line in logs["lines"][-40:]))
        check.fail(f"job {name} ended {done['status'] if done else 'timed out'}: {done and done.get('message')}")
    return done


def wait_ready(api: Api, check: Check, slug: str, name: str, version: str) -> dict:
    def ready():
        dep = api.ok("GET", f"/api/projects/{slug}/deployments/{name}")["deployment"]
        if dep["status"] == "failed":
            check.fail(f"deployment failed: {dep.get('message')}")
        return dep if dep["status"] == "ready" and dep["model_version"] == version else None

    dep = wait_until(ready, timeout=420, interval=3)
    if not dep:
        check.fail(f"deployment {name} did not become ready on version {version}")
    return dep


def predict(base: str, slug: str, name: str, key: str | None) -> tuple[int, object]:
    request = urllib.request.Request(
        f"{base}/serving/{slug}/{name}/predict",
        data=json.dumps({"dataframe_records": CUSTOMERS}).encode(),
        method="POST",
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--username", default="demo")
    parser.add_argument("--password", default="minibricks-demo")
    parser.add_argument("--project", default="churn")
    parser.add_argument("--machine", default="laptop")
    parser.add_argument("--serverless", metavar="SIZE", help="run on Kubernetes (small, medium or large), not a machine")
    args = parser.parse_args()
    slug, check, api = args.project, Check(), Api(args.url)
    api.token = api.ok("POST", "/api/auth/login", {"username": args.username, "password": args.password})["token"]
    if args.serverless:
        compute, where = {"type": "serverless", "size": args.serverless}, f"serverless ({args.serverless})"
    else:
        machines = api.ok("GET", f"/api/projects/{slug}/machines")
        machine = next((m for m in machines if m["name"] == args.machine and m["status"] in ("online", "busy")), None)
        if machine is None:
            check.fail(f"machine {args.machine} is not online; run make demo first")
        compute, where = {"type": "machine", "machine_id": machine["id"]}, f"machine {args.machine}"
    suffix = uuid.uuid4().hex[:4]
    endpoint = f"churn-{suffix}"

    check.step(f"Train v1 on {where} (dataset churn, MLflow tracking)")
    run1 = run_job(api, check, slug, compute, f"train-{suffix}-a", {"n_estimators": 60, "max_depth": 4})
    mlflow_run = api.ok("GET", f"/api/projects/{slug}/mlflow-runs/{run1['mlflow_run_id']}")
    metrics = mlflow_run.get("metrics", {})
    if "accuracy" not in metrics:
        check.fail(f"MLflow run has no accuracy metric: {mlflow_run}")
    check.ok(f"run {run1['id'][:8]} succeeded, accuracy {metrics['accuracy']:.3f}, roc_auc {metrics['roc_auc']:.3f}")

    check.step("Register the model and promote it through the gate")
    v1 = api.ok(
        "POST", f"/api/projects/{slug}/models", {"name": "churn", "run_id": run1["mlflow_run_id"], "artifact_path": "model"}
    )
    promote = f"/api/projects/{slug}/models/churn/versions/{v1['version']}/promote"
    api.ok("POST", promote, {"alias": "staging"})
    project = api.ok("GET", f"/api/projects/{slug}")
    original = {k: project[k] for k in ("gate_metric", "gate_threshold", "gate_direction")}
    accuracy = metrics["accuracy"]
    try:
        api.ok("PATCH", f"/api/projects/{slug}", {"gate_metric": "accuracy", "gate_direction": "max", "gate_threshold": round(accuracy + 0.05, 3)})
        status, outcome = api.call("POST", promote, {"alias": "production"})
        if status != 409 or outcome["detail"]["promotion"]["passed"] is not False:
            check.fail(f"a version below the gate was promoted ({status}): {outcome}")
        api.ok("PATCH", f"/api/projects/{slug}", {"gate_threshold": round(accuracy - 0.05, 3)})
        status, outcome = api.call("POST", promote, {"alias": "production"})
        if status != 200:
            check.fail(f"a version above the gate was refused ({status}): {outcome}")
    finally:
        api.ok("PATCH", f"/api/projects/{slug}", original)
    history = api.ok("GET", f"/api/projects/{slug}/models/churn")["promotions"]
    blocked = [p for p in history if p["version"] == str(v1["version"]) and p["alias"] == "production" and not p["passed"]]
    if not blocked:
        check.fail("the blocked promotion was not recorded")
    check.ok(f"churn v{v1['version']}: staging; production blocked at a higher threshold (recorded), allowed below it")

    check.step(f"Deploy production to {where} and call it")
    created = api.ok(
        "POST",
        f"/api/projects/{slug}/deployments",
        {"name": endpoint, "model": "churn", "alias": "production", "compute": compute, "replicas": 1},
    )
    key = created["api_key"]
    wait_ready(api, check, slug, endpoint, str(v1["version"]))
    code, body = predict(args.url, slug, endpoint, None)
    if code != 401:
        check.fail(f"a call without the API key answered {code}")
    code, body = predict(args.url, slug, endpoint, key)
    if code != 200:
        check.fail(f"prediction failed ({code}): {body}")
    check.ok(f"{endpoint} ready; predictions {body.get('predictions', body)}; no key -> 401")

    check.step("Train v2 and roll it out")
    run2 = run_job(api, check, slug, compute, f"train-{suffix}-b", {"n_estimators": 150, "max_depth": 8})
    v2 = api.ok("POST", f"/api/projects/{slug}/models", {"name": "churn", "run_id": run2["mlflow_run_id"], "artifact_path": "model"})
    api.ok("POST", f"/api/projects/{slug}/deployments/{endpoint}/update", {"version": str(v2["version"])})
    wait_ready(api, check, slug, endpoint, str(v2["version"]))
    code, body = predict(args.url, slug, endpoint, key)
    if code != 200:
        check.fail(f"prediction on v2 failed ({code}): {body}")
    check.ok(f"serving churn v{v2['version']}")

    check.step("Roll back to the first revision")
    detail = api.ok("GET", f"/api/projects/{slug}/deployments/{endpoint}")
    first = min(r["revision"] for r in detail["revisions"])
    api.ok("POST", f"/api/projects/{slug}/deployments/{endpoint}/rollback", {"revision": first})
    wait_ready(api, check, slug, endpoint, str(v1["version"]))
    code, body = predict(args.url, slug, endpoint, key)
    if code != 200:
        check.fail(f"prediction after rollback failed ({code}): {body}")
    check.ok(f"back on churn v{v1['version']} (revision {first})")

    check.step("Lineage from the dataset")
    graph = api.ok("GET", f"/api/projects/{slug}/lineage?dataset=churn")
    kinds: dict[str, int] = {}
    for node in graph["nodes"]:
        kinds[node["type"]] = kinds.get(node["type"], 0) + 1
    if not {"dataset", "run", "model", "deployment"} <= kinds.keys():
        check.fail(f"lineage is missing node types: {kinds}")
    check.ok(", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) + f", {len(graph['edges'])} edges")

    check.step("Another user cannot see the project")
    outsider = Api(args.url)
    status, payload = outsider.call(
        "POST", "/api/auth/signup", {"username": f"outsider-{suffix}", "password": "outsider-password"}
    )
    outsider.token = payload["token"]
    for path in (f"/api/projects/{slug}", f"/api/projects/{slug}/runs", f"/api/projects/{slug}/models"):
        status, _ = outsider.call("GET", path)
        if status not in (403, 404):
            check.fail(f"outsider got {status} for {path}")
    status, _ = outsider.call("GET", f"/api/projects/{slug}/deployments/{endpoint}")
    if status not in (403, 404):
        check.fail(f"outsider got {status} for the deployment")
    check.ok("403/404 on project, runs, models and deployments")

    check.step("Clean up")
    api.ok("DELETE", f"/api/projects/{slug}/deployments/{endpoint}")
    check.ok(f"deleted {endpoint}")
    print(f"\nAll checks passed in {time.monotonic() - check.started:.0f}s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
