"""ORM models. Importing this package registers every table on Base.metadata."""

from app.models.compute import Environment, Machine
from app.models.data import Dataset, DatasetVersion
from app.models.identity import ApiToken, Membership, Project, ProjectSecret, User
from app.models.monitoring import AlertRule, DeploymentMonitoring, DriftReport, InferenceBatch
from app.models.runs import Run, RunLog
from app.models.serving import Deployment, DeploymentRevision, ModelPromotion
from app.models.workspace import WorkspaceItem

__all__ = [
    "AlertRule",
    "ApiToken",
    "Dataset",
    "DatasetVersion",
    "Deployment",
    "DeploymentMonitoring",
    "DeploymentRevision",
    "DriftReport",
    "Environment",
    "InferenceBatch",
    "Machine",
    "Membership",
    "ModelPromotion",
    "Project",
    "ProjectSecret",
    "Run",
    "RunLog",
    "User",
    "WorkspaceItem",
]
