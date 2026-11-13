"""FR-7: dataset catalog. Uploads are stored in the project's DVC remote layout, so `dvc pull` works."""

import csv
import hashlib
import json
import re
import tempfile
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import ProjectAccess, project_access, project_admin
from app.models import Dataset, DatasetVersion, Run
from app.schemas import ORM, RunOut
from app.services.lineage import project_lineage
from app.services.storage import get_storage

router = APIRouter(prefix="/api/projects/{project}", tags=["datasets"])

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,62}[a-z0-9]$")
MAX_UPLOAD_BYTES = 5 * 1024**3
CHUNK = 1024 * 1024
TABULAR = (".csv", ".tsv", ".txt", ".jsonl")


class VersionOut(ORM):
    id: uuid.UUID
    version: int
    filename: str
    md5: str
    size_bytes: int
    s3_uri: str
    schema_info: dict
    message: str
    source_run_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: datetime


class DatasetOut(ORM):
    id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    latest: VersionOut | None = None
    version_count: int = 0


class DatasetDetail(DatasetOut):
    versions: list[VersionOut]


def dvc_file(filename: str, md5: str, size: int) -> str:
    return f"outs:\n- md5: {md5}\n  size: {size}\n  hash: md5\n  path: {filename}\n"


def sniff_schema(head: bytes, filename: str) -> dict:
    """Column names and types from the first megabyte of a CSV/TSV/JSONL file (for the catalog view)."""
    text = head.decode("utf-8", errors="replace")
    if filename.endswith(".jsonl"):
        first = next((line for line in text.splitlines() if line.strip()), "")
        try:
            row = json.loads(first)
            return {
                "format": "jsonl",
                "columns": [{"name": k, "type": type(v).__name__} for k, v in row.items()],
            }
        except (json.JSONDecodeError, AttributeError):
            return {"format": "jsonl"}
    delimiter = "\t" if filename.endswith(".tsv") else ","
    lines = text.splitlines()[:200]
    if len(lines) < 1:
        return {}
    if not head.endswith(b"\n") and len(lines) > 1:
        lines = lines[:-1]  # last line may be cut off
    reader = list(csv.reader(lines, delimiter=delimiter))
    header, rows = reader[0], reader[1:]

    def kind(values: list[str]) -> str:
        values = [v for v in values if v != ""]
        if not values:
            return "string"
        try:
            for v in values:
                int(v)
            return "integer"
        except ValueError:
            pass
        try:
            for v in values:
                float(v)
            return "float"
        except ValueError:
            return "string"

    columns = [
        {"name": name, "type": kind([r[i] for r in rows if i < len(r)])} for i, name in enumerate(header)
    ]
    return {"format": "tsv" if delimiter == "\t" else "csv", "columns": columns}


def _dataset(db: Session, access: ProjectAccess, name: str) -> Dataset:
    ds = db.scalar(select(Dataset).where(Dataset.project_id == access.project.id, Dataset.name == name))
    if ds is None:
        raise HTTPException(404, f"No dataset is called '{name}'.")
    return ds


def _version(db: Session, ds: Dataset, version: int) -> DatasetVersion:
    v = db.scalar(
        select(DatasetVersion).where(DatasetVersion.dataset_id == ds.id, DatasetVersion.version == version)
    )
    if v is None:
        raise HTTPException(404, f"Dataset '{ds.name}' has no version {version}.")
    return v


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    datasets = db.scalars(
        select(Dataset).where(Dataset.project_id == access.project.id).order_by(Dataset.name)
    ).all()
    out = []
    for ds in datasets:
        latest = db.scalar(
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id == ds.id)
            .order_by(DatasetVersion.version.desc())
            .limit(1)
        )
        count = db.scalar(select(func.count()).where(DatasetVersion.dataset_id == ds.id))
        item = DatasetOut.model_validate(ds)
        item.latest = VersionOut.model_validate(latest) if latest else None
        item.version_count = count
        out.append(item)
    return out


