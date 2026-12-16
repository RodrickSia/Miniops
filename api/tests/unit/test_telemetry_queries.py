"""Every monitoring query is built from a template with the project's namespace forced in (FR-9.1, FR-9.5)."""

import pytest

from app.services import telemetry as t

NS = "proj-churn"


def test_endpoint_queries_are_scoped_to_the_namespace_and_endpoint():
    queries = t.endpoint_queries(NS, "churn-api")
    assert set(queries) == {"rps", "error_rate", "p50", "p95", "p99"}
    for promql in queries.values():
        assert 'namespace="proj-churn"' in promql
        assert 'endpoint="churn-api"' in promql
    assert "histogram_quantile(0.95" in queries["p95"]
    assert 'outcome!="ok"' in queries["error_rate"]


def test_endpoint_queries_without_endpoint_cover_the_whole_project():
    for promql in t.endpoint_queries(NS).values():
        assert 'namespace="proj-churn"' in promql
        assert "endpoint=" not in promql


def test_empty_filters_mean_no_filter_but_empty_names_are_invalid():
    with pytest.raises(ValueError):
        t.check_name("")
    assert t.logs_query(NS, run="", endpoint="") == '{namespace="proj-churn"}'


@pytest.mark.parametrize(
    "bad", ['x"}or{a="', "UPPER", "a b", "-starts-with-dash", "a" * 64, 'x",namespace="other']
)
def test_names_that_could_escape_a_matcher_are_rejected(bad):
    with pytest.raises(ValueError):
        t.check_name(bad)
    with pytest.raises(ValueError):
        t.endpoint_queries(NS, bad)
    with pytest.raises(ValueError):
        t.logs_query(NS, run=bad)


def test_workload_and_quota_queries():
    q = t.workload_queries(NS)
    assert "container_cpu_usage_seconds_total" in q["cpu"] and 'namespace="proj-churn"' in q["cpu"]
    assert 'container!=""' in q["memory"]
    assert q["quota"] == 'kube_resourcequota{namespace="proj-churn"}'


def test_machine_queries_use_the_server_side_project_label():
    for promql in t.machine_queries("churn").values():
        assert 'project="churn"' in promql


def test_log_query_escapes_search_text():
    query = t.logs_query(NS, text='say "hi" \\ bye')
    assert query == '{namespace="proj-churn"} |= "say \\"hi\\" \\\\ bye"'


def test_log_query_filters():
    run_id = "3f1c0d2e-1111-2222-3333-444455556666"
    query = t.logs_query(NS, run=run_id, endpoint="churn-api", kind="job")
    assert query == f'{{namespace="proj-churn",run_id="{run_id}",endpoint="churn-api",kind="job"}}'


def test_prediction_and_drift_queries():
    q = t.prediction_queries(NS, "churn-api", "30m")
    assert "[30m]" in q["classes"] and "mb_serving_predictions_total" in q["classes"]
    assert "mb_serving_prediction_value_bucket" in q["buckets"]
    assert (
        t.drift_query("churn", "churn-api")
        == 'max by (feature) (minibricks_drift_score{project="churn",endpoint="churn-api"})'
    )
    assert t.firing_alerts_query(NS) == 'ALERTS{alertstate="firing",namespace="proj-churn"}'


def test_nan_and_garbage_read_as_zero():
    assert t._num("NaN") == 0.0
    assert t._num("x") == 0.0
    assert t._num("1.5") == 1.5


def test_client_reports_unconfigured_backends():
    client = t.Telemetry("", "")
    assert not client.metrics_enabled and not client.logs_enabled
    with pytest.raises(t.TelemetryUnavailable):
        client.query("up")
    with pytest.raises(t.TelemetryUnavailable):
        client.logs("{}", 60, 10)


def test_client_parses_prometheus_and_loki(monkeypatch):
    class Resp:
        def __init__(self, body):
            self.status_code, self._body, self.text = 200, body, ""

        def json(self):
            return self._body

    calls = []

    def fake_get(url, params, timeout):
        calls.append((url, params))
        if "/loki/" in url:
            return Resp(
                {
                    "status": "success",
                    "data": {
                        "result": [
                            {
                                "stream": {"pod": "p1", "run_id": "r"},
                                "values": [["2000000000", "old"], ["3000000000", "new"]],
                            }
                        ]
                    },
                }
            )
        if url.endswith("/api/v1/query"):
            return Resp(
                {"status": "success", "data": {"result": [{"metric": {"a": "1"}, "value": [10, "2.5"]}]}}
            )
        return Resp(
            {"status": "success", "data": {"result": [{"metric": {}, "values": [[1, "1"], [2, "NaN"]]}]}}
        )

    monkeypatch.setattr(t.httpx, "get", fake_get)
    client = t.Telemetry("http://prom:9090/", "http://loki:3100")
    assert client.query("up")[0].values == [(10.0, 2.5)]
    assert client.query_range("up", 600)[0].values == [(1.0, 1.0), (2.0, 0.0)]
    lines = client.logs('{namespace="x"}', 60, 10)
    assert [line["line"] for line in lines] == ["new", "old"]
    assert lines[0]["pod"] == "p1"
    assert calls[0][0] == "http://prom:9090/api/v1/query"
    assert calls[2][1]["direction"] == "backward"
