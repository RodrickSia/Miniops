"""Job launcher (FR-5): parameters reach the script and MLflow without clashing with the script's own logging."""

import json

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


def test_no_trace_is_sent_without_a_collector(mb_run, monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    tracer = mb_run.Tracer()
    assert not tracer.enabled
    tracer.finish(0)  # nothing to send, no error


def test_the_run_is_one_trace_with_a_span_per_step(mb_run, api_server, monkeypatch):
    url, collector = api_server
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    monkeypatch.setenv("OTEL_SERVICE_NAME", "minibricks-job")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "k8s.namespace.name=proj-churn,mb.project=churn")
    monkeypatch.setenv("MB_RUN_ID", "run-1")
    monkeypatch.setenv("MB_RUN_NAME", "train")
    tracer = mb_run.Tracer()
    with tracer.step("fetch source"):
        pass
    try:
        with tracer.step("fetch dataset"):
            raise OSError("no such dataset")
    except OSError:
        pass
    with tracer.step("run entrypoint") as step:
        step["error"] = "exit code 2"
    tracer.finish(2)

    [(path, headers, body)] = collector.received
    assert path == "/v1/traces" and headers["content-type"] == "application/json"
    resource_spans = json.loads(body)["resourceSpans"][0]
    resource = {a["key"]: a["value"]["stringValue"] for a in resource_spans["resource"]["attributes"]}
    assert resource == {
        "service.name": "minibricks-job",
        "k8s.namespace.name": "proj-churn",
        "mb.project": "churn",
    }
    root, *steps = resource_spans["scopeSpans"][0]["spans"]
    assert root["name"] == "job train" and "parentSpanId" not in root and root["status"]["code"] == 2
    assert {a["key"]: a["value"] for a in root["attributes"]}["mb.exit_code"] == {"intValue": "2"}
    assert [s["name"] for s in steps] == ["fetch source", "fetch dataset", "run entrypoint"]
    assert all(s["traceId"] == root["traceId"] == tracer.trace_id for s in steps)
    assert all(s["parentSpanId"] == root["spanId"] for s in steps)
    assert [s["status"]["code"] for s in steps] == [1, 2, 2]
    assert steps[1]["status"]["message"] == "no such dataset"
    assert len(root["traceId"]) == 32 and len(root["spanId"]) == 16
    assert tracer.traceparent == f"00-{root['traceId']}-{root['spanId']}-01"


def test_a_collector_that_is_down_never_fails_the_job(mb_run, monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")  # nothing listens there
    mb_run.Tracer().finish(0)  # logs, does not raise
