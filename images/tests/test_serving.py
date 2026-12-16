"""Serving wrapper (FR-8, FR-9.2): API key, input formats, metrics, prediction stats, inference logging."""

import io

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from prometheus_client import generate_latest

KEY = {"X-API-Key": "secret-key"}


class FakeModel:
    metadata = type("Meta", (), {"signature": None})()

    def predict(self, data):
        frame = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
        return np.array([int(v > 40) for v in frame.iloc[:, 0]])


@pytest.fixture
def client(serving):
    serving.state["model"] = FakeModel()
    serving.state["error"] = None
    serving.inference_log.enabled = False
    with TestClient(serving.app) as c:
        yield c


def test_api_key_is_required(client):
    assert client.post("/predict", json={"instances": [[1]]}).status_code == 401
    assert (
        client.post("/predict", json={"instances": [[1]]}, headers={"X-API-Key": "wrong"}).status_code == 401
    )
    ok = client.post("/predict", json={"instances": [[50]]}, headers={"Authorization": "Bearer secret-key"})
    assert ok.status_code == 200 and ok.json() == {"predictions": [1], "model": "churn", "version": "3"}


@pytest.mark.parametrize(
    "body",
    [
        {"dataframe_records": [{"age": 30}, {"age": 50}]},
        {"dataframe_split": {"columns": ["age"], "data": [[30], [50]]}},
        {"instances": [{"age": 30}, {"age": 50}]},
        {"inputs": {"age": [30, 50]}},
        {"instances": [[30], [50]]},
    ],
)
def test_input_formats(client, body):
    resp = client.post("/predict", json=body, headers=KEY)
    assert resp.status_code == 200, resp.text
    assert resp.json()["predictions"] == [0, 1]


def test_bad_requests_are_counted(client):
    assert client.post("/predict", json={"nope": 1}, headers=KEY).status_code == 422
    assert (
        client.post("/predict", content=b"{", headers={**KEY, "Content-Type": "application/json"}).status_code
        == 422
    )
    text = generate_latest().decode()
    assert 'mb_serving_requests_total{outcome="bad_request"}' in text


def test_probes_and_loading(client, serving):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200
    serving.state["model"] = None
    serving.state["error"] = "boom"
    assert client.get("/ready").status_code == 503
    assert client.post("/predict", json={"instances": [[1]]}, headers=KEY).status_code == 503


def test_class_predictions_are_counted(client):
    client.post("/predict", json={"instances": [[10], [60], [70]]}, headers=KEY)
    text = generate_latest().decode()
    assert 'mb_serving_predictions_total{value="1"}' in text
    assert 'mb_serving_predictions_total{value="0"}' in text


def test_regression_histogram_uses_deciles_of_the_first_predictions(serving):
    stats = serving.PredictionStats()
    stats.observe([0.5])
    assert stats.kind == "value" and stats.histogram is None
    stats.observe([float(i) + 0.5 for i in range(1, serving.BUCKET_SAMPLE)])
    assert stats.histogram is not None
    assert serving.deciles([float(i) for i in range(100)]) == [
        10.0,
        20.0,
        30.0,
        40.0,
        50.0,
        60.0,
        70.0,
        80.0,
        90.0,
    ]


def test_too_many_classes_fold_into_other(serving):
    stats = serving.PredictionStats()
    stats.observe([f"c{i}" for i in range(serving.MAX_CLASSES + 5)])
    assert len(stats.classes) == serving.MAX_CLASSES


def test_masking_keeps_equal_values_equal(serving):
    assert serving.mask("a@b.c") == serving.mask("a@b.c") != serving.mask("x@y.z")
    assert serving.mask("a@b.c").startswith("pii:") and "a@b" not in serving.mask("a@b.c")
    assert serving.mask(None) is None


def test_frames_and_prediction_columns(serving):
    frame = serving.to_frame(np.array([[1, 2], [3, 4]]))
    assert list(frame.columns) == ["f0", "f1"]
    serving.add_predictions(frame, np.array([0, 1]))
    assert frame["_prediction"].tolist() == [0, 1]
    other = pd.DataFrame({"a": [1, 2]})
    serving.add_predictions(other, pd.DataFrame({"label": ["x", "y"], "p": [0.1, 0.9]}))
    assert other["_prediction_label"].tolist() == ["x", "y"]
    probs = pd.DataFrame({"a": [1]})
    serving.add_predictions(probs, np.array([[0.2, 0.8]]))
    assert probs["_prediction"].tolist() == ["[0.2, 0.8]"]


def test_inference_logger_masks_and_sends_parquet(serving, api_server, monkeypatch):
    url, collector = api_server
    monkeypatch.setenv("MB_API_URL", url)
    monkeypatch.setenv("MB_TOKEN", "deploy-token")
    monkeypatch.setenv("MB_LOG_SAMPLE_RATE", "1")
    monkeypatch.setenv("MB_PII_FIELDS", '["email"]')
    logger = serving.InferenceLogger()
    assert logger.enabled
    data = pd.DataFrame({"age": [30, 55], "email": ["a@b.c", "d@e.f"]})
    logger.record(data, np.array([0, 1]))
    logger.flush()
    path, headers, body = collector.received[-1]
    assert path == "/api/serving/inference"
    assert headers["authorization"] == "Bearer deploy-token" and headers["x-mb-rows"] == "2"
    assert headers["x-mb-model-version"] == "3"
    sent = pd.read_parquet(io.BytesIO(body))
    assert sent["age"].tolist() == [30, 55]
    assert all(v.startswith("pii:") for v in sent["email"])
    assert sent["_prediction"].tolist() == [0, 1]
    assert set(sent.columns) >= {"_ts", "_model_version"}
    logger.flush()  # nothing buffered: nothing sent
    assert len(collector.received) == 1


def test_inference_logger_sampling_and_off_switch(serving, api_server, monkeypatch):
    url, _ = api_server
    monkeypatch.setenv("MB_API_URL", url)
    monkeypatch.setenv("MB_TOKEN", "t")
    monkeypatch.setenv("MB_LOG_SAMPLE_RATE", "0")
    assert not serving.InferenceLogger().enabled
    monkeypatch.setenv("MB_LOG_SAMPLE_RATE", "0.5")
    logger = serving.InferenceLogger()
    values = iter([0.1, 0.9, 0.2, 0.8])
    monkeypatch.setattr(serving.random, "random", lambda: next(values))
    for _ in range(4):
        logger.record(pd.DataFrame({"x": [1]}), np.array([0]))
    assert logger.rows == 2
    monkeypatch.delenv("MB_TOKEN")
    assert not serving.InferenceLogger().enabled


def test_failed_uploads_do_not_break_predictions(serving, monkeypatch):
    monkeypatch.setenv("MB_API_URL", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setenv("MB_TOKEN", "t")
    monkeypatch.setenv("MB_LOG_SAMPLE_RATE", "1")
    logger = serving.InferenceLogger()
    logger.record(pd.DataFrame({"x": [1]}), np.array([0]))
    logger.flush()
    assert 'mb_serving_inference_logged_rows_total{outcome="failed"}' in generate_latest().decode()
