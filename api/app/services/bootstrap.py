"""Startup tasks: seed the shared base environments (FR-3.1) and, in local development, create buckets."""

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.db import session_scope
from app.models import Environment

log = logging.getLogger(__name__)

BASE_ENVIRONMENTS = {
    "py311-sklearn": "Python 3.11 with scikit-learn, XGBoost, LightGBM, pandas, MLflow, DVC and JupyterLab",
    "py311-torch-cpu": "Python 3.11 with PyTorch (CPU), ONNX Runtime, pandas, MLflow, DVC and JupyterLab",
}


def seed_base_environments() -> None:
    settings = get_settings()
    with session_scope() as db:
        for name, description in BASE_ENVIRONMENTS.items():
            image = settings.image(name)
            env = db.scalar(
                select(Environment).where(Environment.project_id.is_(None), Environment.name == name)
            )
            if env is None:
                db.add(
                    Environment(name=name, kind="base", description=description, image=image, status="ready")
                )
            elif env.image != image:
                env.image = image  # image tag moves with each platform release
        try:
            db.commit()
        except IntegrityError:  # another replica seeded at the same moment
            db.rollback()


def ensure_buckets() -> None:
    """Local development only: the S3 stand-in starts empty. On AWS, Terraform owns the buckets."""
    from app.services.storage import get_storage

    settings = get_settings()
    storage = get_storage()
    for bucket in dict.fromkeys([settings.s3_artifacts_bucket, settings.s3_data_bucket]):
        try:
            storage.client.head_bucket(Bucket=bucket)
        except storage.client.exceptions.ClientError:
            log.info("creating bucket %s", bucket)
            try:
                storage.client.create_bucket(Bucket=bucket)
            except storage.client.exceptions.ClientError as exc:  # another replica won the race
                if "BucketAlready" not in str(exc):
                    raise


def run() -> None:
    settings = get_settings()
    if settings.seed_base_environments:
        seed_base_environments()
    if settings.s3_create_buckets and settings.s3_endpoint_url:
        ensure_buckets()