@router.post("/datasets", response_model=VersionOut, status_code=201)
def upload_dataset(
    file: UploadFile = File(...),
    name: str = Form(...),
    description: str = Form(default=""),
    message: str = Form(default=""),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    """Upload a file as a new dataset version (FR-7.3). Identical content does not create a new version."""
    s = get_settings()
    storage = get_storage()
    project = access.project
    if not NAME_RE.match(name):
        raise HTTPException(422, "Dataset names are 3-64 lowercase letters, digits, dashes or underscores.")
    filename = (file.filename or "data").rsplit("/", 1)[-1]
    md5 = hashlib.md5(usedforsecurity=False)
    size = 0
    with tempfile.SpooledTemporaryFile(max_size=64 * CHUNK) as tmp:
        while chunk := file.file.read(CHUNK):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "Uploads are limited to 5 GB.")
            md5.update(chunk)
            tmp.write(chunk)
        if size == 0:
            raise HTTPException(422, "The file is empty.")
        digest = md5.hexdigest()
        dataset = db.scalar(select(Dataset).where(Dataset.project_id == project.id, Dataset.name == name))
        if dataset is None:
            dataset = Dataset(
                project_id=project.id, name=name, description=description, created_by=access.user.id
            )
            db.add(dataset)
            db.flush()
        elif description:
            dataset.description = description
        latest = db.scalar(
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id == dataset.id)
            .order_by(DatasetVersion.version.desc())
            .limit(1)
            .with_for_update()
        )
        if latest is not None and latest.md5 == digest:
            db.commit()
            return latest
        tmp.seek(0)
        schema = sniff_schema(tmp.read(CHUNK), filename.lower()) if filename.lower().endswith(TABULAR) else {}
        key = storage.dvc_key(project.slug, digest)
        if not storage.exists(s.s3_data_bucket, key):  # s3transfer closes the file when it is done
            tmp.seek(0)
            storage.upload_fileobj(s.s3_data_bucket, key, tmp)
    version = DatasetVersion(
        dataset_id=dataset.id,
        version=(latest.version + 1) if latest else 1,
        filename=filename,
        md5=digest,
        size_bytes=size,
        s3_uri=f"s3://{s.s3_data_bucket}/{key}",
        dvc_file=dvc_file(filename, digest, size),
        schema_info=schema,
        message=message,
        created_by=access.user.id,
    )
    db.add(version)
    db.commit()
    return version


@router.get("/datasets/{name}", response_model=DatasetDetail)
def get_dataset(name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    ds = _dataset(db, access, name)
    versions = db.scalars(
        select(DatasetVersion)
        .where(DatasetVersion.dataset_id == ds.id)
        .order_by(DatasetVersion.version.desc())
    ).all()
    detail = DatasetDetail(
        **DatasetOut.model_validate(ds).model_dump(exclude={"latest", "version_count"}),
        versions=[VersionOut.model_validate(v) for v in versions],
    )
    detail.latest = detail.versions[0] if detail.versions else None
    detail.version_count = len(versions)
    return detail


@router.delete("/datasets/{name}", status_code=204)
def delete_dataset(name: str, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)):
    ds = _dataset(db, access, name)
    db.delete(ds)  # objects stay in S3: DVC caches are content-addressed and may be shared
    db.commit()


@router.get("/datasets/{name}/versions/{version}")
def get_version(
    name: str, version: int, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    ds = _dataset(db, access, name)
    v = _version(db, ds, version)
    runs = db.scalars(
        select(Run).where(Run.dataset_version_id == v.id).order_by(Run.created_at.desc()).limit(50)
    ).all()
    return {
        "dataset": DatasetOut.model_validate(ds).model_dump(mode="json", exclude={"latest", "version_count"}),
        "version": VersionOut.model_validate(v).model_dump(mode="json"),
        "dvc_file": v.dvc_file,
        "dvc_remote": get_storage().dvc_remote(access.project.slug),
        "runs": [RunOut.model_validate(r).model_dump(mode="json") for r in runs],
    }


@router.get("/datasets/{name}/versions/{version}/preview")
def preview(
    name: str,
    version: int,
    rows: int = 50,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    s = get_settings()
    ds = _dataset(db, access, name)
    v = _version(db, ds, version)
    if not v.filename.lower().endswith((".csv", ".tsv", ".txt")):
        return {"columns": [], "rows": [], "supported": False}
    head = get_storage().read_head(s.s3_data_bucket, get_storage().dvc_key(access.project.slug, v.md5))
    lines = head.decode("utf-8", errors="replace").splitlines()
    if not head.endswith(b"\n") and len(lines) > 1:
        lines = lines[:-1]
    reader = list(csv.reader(lines[: rows + 1], delimiter="\t" if v.filename.endswith(".tsv") else ","))
    return {"columns": reader[0] if reader else [], "rows": reader[1:], "supported": True}


@router.get("/datasets/{name}/versions/{version}/download")
def download(
    name: str, version: int, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    s = get_settings()
    ds = _dataset(db, access, name)
    v = _version(db, ds, version)
    key = get_storage().dvc_key(access.project.slug, v.md5)
    url = get_storage().presign_get(s.s3_data_bucket, key, expires=3600, filename=v.filename, public=True)
    return {"url": url}


@router.get("/datasets/{name}/versions/{version}/dvc", response_class=PlainTextResponse)
def dvc_pointer(
    name: str, version: int, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    ds = _dataset(db, access, name)
    return _version(db, ds, version).dvc_file


@router.get("/lineage")
def lineage(
    dataset: str | None = None,
    version: int | None = None,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    """Data version -> run -> model version -> deployment (FR-7.2)."""
    focus = None
    if dataset:
        ds = _dataset(db, access, dataset)
        focus = _version(db, ds, version).id if version else None
        if focus is None:
            latest = db.scalar(
                select(DatasetVersion)
                .where(DatasetVersion.dataset_id == ds.id)
                .order_by(DatasetVersion.version.desc())
            )
            focus = latest.id if latest else None
    return project_lineage(db, access.project, focus_dataset_version=focus)
