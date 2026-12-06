import json

import httpx
import pytest
from typer.testing import CliRunner

from mb import client as client_module
from mb.main import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("MINIBRICKS_URL", "https://mb.test")
    monkeypatch.setenv("MINIBRICKS_TOKEN", "mbt_test")
    yield
    client_module.Client.transport = None


def use(handler):
    client_module.Client.transport = httpx.MockTransport(handler)


def test_submit_folder_waits_and_exits_with_run_result(tmp_path):
    (tmp_path / "train.py").write_text("print('training')")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref")
    seen = {}

    def handler(request: httpx.Request):
        assert request.headers["authorization"] == "Bearer mbt_test"
        path = request.url.path
        if path == "/api/projects/churn/sources":
            seen["upload"] = request.content
            return httpx.Response(200, json={"bundle_key": "churn/sources/abc.tar.gz"})
        if path == "/api/projects/churn/jobs":
            seen["job"] = json.loads(request.content)
            return httpx.Response(201, json={"id": "r1", "name": "exp", "status": "queued"})
        if path == "/api/projects/churn/runs/r1/logs/stream":
            body = 'data: {"line": "epoch 1", "stream": "stdout"}\n\nevent: end\ndata: {"status": "succeeded"}\n\n'
            return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
        if path == "/api/projects/churn/runs/r1":
            return httpx.Response(200, json={"id": "r1", "status": "succeeded", "message": None})
        return httpx.Response(404, json={"detail": "nope"})

    use(handler)
    result = runner.invoke(
        app,
        [
            "job",
            "submit",
            str(tmp_path),
            "-p",
            "churn",
            "--name",
            "exp",
            "--param",
            "lr=0.1",
            "--param",
            "model=rf",
            "--wait",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "epoch 1" in result.output
    job = seen["job"]
    assert job["entrypoint"] == "python train.py"
    assert job["source"] == {"type": "bundle", "bundle_key": "churn/sources/abc.tar.gz"}
    assert job["params"] == {"lr": 0.1, "model": "rf"}
    assert b".git/HEAD" not in seen["upload"]  # VCS folders are not uploaded


def test_failed_run_gives_nonzero_exit():
    use(
        lambda request: httpx.Response(
            200, json={"id": "r2", "status": "failed", "message": "Exited with code 1."}
        )
    )
    result = runner.invoke(app, ["job", "wait", "r2", "-p", "churn"])
    assert result.exit_code == 1


def test_blocked_promotion_explains_the_gate():
    def handler(request):
        return httpx.Response(
            409, json={"detail": {"message": "accuracy 0.71 < 0.8: blocked", "promotion": {}}}
        )

    use(handler)
    result = runner.invoke(app, ["model", "promote", "churn", "3", "-p", "churn"])
    assert result.exit_code == 1
    assert "accuracy 0.71 < 0.8" in result.output


def test_register_resolves_the_job_and_prints_json_for_scripts():
    job = "0b6f3c1e-8a2d-4a5e-9c1f-2f7c1b0a9d11"

    def handler(request):
        if request.url.path == f"/api/projects/churn/runs/{job}":
            return httpx.Response(200, json={"mlflow_run_id": "abc123"})
        assert json.loads(request.content) == {"name": "churn", "run_id": "abc123", "artifact_path": "model"}
        return httpx.Response(201, json={"name": "churn", "version": "4"})

    use(handler)
    result = runner.invoke(app, ["model", "register", "churn", "--run", job, "-p", "churn", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["version"] == "4"
