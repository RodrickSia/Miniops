"""FastAPI application factory for the MiniBricks control plane."""

import importlib
import logging
import pkgutil
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app import routers as routers_pkg
from app.config import get_settings
from app.db import get_engine, init_db
from app.services import platform_metrics, tracing
from app.services.http_metrics import HttpMetricsMiddleware

log = logging.getLogger("minibricks")


def _include_routers(application: FastAPI) -> None:
    """Every module in app/routers that defines `router` is mounted (keeps features self-contained)."""
    for module_info in sorted(pkgutil.iter_modules(routers_pkg.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"app.routers.{module_info.name}")
        router = getattr(module, "router", None)
        if router is not None:
            application.include_router(router)


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    init_db()
    from app.services import bootstrap

    bootstrap.run()
    scheduler = None
    if settings.scheduler_enabled:
        from app.scheduler.loop import SchedulerService

        scheduler = SchedulerService()
        scheduler.start()
    application.state.scheduler = scheduler
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    application = FastAPI(
        title="MiniBricks API",
        version="0.1.0",
        description="Control plane for notebooks, training runs, environments, datasets, models and serving.",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    application.add_middleware(HttpMetricsMiddleware)
    platform_metrics.register()
    tracing.setup(application)  # no-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    if settings.extra_cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.extra_cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @application.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok"}

    @application.get("/readyz", include_in_schema=False)
    def readyz() -> dict:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        scheduler = getattr(application.state, "scheduler", None)
        return {"status": "ready", "scheduler_leader": bool(scheduler and scheduler.is_leader)}

    @application.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    _include_routers(application)
    return application


app = create_app()
