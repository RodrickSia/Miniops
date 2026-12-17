"""Model serving (FR-8): MLflow pyfunc containers on serverless Deployments or on BYO `serving` machines."""

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.backends.base import RunPayload
from app.config import SIZE_TIERS, get_settings
from app.models import Deployment, Project, Run
from app.models.runs import (
    CANCELLED,
    COMPUTE_MACHINE,
    COMPUTE_SERVERLESS,
    FAILED,
    KIND_SERVING,
    QUEUED,
    RUNNING,
)
from app.models.serving import DEPLOY_DEPLOYING, DEPLOY_FAILED, DEPLOY_PENDING, DEPLOY_READY
from app.security import create_deployment_token
from app.services import tracing
from app.services.mlflow_svc import model_full_name

log = logging.getLogger(__name__)


def root_path(project: Project, dep: Deployment) -> str:
    return f"/serving/{project.slug}/{dep.name}"


def monitoring_env(dep: Deployment) -> dict[str, str]:
    """Inference logging options (FR-9.2). Read on every rollout, so a change applies with the next one."""
    from app.models import DeploymentMonitoring

    session = object_session(dep)
    opts = session.get(DeploymentMonitoring, dep.id) if session is not None else None
    rate = 1.0 if opts is None else opts.sample_rate
    pii = [] if opts is None else list(opts.pii_fields or [])
    return {"MB_LOG_SAMPLE_RATE": str(rate), "MB_PII_FIELDS": json.dumps(pii)}


def serving_env(project: Project, dep: Deployment, serverless: bool) -> dict[str, str]:
    s = get_settings()
    env = {
        "MB_PROJECT": project.slug,
        "MB_DEPLOYMENT": dep.name,
        "MB_MODEL_NAME": dep.model_name,
        "MB_MODEL_VERSION": dep.model_version,
        "MB_MODEL_URI": f"models:/{model_full_name(project.slug, dep.model_name)}/{dep.model_version}",
        "MB_ROOT_PATH": root_path(project, dep),
        "MB_API_KEY_SHA256": dep.api_key_hash,
        "MB_REVISION": str(dep.current_revision),
        "MB_API_URL": s.internal_url if serverless else s.machine_base_url,
        **monitoring_env(dep),
    }
    if serverless:
        env["MLFLOW_TRACKING_URI"] = s.runner_mlflow_uri
        if s.runner_s3_access_key_id and s.s3_endpoint_url:
            env["MLFLOW_S3_ENDPOINT_URL"] = s.s3_endpoint_url
        env.update(
            tracing.runner_env(
                "minibricks-serving",
                f"{s.namespace_prefix}{project.slug}",
                **{
                    "mb.project": project.slug,
                    "mb.deployment": dep.name,
                    "mb.model": f"{dep.model_name}:{dep.model_version}",
                },
            )
        )
    return env


def serverless_payload(project: Project, dep: Deployment) -> RunPayload:
    s = get_settings()
    tier = SIZE_TIERS.get(dep.size, SIZE_TIERS["small"])
    secret_env: dict[str, str] = {"MB_TOKEN": create_deployment_token(dep.id, project.id)}
    if s.runner_s3_access_key_id:
        secret_env["AWS_ACCESS_KEY_ID"] = s.runner_s3_access_key_id
        secret_env["AWS_SECRET_ACCESS_KEY"] = s.runner_s3_secret_access_key
    return RunPayload(
        run_id=str(dep.id),
        kind=KIND_SERVING,
        name=dep.name,
        project=project.slug,
        image=dep.image,
        command=["mb-serve"],
        env=serving_env(project, dep, serverless=True),
        secret_env=secret_env,
        cpu=float(tier["cpu"]),
        memory_mb=int(tier["memory_mb"]),
        size=dep.size,
        ports=[8080],
    )


