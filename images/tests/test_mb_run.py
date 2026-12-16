"""Job launcher (FR-5): parameters reach the script and MLflow without clashing with the script's own logging."""

import pytest

from tests.conftest import load_script


@pytest.fixture(scope="module")
def mb_run():
    return load_script("mb-run", "mb_run")


class FakeClient:
    def __init__(self, logged):
        self.logged = dict(logged)
        self.calls = []

    def get_run(self, run_id):
        data = type("Data", (), {"params": self.logged})()
        return type("Run", (), {"data": data})()

    def log_param(self, run_id, key, value):
        self.calls.append((key, value))
        self.logged[key] = str(value)


def test_only_parameters_the_script_did_not_log_are_recorded(mb_run, monkeypatch):
    monkeypatch.setenv("MLFLOW_RUN_ID", "r1")
    client = FakeClient({"C": "1.0"})
    mb_run.record_params(client, {"C": 1, "max_iter": 500})
    assert client.calls == [("max_iter", 500)]


def test_nothing_happens_without_mlflow(mb_run, monkeypatch):
    monkeypatch.delenv("MLFLOW_RUN_ID", raising=False)
    client = FakeClient({})
    mb_run.record_params(client, {"C": 1})
    mb_run.record_params(None, {"C": 1})
    assert client.calls == []


def test_mlflow_errors_never_fail_the_job(mb_run, monkeypatch):
    monkeypatch.setenv("MLFLOW_RUN_ID", "r1")

    class Broken(FakeClient):
        def get_run(self, run_id):
            raise RuntimeError("down")

    mb_run.record_params(Broken({}), {"C": 1})  # logs a warning, does not raise
