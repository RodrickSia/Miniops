"""Serving wrapper for registered MLflow models (FR-8).

Routes live under MB_ROOT_PATH (/serving/<project>/<endpoint>) because the gateway and the ingress forward
the full path. /health and /ready also answer at the root for Kubernetes probes.

With OTEL_EXPORTER_OTLP_ENDPOINT set (the platform sets it for endpoints in the cluster), each request is
traced: Traefik's trace continues here, with a span for the model's prediction, and log lines carry the trace
ID. Probes and /metrics are not traced.

POST /predict accepts the MLflow scoring formats: dataframe_records, dataframe_split, instances or inputs.
The caller must send the endpoint's API key (Authorization: Bearer <key> or X-API-Key). Only its SHA-256 is
known here.
"""

import hashlib
import hmac
import io
import json
import logging
import math
import os
import random
import threading
import time
import urllib.request
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

log = logging.getLogger("mb_serving")
logging.basicConfig(
    level=os.environ.get("MB_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s"
)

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
PREDICTED = Counter("mb_serving_predictions_total", "Predictions by class (classifiers)", ["value"])
LOGGED = Counter(
    "mb_serving_inference_logged_rows_total", "Rows of inference data sent for logging", ["outcome"]
)

MAX_CLASSES = 20
BUCKET_SAMPLE = 200


class PredictionStats:
    """Prediction distribution for the monitoring page (FR-9.1). Classifiers count each class (at most
    MAX_CLASSES, then "other"). Regressors get a histogram whose buckets are the deciles of the first
    BUCKET_SAMPLE predictions, since a model's output range is not known in advance."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.kind: str | None = None
        self.classes: set[str] = set()
        self.pending: list[float] = []
        self.histogram: Histogram | None = None

    @staticmethod
    def _is_class(value) -> bool:
        if isinstance(value, bool | str | np.bool_):
            return True
        if isinstance(value, int | np.integer):
            return True
        return isinstance(value, float | np.floating) and float(value).is_integer() and abs(value) < 1000

    def observe(self, values: list) -> None:
        values = [v for v in values if not isinstance(v, list | dict | tuple)]
        if not values:
            return
        with self.lock:
            if self.kind is None:
                self.kind = "class" if all(self._is_class(v) for v in values) else "value"
            if self.kind == "class":
                for v in values:
                    label = str(v.item() if hasattr(v, "item") else v)
                    if label not in self.classes and len(self.classes) >= MAX_CLASSES:
                        label = "other"
                    else:
                        self.classes.add(label)
                    PREDICTED.labels(label).inc()
                return
            numbers = [
                float(v) for v in values if isinstance(v, int | float | np.number) and math.isfinite(float(v))
            ]
            if self.histogram is None:
                self.pending.extend(numbers)
                if len(self.pending) < BUCKET_SAMPLE:
                    return
                self.histogram = Histogram(
                    "mb_serving_prediction_value",
                    "Predicted values (regressors)",
                    buckets=deciles(self.pending),
                )
                numbers, self.pending = self.pending, []
            for n in numbers:
                self.histogram.observe(n)


def deciles(values: list[float]) -> list[float]:
    ordered = sorted(values)
    cuts = {float(f"{ordered[min(len(ordered) - 1, int(len(ordered) * q / 10))]:.4g}") for q in range(1, 10)}
    return sorted(cuts) or [0.0]


def mask(value) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return "pii:" + hashlib.sha256(str(value).encode()).hexdigest()[:16]


class InferenceLogger:
    """Samples requests and their predictions and sends them to the platform as Parquet (FR-9.2).

    Columns listed in MB_PII_FIELDS are replaced by a SHA-256 prefix before anything leaves the
    pod: equal values stay equal (so drift still sees their distribution), but the value itself is gone.
    """

    def __init__(self) -> None:
        self.url = os.environ.get("MB_API_URL", "").rstrip("/") + "/api/serving/inference"
        self.token = os.environ.get("MB_TOKEN", "")
        self.rate = float(os.environ.get("MB_LOG_SAMPLE_RATE", "1") or 0)
        try:
            self.pii = set(json.loads(os.environ.get("MB_PII_FIELDS") or "[]"))
        except ValueError:
            self.pii = set()
        self.flush_seconds = float(os.environ.get("MB_LOG_FLUSH_SECONDS", "30"))
        self.max_rows = int(os.environ.get("MB_LOG_MAX_ROWS", "1000"))
        self.enabled = bool(os.environ.get("MB_API_URL") and self.token and self.rate > 0)
        self.lock = threading.Lock()
        self.frames: list[pd.DataFrame] = []
        self.rows = 0
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.enabled and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="inference-log", daemon=True)
            self.thread.start()

    def record(self, data, prediction) -> None:
        if not self.enabled or random.random() >= self.rate:
            return
        frame = to_frame(data).head(self.max_rows).copy()
        for column in self.pii & set(map(str, frame.columns)):
            frame[column] = frame[column].map(mask)
        add_predictions(frame, prediction)
        frame["_ts"] = time.time()
        frame["_model_version"] = MODEL_VERSION
        with self.lock:
            self.frames.append(frame)
            self.rows += len(frame)
            full = self.rows >= self.max_rows
        if full:
            threading.Thread(target=self.flush, daemon=True).start()

    def _loop(self) -> None:
        while not self.stop.wait(self.flush_seconds):
            self.flush()

    def flush(self) -> None:
        with self.lock:
            frames, self.frames, self.rows = self.frames, [], 0
        if not frames:
            return
        batch = pd.concat(frames, ignore_index=True)
        batch.columns = [str(c) for c in batch.columns]
        for column in batch.columns:  # mixed object columns cannot be written as Parquet
            if batch[column].dtype == object:
                batch[column] = batch[column].map(
                    lambda v: v if v is None or isinstance(v, str) else json.dumps(v, default=str)
                )
        buffer = io.BytesIO()
        batch.to_parquet(buffer, index=False)
        request = urllib.request.Request(
            self.url,
            data=buffer.getvalue(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/octet-stream",
                "X-MB-Rows": str(len(batch)),
                "X-MB-Model-Version": MODEL_VERSION or "?",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                resp.read()
            LOGGED.labels("sent").inc(len(batch))
        except Exception as exc:  # noqa: BLE001
            LOGGED.labels("failed").inc(len(batch))
            log.warning("could not send %d logged rows: %s", len(batch), exc)

    def close(self) -> None:
        self.stop.set()
        self.flush()


def to_frame(data) -> pd.DataFrame:
    if isinstance(data, pd.DataFrame):
        return data
    array = np.asarray(data)
    if array.ndim == 1:
        array = array.reshape(1, -1) if array.dtype != object else array.reshape(-1, 1)
    if array.ndim != 2:
        array = array.reshape(array.shape[0], -1)
    return pd.DataFrame(array, columns=[f"f{i}" for i in range(array.shape[1])])


def add_predictions(frame: pd.DataFrame, prediction) -> None:
    if isinstance(prediction, pd.DataFrame):
        for column in prediction.columns:
            values = prediction[column].tolist()
            if len(values) == len(frame):
                frame[f"_prediction_{column}"] = values
        return
    values = prediction.tolist() if isinstance(prediction, pd.Series | np.ndarray) else prediction
    if isinstance(values, list) and len(values) == len(frame):
        frame["_prediction"] = [json.dumps(v) if isinstance(v, list | dict) else v for v in values]
    else:
        frame["_prediction"] = json.dumps(values, default=str)


stats = PredictionStats()
inference_log = InferenceLogger()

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
    inference_log.start()
    yield
    inference_log.close()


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
        with span(
            "model.predict",
            **{"mb.model": MODEL_NAME, "mb.model_version": MODEL_VERSION, "mb.rows": len(data)},
        ):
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
    output = to_json(prediction)
    try:
        if isinstance(output, list):
            stats.observe(output if not (output and isinstance(output[0], dict)) else [])
        inference_log.record(data, prediction)
    except Exception:
        log.exception("could not record the prediction for monitoring")
    return {"predictions": output, "model": MODEL_NAME, "version": MODEL_VERSION}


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

tracer = None  # set by setup_tracing


def span(name: str, **attributes):
    """A child span of the current request, or nothing when tracing is off."""
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_span(name, attributes=attributes)


class TraceIdFilter(logging.Filter):
    """Ends log lines written inside a traced request with trace_id=<id>, for the Loki to Tempo link."""

    def filter(self, record: logging.LogRecord) -> bool:
        from opentelemetry import trace

        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid and ctx.trace_flags.sampled and isinstance(record.msg, str):
            record.msg = f"{record.msg} trace_id={ctx.trace_id:032x}"
        return True


def setup_tracing(application: FastAPI, exporter=None) -> bool:
    """Trace requests when a collector is set (or an exporter given) and OpenTelemetry is installed."""
    global tracer
    if exporter is None and not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        if exporter is None:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter()
    except ImportError:
        log.warning("OTEL_EXPORTER_OTLP_ENDPOINT is set but OpenTelemetry is not installed: no tracing")
        return False
    # Resource.create reads OTEL_SERVICE_NAME and OTEL_RESOURCE_ATTRIBUTES (namespace, project, model)
    provider = TracerProvider(
        resource=Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", "minibricks-serving")})
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(
        application, tracer_provider=provider, excluded_urls="health,ready,metrics"
    )
    tracer = provider.get_tracer("mb_serving")
    for handler in logging.getLogger().handlers:
        handler.addFilter(TraceIdFilter())
    log.info("tracing on")
    return True


setup_tracing(app)


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
