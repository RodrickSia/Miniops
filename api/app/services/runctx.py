"""Builds the container payload for a run: image, command, resources and injected environment (FR-4.3).

Every run gets the MLflow tracking URI and experiment, a run-scoped API token, the project's DVC remote,
its dataset (presigned URL) and the secrets it asked for. On BYO machines the URLs point at the public
gateway instead of in-cluster services.
"""

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backends.base import RunPayload
from app.config import SIZE_TIERS, get_settings
from app.models import Dataset, DatasetVersion, Machine, Project, ProjectSecret, Run
from app.models.runs import (
    COMPUTE_SERVERLESS,
    KIND_BUILD,
    KIND_DRIFT,
    KIND_JOB,
    KIND_NOTEBOOK,
    KIND_SERVING,
    KIND_TERRAFORM,
)
from app.security import create_run_token, decrypt
from app.services import tracing
from app.services.registry import registry_auth
from app.services.storage import get_storage

log = logging.getLogger(__name__)


def notebook_base_url(project: Project, run: Run) -> str:
    return f"/api/projects/{project.slug}/notebook-servers/{run.id}/proxy/"


def _common_env(project: Project, run: Run, serverless: bool) -> tuple[dict[str, str], dict[str, str]]:
    s = get_settings()
    storage = get_storage()
    api_url = s.internal_url if serverless else s.machine_base_url
    env = {
        "MB_RUN_ID": str(run.id),
        "MB_RUN_NAME": run.name,
        "MB_RUN_KIND": run.kind,
        "MB_PROJECT": project.slug,
        "MB_API_URL": api_url,
        "MB_DVC_REMOTE": storage.dvc_remote(project.slug),
        "PYTHONUNBUFFERED": "1",
    }
    secret_env = {"MB_TOKEN": create_run_token(run.id, project.id)}
    if serverless:
        env["MLFLOW_TRACKING_URI"] = s.runner_mlflow_uri
    else:
        env["MLFLOW_TRACKING_URI"] = s.machine_base_url + s.mlflow_public_path
        secret_env["MLFLOW_TRACKING_TOKEN"] = secret_env["MB_TOKEN"]  # accepted by the /mlflow ForwardAuth
    if serverless and s.runner_s3_access_key_id:  # local development with MinIO
        secret_env["AWS_ACCESS_KEY_ID"] = s.runner_s3_access_key_id
        secret_env["AWS_SECRET_ACCESS_KEY"] = s.runner_s3_secret_access_key
        if s.s3_endpoint_url:
            env["AWS_ENDPOINT_URL_S3"] = s.s3_endpoint_url
            env["MLFLOW_S3_ENDPOINT_URL"] = s.s3_endpoint_url
    env["AWS_REGION"] = s.s3_region
    if serverless:
        env.update(
            tracing.runner_env(
                f"minibricks-{run.kind}",
                f"{s.namespace_prefix}{project.slug}",
                **{"mb.project": project.slug, "mb.run_id": str(run.id), "mb.run_name": run.name},
            )
        )
    return env, secret_env


def _project_secrets(db: Session, project: Project, names: list[str]) -> dict[str, str]:
    if not names:
        return {}
    rows = db.scalars(
        select(ProjectSecret).where(ProjectSecret.project_id == project.id, ProjectSecret.name.in_(names))
    ).all()
    return {r.name: decrypt(r.value_encrypted) for r in rows}


def _dataset_env(db: Session, project: Project, run: Run) -> dict[str, str]:
    if run.dataset_version_id is None:
        return {}
    version = db.get(DatasetVersion, run.dataset_version_id)
    if version is None:
        return {}
    dataset = db.get(Dataset, version.dataset_id)
    s = get_settings()
    key = get_storage().dvc_key(project.slug, version.md5)
    return {
        "MB_DATASET_NAME": dataset.name,
        "MB_DATASET_VERSION": str(version.version),
        "MB_DATASET_FILENAME": version.filename,
        "MB_DATASET_MD5": version.md5,
        "MB_DATASET_URI": f"s3://{s.s3_data_bucket}/{key}",
        "MB_DATASET_URL": get_storage().presign_get(s.s3_data_bucket, key, expires=7 * 86_400),
    }


