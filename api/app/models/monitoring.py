"""User-facing monitoring (FR-9): inference logging, drift reports and project alert rules."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

# Alert rule kinds (FR-9.4) and where they are sent
ALERT_LATENCY_P95 = "latency_p95"  # seconds, per endpoint
ALERT_ERROR_RATE = "error_rate"  # share of failed predictions, per endpoint
ALERT_DRIFT = "drift"  # share of drifted features, per endpoint
ALERT_JOB_FAILURE = "job_failure"  # any failed job in the project
ALERT_MACHINE_OFFLINE = "machine_offline"  # any of the project's machines offline
ALERT_KINDS = (ALERT_LATENCY_P95, ALERT_ERROR_RATE, ALERT_DRIFT, ALERT_JOB_FAILURE, ALERT_MACHINE_OFFLINE)
ENDPOINT_ALERT_KINDS = (ALERT_LATENCY_P95, ALERT_ERROR_RATE, ALERT_DRIFT)
CHANNELS = ("slack", "discord", "webhook", "email", "none")


class DeploymentMonitoring(Base):
    """Monitoring options of one endpoint. A table of its own, so existing databases need no migration."""

    __tablename__ = "deployment_monitoring"

    deployment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), primary_key=True
    )
    sample_rate: Mapped[float] = mapped_column(Float, default=1.0)  # share of requests logged
    pii_fields: Mapped[list] = mapped_column(JSON, default=list)  # input columns masked before logging
    drift_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class InferenceBatch(Base):
    """One Parquet file of sampled requests and predictions written to the data bucket (FR-9.2)."""

    __tablename__ = "inference_batches"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    deployment: Mapped[str] = mapped_column(String(40), index=True)
    model_version: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(500))
    rows: Mapped[int] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DriftReport(Base):
    """Result of one drift job: recent inference data against the training dataset version (FR-9.3)."""

    __tablename__ = "drift_reports"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    deployment: Mapped[str] = mapped_column(String(40), index=True)
    model_version: Mapped[str] = mapped_column(String(20))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    reference: Mapped[str] = mapped_column(String(300))  # dataset name:version
    reference_rows: Mapped[int] = mapped_column(Integer, default=0)
    current_rows: Mapped[int] = mapped_column(Integer, default=0)
    drift_share: Mapped[float] = mapped_column(Float, default=0.0)  # share of features that drifted
    dataset_drift: Mapped[bool] = mapped_column(Boolean, default=False)
    features: Mapped[dict] = mapped_column(JSON, default=dict)  # name -> {score, drifted, method}
    report_key: Mapped[str | None] = mapped_column(String(500))  # HTML report in the data bucket
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AlertRule(Base):
    """A project alert rule. The API renders it into a PrometheusRule and an AlertmanagerConfig in the
    project's namespace, so Alertmanager only routes the project's own alerts to its channel."""

    __tablename__ = "alert_rules"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(24))
    deployment: Mapped[str | None] = mapped_column(String(40))  # endpoint rules only
    threshold: Mapped[float] = mapped_column(Float, default=0.0)
    for_minutes: Mapped[int] = mapped_column(Integer, default=5)
    channel: Mapped[str] = mapped_column(String(16), default="none")
    target_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)  # webhook URL or email address
    target_hint: Mapped[str | None] = mapped_column(String(80))  # shown in the UI instead of the secret
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