def latest_serving_run(db: Session, project: Project, dep: Deployment, statuses=(RUNNING,)) -> Run | None:
    return db.scalar(
        select(Run)
        .where(
            Run.project_id == project.id,
            Run.kind == KIND_SERVING,
            Run.name == f"serve-{dep.name}",
            Run.status.in_(statuses),
        )
        .order_by(Run.created_at.desc())
        .limit(1)
    )


def reconcile_deployment(db: Session, backend, dep: Deployment) -> None:
    project = db.get(Project, dep.project_id)
    if dep.compute_type == COMPUTE_SERVERLESS:
        _reconcile_serverless(db, backend, project, dep)
    else:
        _reconcile_machine(db, project, dep)


def _reconcile_serverless(db: Session, backend, project: Project, dep: Deployment) -> None:
    if backend is None:
        dep.status = DEPLOY_FAILED
        dep.message = "Serverless compute is not available in this installation. Deploy to a serving machine."
        return
    if dep.status == DEPLOY_PENDING:
        backend.apply_deployment(
            project.slug, dep.name, serverless_payload(project, dep), dep.replicas, dep.current_revision
        )
        dep.status = DEPLOY_DEPLOYING
        dep.message = None
        return
    st = backend.deployment_status(project.slug, dep.name)
    if st.phase == "ready":
        dep.status = DEPLOY_READY
        dep.message = None
    elif st.phase == "failed":
        dep.status = DEPLOY_FAILED
        dep.message = st.message or "The rollout did not finish in time."
    elif st.phase == "missing":
        dep.status = DEPLOY_PENDING  # someone deleted it: re-create from the current revision
    elif dep.status == DEPLOY_READY and st.ready_replicas > 0:
        pass  # still serving while pods restart or scale
    else:
        dep.status = DEPLOY_DEPLOYING
        dep.message = st.message


def _reconcile_machine(db: Session, project: Project, dep: Deployment) -> None:
    if dep.status == DEPLOY_PENDING:
        previous = latest_serving_run(db, project, dep, statuses=(QUEUED, "scheduled", RUNNING))
        run = Run(
            project_id=project.id,
            kind=KIND_SERVING,
            name=f"serve-{dep.name}",
            compute_type=COMPUTE_MACHINE,
            machine_id=dep.machine_id,
            required_label="serving",
            size=dep.size,
            image=dep.image,
            created_by=dep.created_by,
            spec={
                "deployment_id": str(dep.id),
                "revision": dep.current_revision,
                "env": serving_env(project, dep, serverless=False),
                "api_key_sha256": dep.api_key_hash,
                "replaces_run_id": str(previous.id) if previous else None,
            },
        )
        db.add(run)
        db.flush()
        dep.run_id = run.id
        dep.status = DEPLOY_DEPLOYING
        dep.message = "Waiting for the serving machine to start the new revision."
        return
    run = db.get(Run, dep.run_id) if dep.run_id else None
    if run is None:
        dep.status = DEPLOY_PENDING
        return
    if run.status == RUNNING:
        if dep.status != DEPLOY_READY:
            dep.status = DEPLOY_READY
            dep.message = None
            replaced = (run.spec or {}).get("replaces_run_id")
            if replaced:  # blue/green on the machine: stop the old container once the new one is healthy
                old = db.get(Run, replaced)
                if old is not None and old.status not in (FAILED, CANCELLED, "succeeded"):
                    old.cancel_requested = True
    elif run.status in (FAILED, CANCELLED, "succeeded"):
        dep.status = DEPLOY_FAILED
        dep.message = run.message or "The serving container stopped."
    else:
        dep.status = DEPLOY_DEPLOYING
        dep.message = run.message


def upstream_for(db: Session, project: Project, dep: Deployment) -> str | None:
    if dep.compute_type == COMPUTE_SERVERLESS:
        from app.backends import get_serverless_backend

        backend = get_serverless_backend()
        return backend.deployment_upstream(project.slug, dep.name) if backend else None
    run = latest_serving_run(db, project, dep)
    if run is None or not run.address:
        return None
    return f"http://{run.address}"
