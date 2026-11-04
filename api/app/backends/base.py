"""Types shared by the execution backends (spec 3.1: one scheduler, two backends)."""

from dataclasses import dataclass, field
from datetime import datetime

PHASE_PENDING = "pending"
PHASE_RUNNING = "running"
PHASE_SUCCEEDED = "succeeded"
PHASE_FAILED = "failed"
PHASE_MISSING = "missing"


@dataclass
class RunPayload:
    """Everything needed to start a run's container, on Kubernetes or on a BYO machine."""

    run_id: str
    kind: str
    name: str
    project: str
    image: str
    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)  # never logged; a k8s Secret or agent payload
    cpu: float = 1.0
    memory_mb: int = 2048
    size: str = "small"
    ports: list[int] = field(default_factory=list)
    extra: dict = field(default_factory=dict)  # kind-specific (build context, notebook base URL, ...)

    def to_agent_json(self) -> dict:
        return {
            "id": self.run_id,
            "kind": self.kind,
            "name": self.name,
            "project": self.project,
            "image": self.image,
            "command": self.command,
            "env": {**self.env, **self.secret_env},
            "secret_values": [v for v in self.secret_env.values() if len(v) >= 4],
            "cpu": self.cpu,
            "memory_mb": self.memory_mb,
            "ports": self.ports,
            "extra": self.extra,
        }


@dataclass
class BackendStatus:
    phase: str
    exit_code: int | None = None
    message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    image_digest: str | None = None


@dataclass
class DeploymentStatus:
    phase: str  # deploying | ready | failed | missing
    ready_replicas: int = 0
    desired_replicas: int = 0
    message: str | None = None
