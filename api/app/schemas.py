"""Response models shared by several routers."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORM):
    id: uuid.UUID
    username: str
    display_name: str
    is_org_admin: bool
    created_at: datetime


class ProjectOut(ORM):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    created_at: datetime
    max_concurrent_runs: int
    max_cpu_hours_per_day: float
    aws_role_arn: str | None
    gate_metric: str
    gate_threshold: float
    gate_direction: str


class ProjectWithRole(ProjectOut):
    role: str


class MachineOut(ORM):
    id: uuid.UUID
    name: str
    type: str
    status: str
    labels: list[str]
    specs: dict[str, Any]
    metrics: dict[str, Any]
    instance_type: str | None
    region: str | None
    address: str | None
    last_heartbeat_at: datetime | None
    tf_outputs: dict[str, Any]
    error: str | None
    created_at: datetime


class EnvironmentOut(ORM):
    id: uuid.UUID
    name: str
    kind: str
    description: str
    base_environment: str | None
    image: str
    image_digest: str | None
    requirements: str
    conda_yaml: str
    status: str
    build_run_id: uuid.UUID | None
    created_at: datetime


class RunOut(ORM):
    id: uuid.UUID
    kind: str
    name: str
    status: str
    message: str | None
    compute_type: str
    machine_id: uuid.UUID | None
    claimed_by: uuid.UUID | None
    size: str
    image: str
    image_digest: str | None
    environment_id: uuid.UUID | None
    spec: dict[str, Any]
    mlflow_run_id: str | None
    git_commit: str | None
    dataset_version_id: uuid.UUID | None
    outputs: dict[str, Any]
    exit_code: int | None
    attempt: int
    created_by: uuid.UUID | None
    created_at: datetime
    scheduled_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


class LogLine(ORM):
    id: int
    ts: datetime
    stream: str
    line: str


class Page(BaseModel):
    items: list[Any]
    total: int
