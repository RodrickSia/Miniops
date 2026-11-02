"""One-time startup tasks: seed the shared base environments (FR-3.1)."""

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


def run() -> None:
    if get_settings().seed_base_environments:
        seed_base_environments()
