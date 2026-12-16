"""Runs: every unit of work the scheduler places (jobs, notebooks, builds, Terraform, serving on BYO)."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

# Kinds
KIND_JOB = "job"
KIND_NOTEBOOK = "notebook"
KIND_SERVING = "serving"
KIND_BUILD = "build"
KIND_TERRAFORM = "terraform"
KIND_DRIFT = "drift"  # scheduled Evidently job of an endpoint (FR-9.3)
RUN_KINDS = (KIND_JOB, KIND_NOTEBOOK, KIND_SERVING, KIND_BUILD, KIND_TERRAFORM, KIND_DRIFT)
LONG_RUNNING_KINDS = (KIND_NOTEBOOK, KIND_SERVING)

# Lifecycle (FR-5.2): queued -> scheduled -> running -> succeeded | failed | cancelled
QUEUED = "queued"
SCHEDULED = "scheduled"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
ACTIVE_STATUSES = (SCHEDULED, RUNNING)
TERMINAL_STATUSES = (SUCCEEDED, FAILED, CANCELLED)

COMPUTE_SERVERLESS = "serverless"
COMPUTE_MACHINE = "machine"


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_queue", "status", "compute_type", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default=KIND_JOB)
    name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default=QUEUED, index=True)
    message: Mapped[str | None] = mapped_column(Text)

    # placement
    compute_type: Mapped[str] = mapped_column(String(16), default=COMPUTE_SERVERLESS)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"))
    required_label: Mapped[str] = mapped_column(String(16), default="runner")
    size: Mapped[str] = mapped_column(String(16), default="small")
    claimed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"))
    backend_ref: Mapped[str | None] = mapped_column(String(128))
    address: Mapped[str | None] = mapped_column(String(255))  # host:port of a notebook/serving container
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)

    # what runs
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("environments.id", ondelete="SET NULL")
    )
    image: Mapped[str] = mapped_column(String(300))
    image_digest: Mapped[str | None] = mapped_column(String(100))
    spec: Mapped[dict] = mapped_column(JSON, default=dict)

    # lineage (FR-5.3, NFR reproducibility)
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    git_commit: Mapped[str | None] = mapped_column(String(64))
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL"), index=True
    )
    outputs: Mapped[dict] = mapped_column(JSON, default=dict)

    exit_code: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunLog(Base):
    """Log lines of a run. Agents push them; the Kubernetes backend copies them when a pod finishes."""

    __tablename__ = "run_logs"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    stream: Mapped[str] = mapped_column(String(8), default="stdout")
    line: Mapped[str] = mapped_column(Text)