def build_payload(db: Session, run: Run) -> RunPayload:
    s = get_settings()
    project = db.get(Project, run.project_id)
    serverless = run.compute_type == COMPUTE_SERVERLESS
    tier = SIZE_TIERS.get(run.size, SIZE_TIERS["small"])
    env, secret_env = _common_env(project, run, serverless)
    spec = run.spec or {}
    payload = RunPayload(
        run_id=str(run.id),
        kind=run.kind,
        name=run.name,
        project=project.slug,
        image=run.image,
        command=[],
        cpu=float(tier["cpu"]),
        memory_mb=int(tier["memory_mb"]),
        size=run.size,
    )
    if not serverless and run.machine_id:
        machine = db.get(Machine, run.machine_id)
        if machine and machine.specs.get("cpu_count"):
            payload.cpu = min(payload.cpu, float(machine.specs["cpu_count"]))

    if run.kind == KIND_JOB:
        payload.command = ["mb-run"]
        env["MLFLOW_EXPERIMENT_NAME"] = f"/projects/{project.slug}/{spec.get('experiment') or run.name}"
        if run.mlflow_run_id:
            env["MLFLOW_RUN_ID"] = run.mlflow_run_id
        source = spec.get("source") or {}
        env["MB_SOURCE_TYPE"] = source.get("type", "inline")
        if source.get("type") == "git":
            env["MB_GIT_URL"] = source["git_url"]
            env["MB_GIT_REF"] = source.get("git_ref") or "main"
        elif source.get("type") == "bundle":
            env["MB_SOURCE_URL"] = get_storage().presign_get(s.s3_artifacts_bucket, source["bundle_key"])
        elif source.get("type") == "inline":
            env["MB_SOURCE_CODE"] = source.get("code", "")
        env["MB_ENTRYPOINT"] = spec.get("entrypoint") or "python main.py"
        if spec.get("requirements"):
            env["MB_EXTRA_REQUIREMENTS"] = spec["requirements"]
        if spec.get("params"):
            env["MB_PARAMS"] = json.dumps(spec["params"])
        env.update(_dataset_env(db, project, run))
        if spec.get("timeout_seconds"):
            payload.extra["timeout_seconds"] = spec["timeout_seconds"]
    elif run.kind == KIND_NOTEBOOK:
        payload.command = ["mb-notebook"]
        payload.ports = [8888]
        env["MLFLOW_EXPERIMENT_NAME"] = f"/projects/{project.slug}/notebooks"
        env["MB_NOTEBOOK_BASE_URL"] = notebook_base_url(project, run)
        env["MB_NOTEBOOK_IDLE_SECONDS"] = str(
            spec.get("idle_timeout_seconds") or s.notebook_idle_timeout_seconds
        )
        secret_env["MB_NOTEBOOK_TOKEN"] = decrypt(bytes.fromhex(spec["token_enc"]))
        if spec.get("requirements"):
            env["MB_EXTRA_REQUIREMENTS"] = spec["requirements"]
        if serverless:
            payload.extra["workspace_claim"] = f"ws-{str(run.created_by).replace('-', '')[:12]}"
        else:  # a docker volume on the machine, kept between servers of the same person
            payload.extra["workspace_volume"] = (
                f"mb-ws-{project.slug}-{str(run.created_by).replace('-', '')[:12]}"
            )
        payload.extra["base_url"] = env["MB_NOTEBOOK_BASE_URL"]
    elif run.kind == KIND_DRIFT:
        payload.command = ["mb-drift"]
        env["MB_DRIFT_DEPLOYMENT"] = spec.get("deployment", "")
    elif run.kind == KIND_SERVING:
        payload.command = ["mb-serve"]
        payload.ports = [8080]
        env.update(spec.get("env") or {})
        if spec.get("api_key_sha256"):
            env["MB_API_KEY_SHA256"] = spec["api_key_sha256"]
    elif run.kind == KIND_BUILD:
        destination = spec["destination"]
        context = f"s3://{s.s3_artifacts_bucket}/{spec['context_key']}"
        payload.command = [
            "/kaniko/executor",
            f"--context={context}",
            "--dockerfile=Dockerfile",
            f"--destination={destination}",
            "--digest-file=/dev/termination-log",
            "--snapshot-mode=redo",
            "--use-new-run",
            "--cache=true",
            f"--cache-repo={s.env_repository}-cache",
        ]
        if s.s3_endpoint_url:
            env["S3_ENDPOINT"] = s.s3_endpoint_url
            env["S3_FORCE_PATH_STYLE"] = "true"
        payload.extra["context_url"] = get_storage().presign_get(s.s3_artifacts_bucket, spec["context_key"])
        payload.extra["destination"] = destination
        secret_env.pop("MB_TOKEN", None)
    elif run.kind == KIND_TERRAFORM:
        payload.command = ["/runner/run.sh"]
        env.update(
            {
                "TF_ACTION": spec["action"],
                "TF_STATE_BUCKET": s.machines_state_bucket,
                "TF_STATE_KEY": f"machines/{spec['machine_id']}.tfstate",
                "TF_STATE_REGION": s.s3_region,
                "TF_VAR_machine_id": spec["machine_id"],
                "TF_VAR_name": spec["machine_name"],
                "TF_VAR_project": project.slug,
                "TF_VAR_region": spec["region"],
                "TF_VAR_instance_type": spec["instance_type"],
                "TF_VAR_role_arn": spec["role_arn"],
                "TF_VAR_api_url": s.machine_base_url,
                "TF_VAR_agent_image": s.agent_image_ref,
                "TF_VAR_labels": ",".join(spec.get("labels") or ["runner"]),
                "TF_VAR_serving_cidrs": json.dumps(s.platform_egress_cidrs),
            }
        )
        secret_env["TF_VAR_external_id"] = project.aws_external_id
        if spec.get("registration_token_enc"):
            secret_env["TF_VAR_registration_token"] = decrypt(bytes.fromhex(spec["registration_token_enc"]))
        # The new machine pulls the agent image before any claimed run can bring it registry credentials.
        auth = registry_auth(s.agent_image_ref)
        if auth:
            env["TF_VAR_registry"] = auth["registry"]
            env["TF_VAR_registry_username"] = auth["username"]
            secret_env["TF_VAR_registry_password"] = auth["password"]
    # user-supplied variables last, so they cannot override platform ones accidentally
    for key, value in (spec.get("env") or {}).items():
        env.setdefault(key, str(value))
    secret_env.update(_project_secrets(db, project, spec.get("secrets") or []))
    payload.env = env
    payload.secret_env = secret_env
    return payload
