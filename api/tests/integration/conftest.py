"""Test fixtures. Tests run against a real Postgres (SKIP LOCKED, advisory locks) with fake MLflow,
a fake Kubernetes backend and moto for S3."""

import itertools
import os
import uuid

os.environ.setdefault(
    "MB_DATABASE_URL", "postgresql+psycopg://minibricks:minibricks@localhost:55432/minibricks_test"
)
os.environ["MB_SCHEDULER_ENABLED"] = "false"
os.environ["MB_EXECUTION_BACKEND"] = "none"
os.environ["MB_JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["MB_PUBLIC_URL"] = "https://mb.example.com"
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.backends import set_serverless_backend  # noqa: E402
from app.backends.base import BackendStatus, DeploymentStatus  # noqa: E402
from app.db import Base, get_engine, init_db  # noqa: E402
from app.services.mlflow_svc import ModelVersionInfo, set_mlflow  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    import app.models  # noqa: F401

    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    init_db()
    yield


@pytest.fixture(autouse=True)
def clean(database):
    set_serverless_backend(None)
    yield
    set_serverless_backend(None)
    set_mlflow(None)
    tables = ", ".join(Base.metadata.tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
def client():
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def s3():
    from moto import mock_aws

    from app.config import get_settings
    from app.services.storage import Storage, set_storage

    with mock_aws():
        import boto3

        s3 = boto3.client("s3", region_name="us-east-1")
        s = get_settings()
        for bucket in (s.s3_artifacts_bucket, s.s3_data_bucket):
            s3.create_bucket(Bucket=bucket)
        set_storage(Storage())
        yield s3
        set_storage(None)


def signup(client: TestClient, username: str, password: str = "correct-horse") -> dict:
    resp = client.post("/api/auth/signup", json={"username": username, "password": password})
    assert resp.status_code == 201, resp.text
    client.cookies.clear()  # tests authenticate explicitly with headers
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def make_project(client: TestClient, headers: dict, name: str = "Churn Model") -> dict:
    resp = client.post("/api/projects", json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- fakes ----------------------------------------------------------------------------------------


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.submitted = []
        self.status_map: dict[str, BackendStatus] = {}
        self.logs: dict[str, list[str]] = {}
        self.cancelled: list[str] = []
        self.deployments: dict[str, tuple] = {}
        self.deployment_phase: dict[str, str] = {}
        self.alerting: dict[str, tuple] = {}

    def ensure_project(self, slug):
        return f"proj-{slug}"

    def submit(self, payload, slug):
        self.submitted.append(payload)
        return f"run-{payload.run_id.replace('-', '')[:12]}"

    def status(self, kind, ref, slug):
        return self.status_map.get(ref, BackendStatus("pending"))

    def cancel(self, kind, ref, slug):
        self.cancelled.append(ref)

    def read_logs(self, kind, ref, slug, follow=False):
        yield from self.logs.get(ref, [])

    def notebook_upstream(self, ref, slug):
        return f"http://{ref}.proj-{slug}:8888"

    def apply_deployment(self, slug, name, payload, replicas, revision):
        self.deployments[name] = (payload, replicas, revision)

    def deployment_status(self, slug, name):
        if name not in self.deployments:
            return DeploymentStatus("missing")
        return DeploymentStatus(self.deployment_phase.get(name, "ready"), 1, 1)

    def delete_deployment(self, slug, name):
        self.deployments.pop(name, None)

    def deployment_upstream(self, slug, name):
        return f"http://serve-{name}.proj-{slug}:8080"

    def list_project_namespaces(self):
        return []

    def apply_alerting(self, slug, prometheus_rule, alertmanager_config, secret):
        self.alerting[slug] = (prometheus_rule, alertmanager_config, secret)

    def delete_alerting(self, slug):
        self.alerting.pop(slug, None)

    def delete_project(self, ns):
        pass


@pytest.fixture
def backend():
    fake = FakeBackend()
    set_serverless_backend(fake)
    return fake


class FakeMlflow:
    def __init__(self):
        self._ids = itertools.count(1)
        self.experiments: dict[str, str] = {}  # path -> id
        self.runs: dict[str, dict] = {}
        self.models: dict[str, dict] = {}  # full name -> {"versions": {v: info}, "aliases": {}}

    # experiments & runs
    def ensure_experiment(self, slug, name):
        path = f"/projects/{slug}/{name}"
        return self.experiments.setdefault(path, str(next(self._ids)))

    def create_run(self, slug, experiment, run_name, tags):
        run_id = uuid.uuid4().hex
        self.runs[run_id] = {
            "run_id": run_id,
            "run_name": run_name,
            "experiment_id": self.ensure_experiment(slug, experiment),
            "status": "RUNNING",
            "metrics": {},
            "params": {},
            "tags": tags,
            "start_time": 0,
            "end_time": None,
        }
        return run_id

    def add_run(self, slug, metrics, experiment="training"):
        run_id = self.create_run(slug, experiment, "run", {})
        self.runs[run_id]["metrics"] = metrics
        return run_id

    def list_experiments(self, slug):
        prefix = f"/projects/{slug}/"
        return [
            {"id": i, "name": p.removeprefix(prefix), "path": p}
            for p, i in self.experiments.items()
            if p.startswith(prefix)
        ]

    def experiment_belongs(self, slug, experiment_id):
        return any(
            i == experiment_id and p.startswith(f"/projects/{slug}/") for p, i in self.experiments.items()
        )

    def search_runs(self, experiment_ids, max_results=100):
        return [r for r in self.runs.values() if r["experiment_id"] in experiment_ids]

    def get_run(self, run_id):
        return dict(self.runs[run_id]) if run_id in self.runs else None

    def set_run_tags(self, run_id, tags):
        self.runs[run_id]["tags"].update(tags)

    # registry
    def list_models(self, slug):
        return [
            {
                "name": n.split(".", 1)[1],
                "full_name": n,
                "aliases": m["aliases"],
                "latest_version": str(len(m["versions"])),
            }
            for n, m in self.models.items()
            if n.startswith(f"{slug}.")
        ]

    def register(self, full_name, run_id, artifact_path, tags):
        model = self.models.setdefault(full_name, {"versions": {}, "aliases": {}})
        version = str(len(model["versions"]) + 1)
        model["versions"][version] = {"run_id": run_id, "tags": tags}
        return version

    def _info(self, full_name, version):
        model = self.models[full_name]
        v = model["versions"][version]
        run = self.runs.get(v["run_id"], {})
        aliases = [a for a, ver in model["aliases"].items() if ver == version]
        return ModelVersionInfo(
            name=full_name,
            version=version,
            run_id=v["run_id"],
            source=f"runs:/{v['run_id']}/model",
            status="READY",
            created_at=0,
            aliases=aliases,
            metrics=run.get("metrics", {}),
            tags=v["tags"],
        )

    def versions(self, full_name):
        if full_name not in self.models:
            raise KeyError(full_name)
        return [
            self._info(full_name, v)
            for v in sorted(self.models[full_name]["versions"], key=int, reverse=True)
        ]

    def get_version(self, full_name, version):
        return self._info(full_name, str(version))

    def resolve_alias(self, full_name, alias):
        return self.models[full_name]["aliases"][alias]

    def set_alias(self, full_name, alias, version):
        self.models[full_name]["aliases"][alias] = str(version)

    def versions_for_run(self, run_id):
        return [
            {"name": n, "version": v}
            for n, m in self.models.items()
            for v, info in m["versions"].items()
            if info["run_id"] == run_id
        ]

    def project_model_versions(self, slug):
        return [
            {"name": n, "version": v, "run_id": info["run_id"]}
            for n, m in self.models.items()
            if n.startswith(f"{slug}.")
            for v, info in m["versions"].items()
        ]


@pytest.fixture
def mlflow():
    fake = FakeMlflow()
    set_mlflow(fake)
    return fake


class FakeTelemetry:
    """Records every PromQL and LogQL query and answers with canned data."""

    metrics_enabled = True
    logs_enabled = True

    def __init__(self):
        self.queries: list[str] = []
        self.instant: dict[str, list] = {}  # substring -> [Series]
        self.lines: list[dict] = []

    def _match(self, promql):
        for needle, rows in self.instant.items():
            if needle in promql:
                return rows
        return []

    def query(self, promql):
        self.queries.append(promql)
        return self._match(promql)

    def query_range(self, promql, seconds, step=None):
        self.queries.append(promql)
        return self._match(promql)

    def logs(self, logql, seconds, limit):
        self.queries.append(logql)
        return self.lines[:limit]


@pytest.fixture
def telemetry():
    from app.services.telemetry import set_telemetry

    fake = FakeTelemetry()
    set_telemetry(fake)
    yield fake
    set_telemetry(None)
