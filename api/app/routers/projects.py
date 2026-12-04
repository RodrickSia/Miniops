"""FR-1.2: one organization, several projects; per-project admin and member roles."""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import ProjectAccess, get_current_user, project_access, project_admin
from app.models import Membership, Project, User
from app.models.identity import ROLE_ADMIN, ROLES
from app.schemas import ProjectOut, ProjectWithRole, UserOut

router = APIRouter(prefix="/api/projects", tags=["projects"])

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if slug and not slug[0].isalpha():
        slug = "p-" + slug
    return slug[:32].rstrip("-")


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str | None = None
    description: str = ""


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = None
    max_concurrent_runs: int | None = Field(default=None, ge=1, le=100)
    max_cpu_hours_per_day: float | None = Field(default=None, ge=1, le=10_000)
    gate_metric: str | None = Field(default=None, min_length=1, max_length=100)
    gate_threshold: float | None = None
    gate_direction: str | None = Field(default=None, pattern="^(max|min)$")
    aws_role_arn: str | None = Field(default=None, pattern=r"^(arn:aws:iam::\d{12}:role/[\w+=,.@/-]+)?$")


class MemberIn(BaseModel):
    username: str
    role: str = "member"


class MemberOut(BaseModel):
    user: UserOut
    role: str


@router.get("", response_model=list[ProjectWithRole])
def list_projects(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Project, Membership.role)
        .outerjoin(Membership, (Membership.project_id == Project.id) & (Membership.user_id == user.id))
        .order_by(Project.name)
    ).all()
    out = []
    for project, role in rows:
        if role is None and not user.is_org_admin:
            continue
        out.append(
            ProjectWithRole(**ProjectOut.model_validate(project).model_dump(), role=role or ROLE_ADMIN)
        )
    return out


@router.post("", response_model=ProjectWithRole, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = get_settings()
    slug = (body.slug or slugify(body.name)).lower()
    if not SLUG_RE.match(slug):
        raise HTTPException(422, "The project ID must be 3-32 lowercase letters, digits or dashes.")
    if db.scalar(select(Project).where(Project.slug == slug)):
        raise HTTPException(409, f"A project with the ID '{slug}' already exists.")
    project = Project(
        slug=slug,
        name=body.name,
        description=body.description,
        created_by=user.id,
        max_concurrent_runs=settings.default_max_concurrent_runs,
        max_cpu_hours_per_day=settings.default_max_cpu_hours_per_day,
    )
    db.add(project)
    db.flush()
    db.add(Membership(project_id=project.id, user_id=user.id, role=ROLE_ADMIN))
    db.commit()
    return ProjectWithRole(**ProjectOut.model_validate(project).model_dump(), role=ROLE_ADMIN)


@router.get("/{project}", response_model=ProjectWithRole)
def get_project(access: ProjectAccess = Depends(project_access)):
    return ProjectWithRole(**ProjectOut.model_validate(access.project).model_dump(), role=access.role)


@router.patch("/{project}", response_model=ProjectWithRole)
def update_project(
    body: ProjectPatch, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    project = access.project
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "aws_role_arn" and value == "":
            value = None
        setattr(project, field, value)
    db.commit()
    return ProjectWithRole(**ProjectOut.model_validate(project).model_dump(), role=access.role)


@router.delete("/{project}", status_code=204)
def delete_project(access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)):
    # The scheduler removes the project's Kubernetes namespace once the row is gone.
    db.delete(access.project)
    db.commit()


# --- members ----------------------------------------------------------------------------------


@router.get("/{project}/members", response_model=list[MemberOut])
def list_members(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Membership).where(Membership.project_id == access.project.id).order_by(Membership.created_at)
    ).all()
    return [MemberOut(user=UserOut.model_validate(m.user), role=m.role) for m in rows]


@router.post("/{project}/members", response_model=MemberOut, status_code=201)
def add_member(body: MemberIn, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise HTTPException(422, "Role must be 'admin' or 'member'.")
    user = db.scalar(select(User).where(User.username == body.username.strip().lower()))
    if user is None:
        raise HTTPException(404, f"No user is called '{body.username}'.")
    membership = db.get(Membership, (access.project.id, user.id))
    if membership is None:
        membership = Membership(project_id=access.project.id, user_id=user.id, role=body.role)
        db.add(membership)
    else:
        membership.role = body.role
    db.commit()
    return MemberOut(user=UserOut.model_validate(user), role=membership.role)


@router.delete("/{project}/members/{user_id}", status_code=204)
def remove_member(
    user_id: uuid.UUID, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    membership = db.get(Membership, (access.project.id, user_id))
    if membership is None:
        raise HTTPException(404, "That user is not a member of this project.")
    admins = db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.project_id == access.project.id, Membership.role == ROLE_ADMIN)
    )
    if membership.role == ROLE_ADMIN and admins <= 1:
        raise HTTPException(409, "A project needs at least one admin. Make someone else an admin first.")
    db.delete(membership)
    db.commit()


# --- AWS access for BYO EC2 (FR-2.5) ----------------------------------------------------------


class AwsAccessOut(BaseModel):
    role_arn: str | None
    external_id: str
    platform_account_id: str
    cloudformation_template: str


CFN_TEMPLATE = """AWSTemplateFormatVersion: "2010-09-09"
Description: Lets MiniBricks create runner EC2 instances in this account.
Resources:
  MiniBricksAccessRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: MiniBricksAccess-{slug}
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal: {{ AWS: "arn:aws:iam::{account}:root" }}
            Action: sts:AssumeRole
            Condition:
              StringEquals: {{ sts:ExternalId: "{external_id}" }}
      Policies:
        - PolicyName: minibricks-ec2-runner
          PolicyDocument:
            Version: "2012-10-17"
            Statement:
              - Effect: Allow
                Action:
                  - ec2:RunInstances
                  - ec2:TerminateInstances
                  - ec2:StartInstances
                  - ec2:StopInstances
                  - ec2:CreateTags
                  - ec2:Describe*
                  - ec2:CreateSecurityGroup
                  - ec2:DeleteSecurityGroup
                  - ec2:AuthorizeSecurityGroupEgress
                  - ec2:AuthorizeSecurityGroupIngress
                  - ec2:RevokeSecurityGroupEgress
                  - ec2:RevokeSecurityGroupIngress
                  - ec2:ModifyInstanceMetadataOptions
                Resource: "*"
              - Effect: Allow
                Action: ssm:GetParameter
                Resource: "arn:aws:ssm:*::parameter/aws/service/ami-amazon-linux-latest/*"
Outputs:
  RoleArn:
    Value: !GetAtt MiniBricksAccessRole.Arn
"""


@router.get("/{project}/aws", response_model=AwsAccessOut)
def aws_access(access: ProjectAccess = Depends(project_access)):
    settings = get_settings()
    account = settings.platform_aws_account_id or "<platform-account-id>"
    project = access.project
    return AwsAccessOut(
        role_arn=project.aws_role_arn,
        external_id=project.aws_external_id,
        platform_account_id=account,
        cloudformation_template=CFN_TEMPLATE.format(
            slug=project.slug, account=account, external_id=project.aws_external_id
        ),
    )
