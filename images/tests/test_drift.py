"""Drift job (FR-9.3): column selection, type alignment, Evidently results and the API round trip."""

import io
import json

import numpy as np
import pandas as pd
import pytest

from tests.conftest import load_script


@pytest.fixture(scope="module")
def drift():
    return load_script("mb-drift", "mb_drift")


def test_platform_and_masked_columns_are_left_out(drift):
    reference = pd.DataFrame({"age": [1], "email": ["a"], "plan": ["x"], "only_ref": [1]})
    current = pd.DataFrame(
        {"age": [2], "email": ["pii:abc"], "plan": ["y"], "_prediction": [1], "extra": [0]}
    )
    assert drift.comparable_columns(reference, current) == ["age", "plan"]


def test_types_follow_the_reference(drift):
    reference = pd.DataFrame({"n": [1, 2], "c": [1, 2]})
    reference["c"] = reference["c"].astype(str)
    current = pd.DataFrame({"n": ["3", "x"], "c": [5, 6]})
    drift.align_types(reference, current, ["n", "c"])
    assert current["n"].tolist()[0] == 3 and np.isnan(current["n"].tolist()[1])
    assert current["c"].tolist() == ["5", "6"]


def test_summary_turns_p_values_into_scores(drift):
    report = {
        "metrics": [
            {
                "config": {"type": "evidently:metric_v2:DriftedColumnsCount", "drift_share": 0.5},
                "value": {"count": 1, "share": 0.5},
            },
            {
                "config": {
                    "type": "evidently:metric_v2:ValueDrift",
                    "column": "a",
                    "method": "K-S p_value",
                    "threshold": 0.05,
                },
                "value": 0.001,
            },
            {
                "config": {
                    "type": "evidently:metric_v2:ValueDrift",
                    "column": "b",
                    "method": "Wasserstein distance (normed)",
                    "threshold": 0.1,
                },
                "value": 0.02,
            },
        ]
    }
    result = drift.summarize(report)
    assert result["features"]["a"]["drifted"] and result["features"]["a"]["score"] == pytest.approx(0.999)
    assert not result["features"]["b"]["drifted"] and result["features"]["b"]["score"] == pytest.approx(0.02)
    assert result["drift_share"] == 0.5 and result["dataset_drift"] is True


def test_table_formats(drift):
    frame = pd.DataFrame({"a": [1, 2]})
    for name, content in (
        ("x.csv", frame.to_csv(index=False).encode()),
        ("x.tsv", frame.to_csv(index=False, sep="\t").encode()),
        ("x.jsonl", frame.to_json(orient="records", lines=True).encode()),
    ):
        assert drift.read_table(content, name)["a"].tolist() == [1, 2]
    buffer = io.BytesIO()
    frame.to_parquet(buffer)
    assert drift.read_table(buffer.getvalue(), "x.parquet")["a"].tolist() == [1, 2]


def test_end_to_end_against_a_fake_api(drift, api_server, monkeypatch, tmp_path):
    """A shifted feature is flagged, a stable one is not, and the report reaches the API."""
    url, _ = api_server
    rng = np.random.default_rng(1)
    reference = pd.DataFrame({"age": rng.normal(40, 5, 400), "plan": ["free", "pro"] * 200})
    current = pd.DataFrame({"age": rng.normal(60, 5, 200), "plan": ["free", "pro"] * 100, "_prediction": 1})
    buffer = io.BytesIO()
    current.to_parquet(buffer)
    files = {"/ref.csv": reference.to_csv(index=False).encode(), "/cur.parquet": buffer.getvalue()}

    class Resp:
        def __init__(self, status, body=b"", data=None):
            self.status_code, self.content, self._data, self.text = status, body, data, ""

        def json(self):
            return self._data

        def raise_for_status(self):
            pass

    def fake_get(target, headers=None, timeout=None):
        if target.endswith("/api/run/drift/inputs"):
            return Resp(
                200,
                data={
                    "deployment": "churn-api",
                    "model_version": "2",
                    "reference": {"name": "customers:v1", "filename": "customers.csv", "url": "mem:/ref.csv"},
                    "current": ["mem:/cur.parquet"],
                    "current_rows": 200,
                },
            )
        return Resp(200, files[target.removeprefix("mem:")])

    sent = {}

    def fake_post(target, headers=None, files=None, timeout=None):
        sent["url"], sent["headers"] = target, headers
        sent["result"] = json.loads(files["result"][1])
        sent["report"] = files["report"][1]
        return Resp(200, data={"id": "x"})

    monkeypatch.setattr(drift, "API", url)
    monkeypatch.setattr(drift.requests, "get", fake_get)
    monkeypatch.setattr(drift.requests, "post", fake_post)
    assert drift.main() == 0
    result = sent["result"]
    assert sent["url"].endswith("/api/run/drift/result")
    assert result["features"]["age"]["drifted"] is True
    assert result["features"]["plan"]["drifted"] is False
    assert result["drift_share"] == pytest.approx(0.5)
    assert result["reference"] == "customers:v1" and result["current_rows"] == 200
    assert b"<html" in sent["report"][:2000].lower()
