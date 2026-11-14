"""Serving wrapper for registered MLflow models (FR-8).

Routes live under MB_ROOT_PATH (/serving/<project>/<endpoint>) because the gateway and the ingress forward
the full path. /health and /ready also answer at the root for Kubernetes probes.

POST /predict accepts the MLflow scoring formats: dataframe_records, dataframe_split, instances or inputs.
The caller must send the endpoint's API key (Authorization: Bearer <key> or X-API-Key). Only its SHA-256 is
known here.
"""

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

log = logging.getLogger("mb_serving")
logging.basicConfig(level=os.environ.get("MB_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")

ROOT = os.environ.get("MB_ROOT_PATH", "").rstrip("/")
MODEL_URI = os.environ.get("MB_MODEL_URI", "")
MODEL_NAME = os.environ.get("MB_MODEL_NAME", "")
MODEL_VERSION = os.environ.get("MB_MODEL_VERSION", "")
KEY_SHA256 = os.environ.get("MB_API_KEY_SHA256", "")

REQUESTS = Counter("mb_serving_requests_total", "Prediction requests by outcome", ["outcome"])
LATENCY = Histogram(
    "mb_serving_request_seconds",
    "Prediction latency",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
ROWS = Counter("mb_serving_rows_total", "Rows scored")
LOADED = Gauge("mb_serving_model_loaded", "1 once the model is loaded")

MODEL_DIR = os.environ.get("MB_MODEL_DIR", "/tmp/mb-model")

state: dict = {"model": None, "error": None, "loaded_at": None, "example": None}


def read_example(model_dir: str):
    """The request body MLflow saved with the model's input example (MLflow >= 2.17), if any."""
    path = Path(model_dir) / "serving_input_example.json"
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except (OSError, ValueError):
        return None


def load_model() -> None:
    started = time.monotonic()
    try:
        import mlflow.artifacts
        import mlflow.pyfunc

        log.info("loading %s", MODEL_URI)
        local = mlflow.artifacts.download_artifacts(artifact_uri=MODEL_URI, dst_path=MODEL_DIR)
        state["model"] = mlflow.pyfunc.load_model(local)
        state["example"] = read_example(local)
        state["loaded_at"] = time.time()
        LOADED.set(1)
        log.info("model loaded in %.1fs", time.monotonic() - started)
    except Exception as exc:
        state["error"] = str(exc)
        log.exception("could not load %s", MODEL_URI)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=load_model, daemon=True).start()
    yield


def check_key(request: Request) -> None:
    if not KEY_SHA256:
        return
    header = request.headers.get("authorization", "")
    key = header[7:].strip() if header.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    digest = hashlib.sha256(key.encode()).hexdigest()
    if not key or not hmac.compare_digest(digest, KEY_SHA256):
        raise HTTPException(401, "Missing or invalid API key.")


def to_input(body: dict):
    if not isinstance(body, dict):
        raise HTTPException(422, "Send a JSON object.")
    if "dataframe_records" in body:
        return pd.DataFrame.from_records(body["dataframe_records"])
    if "dataframe_split" in body:
        split = body["dataframe_split"]
        return pd.DataFrame(split.get("data"), columns=split.get("columns"), index=split.get("index"))
    for key in ("instances", "inputs"):
        if key in body:
            value = body[key]
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return pd.DataFrame.from_records(value)
            if isinstance(value, dict):
                return pd.DataFrame(value)
            return np.asarray(value)
    raise HTTPException(422, "Send one of: dataframe_records, dataframe_split, instances, inputs.")


def to_json(prediction):
    if isinstance(prediction, pd.DataFrame):
        return prediction.to_dict(orient="records")
    if isinstance(prediction, pd.Series | np.ndarray):
        return prediction.tolist()
    return prediction


router = APIRouter()
probes = APIRouter()


@router.post("/predict")
@router.post("/invocations")  # MLflow's own scoring path, for compatible clients
async def predict(request: Request):
    check_key(request)
    if state["model"] is None:
        raise HTTPException(503, state["error"] or "The model is still loading.")
    try:
        body = await request.json()
    except ValueError as exc:
        REQUESTS.labels("bad_request").inc()
        raise HTTPException(422, "The body is not valid JSON.") from exc
    started = time.perf_counter()
    try:
        data = to_input(body)
        prediction = await run_in_threadpool(state["model"].predict, data)
    except HTTPException:
        REQUESTS.labels("bad_request").inc()
        raise
    except Exception as exc:
        REQUESTS.labels("error").inc()
        raise HTTPException(400, f"Prediction failed: {exc}") from exc
    LATENCY.observe(time.perf_counter() - started)
    REQUESTS.labels("ok").inc()
    ROWS.inc(len(data))
    return {"predictions": to_json(prediction), "model": MODEL_NAME, "version": MODEL_VERSION}


@router.get("/")
def info():
    model = state["model"]
    signature = None
    if model is not None and model.metadata.signature is not None:
        signature = model.metadata.signature.to_dict()
    return {
        "model": MODEL_NAME,
        "version": MODEL_VERSION,
        "ready": model is not None,
        "error": state["error"],
        "signature": signature,
    }


@router.get("/example")
def example(request: Request):
    """A request body built from the model's input example. Example rows come from training data, so
    this needs the key like /predict does."""
    check_key(request)
    if state["model"] is None:
        raise HTTPException(503, state["error"] or "The model is still loading.")
    return {"payload": state["example"]}


@probes.get("/health")
def health():
    return {"status": "ok"}


@probes.get("/ready")
def ready():
    if state["model"] is None:
        return JSONResponse({"ready": False, "error": state["error"]}, status_code=503)
    return {"ready": True}


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router, prefix=ROOT)
app.include_router(probes)
if ROOT:
    app.include_router(probes, prefix=ROOT)


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
