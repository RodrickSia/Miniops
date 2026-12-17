"""Runtime settings, read from MB_* environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Serverless size tiers. Limits match the spec (small 1 vCPU / 2 GB, medium 2/4, large 4/8);
# requests are lower so runs bin-pack onto t3.large nodes (2 vCPU / 8 GiB).
SIZE_TIERS: dict[str, dict[str, float | str]] = {
    "small": {"cpu": 1.0, "memory_mb": 2048, "request_cpu": "250m", "request_memory": "1Gi"},
    "medium": {"cpu": 2.0, "memory_mb": 4096, "request_cpu": "500m", "request_memory": "2Gi"},
    "large": {"cpu": 4.0, "memory_mb": 8192, "request_cpu": "1", "request_memory": "4Gi"},
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MB_", env_file=".env", extra="ignore")

    env: str = "dev"
    log_level: str = "INFO"

    # --- database -------------------------------------------------------------------------
    database_url: str = "postgresql+psycopg://minibricks:minibricks@localhost:5432/minibricks"

    # --- auth -----------------------------------------------------------------------------
    jwt_secret: str = "dev-insecure-change-me"
    jwt_ttl_hours: int = 12
    run_token_ttl_hours: int = 72
    fernet_key: str = ""  # urlsafe base64 32-byte key; derived from jwt_secret when empty (dev only)
    allow_signup: bool = True
    cookie_secure: bool = False

    # --- URLs -----------------------------------------------------------------------------
    public_url: str = "http://localhost:8080"  # what browsers and CI use
    internal_url: str = "http://minibricks-api.minibricks.svc.cluster.local:8000"  # what runner pods use
    # What agents, and the runs they start, use to reach the platform. Defaults to public_url; the local
    # compose stack sets the gateway's address on the shared docker network instead.
    machine_url: str = ""
    # Docker network for agents in local development ("" = host networking, as on real machines).
    agent_docker_network: str = ""

    # --- object storage -------------------------------------------------------------------
    s3_endpoint_url: str | None = None  # MinIO in local dev; empty on AWS
    s3_public_endpoint_url: str | None = None  # endpoint in presigned URLs handed to browsers (local dev)
    s3_create_buckets: bool = False  # local dev: create the buckets at startup when using a custom endpoint
    s3_region: str = "us-east-1"
    s3_artifacts_bucket: str = "minibricks-artifacts"
    s3_data_bucket: str = "minibricks-data"
    # EKS: keep each project's datasets under its namespace's name (proj-<slug>/), the folder the runner
    # role's S3 policy allows through the kubernetes-namespace session tag. Off locally (<slug>/).
    s3_namespace_folders: bool = False
    # Local dev only: pass static S3 credentials into runs (on EKS, runs get Pod Identity instead)
    runner_s3_access_key_id: str = ""
    runner_s3_secret_access_key: str = ""

    # --- MLflow ---------------------------------------------------------------------------
    # API -> MLflow. The server runs with --static-prefix /mlflow, so the UI and REST API share one path.
    mlflow_tracking_uri: str = "http://localhost:5000/mlflow"
    mlflow_runner_uri: str = ""  # injected into serverless runs; defaults to mlflow_tracking_uri
    mlflow_public_path: str = "/mlflow"  # UI link prefix, served behind ForwardAuth

    # --- execution ------------------------------------------------------------------------
    execution_backend: str = "none"  # "kubernetes" or "none" (agent-only)
    scheduler_enabled: bool = True
    scheduler_interval_seconds: float = 2.0
    leader_election: str = "pg"  # "lease" (Kubernetes) or "pg" (advisory lock)
    lease_name: str = "minibricks-scheduler"
    lease_duration_seconds: int = 15
    platform_namespace: str = "minibricks"
    namespace_prefix: str = "proj-"
    heartbeat_timeout_seconds: int = 45
    max_run_attempts: int = 3
    notebook_idle_timeout_seconds: int = 3600
    machine_provision_timeout_seconds: int = 1800

    # --- images ---------------------------------------------------------------------------
    image_registry: str = "minibricks"  # e.g. 123456789012.dkr.ecr.us-east-1.amazonaws.com/minibricks
    image_tag: str = "latest"
    env_image_repository: str = ""  # custom environment images; defaults to {image_registry}/envs
    kaniko_image: str = "gcr.io/kaniko-project/executor:v1.23.2"
    image_pull_policy: str = "IfNotPresent"

    # --- Kubernetes specifics -------------------------------------------------------------
    project_quota_cpu: str = "8"
    project_quota_memory: str = "24Gi"
    project_quota_pods: str = "30"
    workspace_volume_size: str = "10Gi"
    storage_class: str = ""  # empty = cluster default
    serving_ingress_enabled: bool = False
    ingress_class: str = "traefik"
    eks_cluster_name: str = ""
    runner_role_arn: str = ""  # Pod Identity role for runner pods (namespace-scoped by session tags)
    kaniko_service_account: str = "kaniko"
    terraform_service_account: str = "terraform-runner"

    # --- BYO EC2 --------------------------------------------------------------------------
    platform_aws_account_id: str = ""
    machines_state_bucket: str = ""
    # The platform's outbound addresses (NAT): the only sources allowed to reach endpoints on EC2 machines
    platform_egress_cidrs: list[str] = Field(default_factory=list)
    agent_image: str = ""  # defaults to {image_registry}/agent:{image_tag}

    # --- defaults -------------------------------------------------------------------------
    # Monitoring (FR-9, FR-10). Empty URLs turn the query proxy off.
    prometheus_url: str = ""  # e.g. http://kube-prometheus-stack-prometheus.monitoring:9090
    loki_url: str = ""  # e.g. http://loki.monitoring:3100
    monitoring_namespace: str = "monitoring"
    # OpenTelemetry collector (Alloy, OTLP/HTTP) for jobs and endpoints that run in the cluster; empty: they
    # send no traces. Their namespaces may then reach the collector's pods on this port, and nothing else
    # in the monitoring namespace.
    runner_otlp_endpoint: str = ""  # e.g. http://alloy.monitoring.svc.cluster.local:4318
    otlp_collector_labels: dict[str, str] = Field(default_factory=lambda: {"app.kubernetes.io/name": "alloy"})
    otlp_collector_port: int = 4318
    alert_crds_enabled: bool = False  # write PrometheusRule and AlertmanagerConfig objects (needs the CRDs)
    grafana_public_path: str = "/grafana"
    drift_interval_minutes: int = 60
    drift_window_hours: int = 24
    drift_min_rows: int = 30
    inference_max_batch_bytes: int = 5_000_000
    deployment_token_ttl_days: int = 365

    default_max_concurrent_runs: int = 4
    default_max_cpu_hours_per_day: float = 48.0
    seed_base_environments: bool = True
    extra_cors_origins: list[str] = Field(default_factory=list)

    def image(self, name: str) -> str:
        return f"{self.image_registry}/{name}:{self.image_tag}"

    @property
    def env_repository(self) -> str:
        return self.env_image_repository or f"{self.image_registry}/envs"

    @property
    def machine_base_url(self) -> str:
        return (self.machine_url or self.public_url).rstrip("/")

    @property
    def runner_mlflow_uri(self) -> str:
        return self.mlflow_runner_uri or self.mlflow_tracking_uri

    @property
    def agent_image_ref(self) -> str:
        return self.agent_image or self.image("agent")


@lru_cache
def get_settings() -> Settings:
    return Settings()
