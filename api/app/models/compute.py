"""BYO machines and execution environments."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

# Machine lifecycle (FR-2.3): provisioning -> online -> busy -> offline -> terminated
MACHINE_PROVISIONING = "provisioning"
MACHINE_ONLINE = "online"
MACHINE_BUSY = "busy"
MACHINE_OFFLINE = "offline"
MACHINE_TERMINATING = "terminating"
MACHINE_TERMINATED = "terminated"
MACHINE_ERROR = "error"
MACHINE_LIVE = (MACHINE_ONLINE, MACHINE_BUSY)

MACHINE_LABELS = ("runner", "serving", "notebook")


class Machine(Base):
    __tablename__ = "machines"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(16))  # "self_hosted" | "ec2"
    status: Mapped[str] = mapped_column(String(16), default=MACHINE_PROVISIONING, index=True)
    labels: Mapped[list] = mapped_column(JSON, default=lambda: ["runner"])
    specs: Mapped[dict] = mapped_column(JSON, default=dict)  # cpu, memory, os, docker version...
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)  # latest samples pushed by the agent
    instance_type: Mapped[str | None] = mapped_column(String(32))
    region: Mapped[str | None] = mapped_column(String(32))
    address: Mapped[str | None] = mapped_column(String(255))  # advertised host for notebooks/serving
    registration_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    registration_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tf_outputs: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    terminated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


ENV_READY = "ready"
ENV_BUILDING = "building"
ENV_FAILED = "failed"


class Environment(Base):
    """A container image runs execute in. Base environments have no project (shared by all)."""

    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="custom")  # "base" | "custom"
    description: Mapped[str] = mapped_column(Text, default="")
    base_environment: Mapped[str | None] = mapped_column(String(64))
    image: Mapped[str] = mapped_column(String(300))
    image_digest: Mapped[str | None] = mapped_column(String(100))
    requirements: Mapped[str] = mapped_column(Text, default="")
    conda_yaml: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default=ENV_READY)
    build_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL", use_alter=True, name="fk_environments_build_run")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
