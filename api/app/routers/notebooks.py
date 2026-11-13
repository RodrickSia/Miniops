"""FR-4: notebooks. The workspace (folders and notebooks) is stored by the platform; notebook servers are
JupyterLab instances on serverless or BYO compute, reached only through this authenticated proxy."""

import asyncio
import contextlib
import json
import secrets
import uuid
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.backends import get_serverless_backend
from app.db import get_db, session_scope
from app.deps import SESSION_COOKIE, ProjectAccess, project_access, resolve_access, user_from_token
from app.models import Run, User, WorkspaceItem
from app.models.runs import (
    ACTIVE_STATUSES,
    CANCELLED,
    COMPUTE_SERVERLESS,
    KIND_NOTEBOOK,
    QUEUED,
    RUNNING,
    TERMINAL_STATUSES,
)
from app.models.workspace import ITEM_FOLDER, ITEM_NOTEBOOK, empty_notebook
from app.routers.jobs import ComputeIn, resolve_compute, resolve_environment
from app.schemas import ORM, RunOut
from app.security import decrypt, encrypt
from app.services.runctx import notebook_base_url

router = APIRouter(prefix="/api/projects/{project}", tags=["notebooks"])

HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "cookie",
    "authorization",
}

_client: httpx.AsyncClient | None = None


def http_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0), follow_redirects=False)
    return _client


# --- workspace ----------------------------------------------------------------------------------


class ItemOut(ORM):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    type: str
    name: str
    revision: int
    attached_server_id: uuid.UUID | None
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ItemDetail(ItemOut):
    content: dict | None


class ItemIn(BaseModel):
    type: str = Field(pattern="^(folder|notebook)$")
    name: str = Field(min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None
    content: dict | None = None


class ItemPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None
    move: bool = False  # parent_id=None means "move to root" only when move is true
    content: dict | None = None
    revision: int | None = None  # the revision the client edited; a mismatch means someone else saved
    attached_server_id: uuid.UUID | None = None
    attach: bool = False


def _cell(kind: str, source: str) -> dict:
    if kind == "markdown":
        return {"cell_type": "markdown", "metadata": {}, "source": source}
    return {"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None, "source": source}


# Every new project starts with this runnable example.
QUICKSTART = {
    "cells": [
        _cell(
            "markdown",
            "# Quickstart\n\nTrain a classifier and track it in MLflow. Attach compute with **Connect** in the "
            "toolbar, then press **Shift+Enter** to run a cell, or **Run all**. Runs appear under *Experiments*, "
            "where you can register the model.",
        ),
        _cell(
            "code",
            "import mlflow\nimport pandas as pd\nfrom sklearn.datasets import load_wine\n"
            "from sklearn.ensemble import RandomForestClassifier\nfrom sklearn.metrics import accuracy_score, f1_score\n"
            "from sklearn.model_selection import train_test_split\n\n"
            "X, y = load_wine(return_X_y=True, as_frame=True)\n"
            "X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=42, stratify=y)\n"
            "X_train.describe().T.round(2).head(8)",
        ),
        _cell(
            "markdown",
            "## Train and log a run\n\nParameters, metrics and the model go to this project's MLflow.",
        ),
        _cell(
            "code",
            'with mlflow.start_run(run_name="wine-forest") as run:\n'
            '    params = {"n_estimators": 200, "max_depth": 6}\n'
            "    model = RandomForestClassifier(**params, random_state=42).fit(X_train, y_train)\n"
            "    pred = model.predict(X_test)\n"
            "    mlflow.log_params(params)\n"
            '    mlflow.log_metrics({"accuracy": accuracy_score(y_test, pred), "f1": f1_score(y_test, pred, average="macro")})\n'
            "    # tree models are stored with skops; trusting their node storage is explicit\n"
            "    mlflow.sklearn.log_model(\n"
            '        model, name="model", input_example=X_test.head(2), skops_trusted_types=["sklearn.tree._tree.Tree"]\n'
            "    )\n\n"
            'print(f"accuracy {accuracy_score(y_test, pred):.3f} · MLflow run {run.info.run_id}")',
        ),
        _cell(
            "code",
            "importances = pd.Series(model.feature_importances_, index=X.columns).nlargest(8)\n"
            'importances.sort_values().plot.barh(figsize=(6, 3.2), title="Feature importance");',
        ),
    ],
    "metadata": empty_notebook()["metadata"],
    "nbformat": 4,
    "nbformat_minor": 5,
}


def _item(db: Session, access: ProjectAccess, item_id: uuid.UUID) -> WorkspaceItem:
    item = db.get(WorkspaceItem, item_id)
    if item is None or item.project_id != access.project.id:
        raise HTTPException(404, "Workspace item not found.")
    return item


def _check_parent(
    db: Session, access: ProjectAccess, parent_id: uuid.UUID | None, moving: uuid.UUID | None = None
):
    seen = set()
    current = parent_id
    while current is not None:
        if current == moving:
            raise HTTPException(422, "A folder cannot be moved inside itself.")
        if current in seen:
            break
        seen.add(current)
        parent = _item(db, access, current)
        if parent.type != ITEM_FOLDER:
            raise HTTPException(422, "Items can only be placed in folders.")
        current = parent.parent_id


def _validate_notebook(content: dict | None) -> dict:
    if content is None:
        return empty_notebook()
    if not isinstance(content.get("cells"), list):
        raise HTTPException(422, "A notebook needs a 'cells' list (nbformat 4).")
    content.setdefault("metadata", empty_notebook()["metadata"])
    content.setdefault("nbformat", 4)
    content.setdefault("nbformat_minor", 5)
    return content


@router.get("/workspace", response_model=list[ItemOut])
def list_workspace(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    items = db.scalars(select(WorkspaceItem).where(WorkspaceItem.project_id == access.project.id)).all()
    if not items:  # a new project starts with a runnable example
        db.add(
            WorkspaceItem(
                project_id=access.project.id,
                type=ITEM_NOTEBOOK,
                name="Quickstart",
                content=QUICKSTART,
                created_by=access.user.id,
                updated_by=access.user.id,
            )
        )
        db.commit()
        items = db.scalars(select(WorkspaceItem).where(WorkspaceItem.project_id == access.project.id)).all()
    return sorted(items, key=lambda i: (i.type != ITEM_FOLDER, i.name.lower()))


@router.post("/workspace", response_model=ItemDetail, status_code=201)
def create_item(body: ItemIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    _check_parent(db, access, body.parent_id)
    item = WorkspaceItem(
        project_id=access.project.id,
        parent_id=body.parent_id,
        type=body.type,
        name=body.name.strip(),
        content=_validate_notebook(body.content) if body.type == ITEM_NOTEBOOK else None,
        created_by=access.user.id,
        updated_by=access.user.id,
    )
    db.add(item)
    db.commit()
    return item


@router.get("/workspace/{item_id}", response_model=ItemDetail)
def get_item(
    item_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    return _item(db, access, item_id)


@router.patch("/workspace/{item_id}", response_model=ItemDetail)
def update_item(
    item_id: uuid.UUID,
    body: ItemPatch,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    item = _item(db, access, item_id)
    if body.name is not None:
        item.name = body.name.strip()
    if body.move:
        _check_parent(db, access, body.parent_id, moving=item.id)
        item.parent_id = body.parent_id
    if body.attach:
        if body.attached_server_id is not None:
            server = db.get(Run, body.attached_server_id)
            if server is None or server.project_id != access.project.id or server.kind != KIND_NOTEBOOK:
                raise HTTPException(422, "That notebook server does not exist in this project.")
        item.attached_server_id = body.attached_server_id
    if body.content is not None:
        if item.type != ITEM_NOTEBOOK:
            raise HTTPException(422, "Only notebooks have content.")
        if body.revision is not None and body.revision != item.revision:
            raise HTTPException(
                409, {"message": "Someone else saved this notebook.", "revision": item.revision}
            )
        item.content = _validate_notebook(body.content)
        item.revision += 1
    item.updated_by = access.user.id
    db.commit()
    return item


@router.delete("/workspace/{item_id}", status_code=204)
def delete_item(
    item_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    db.delete(_item(db, access, item_id))
    db.commit()


@router.post("/workspace/import", response_model=ItemDetail, status_code=201)
async def import_notebook(
    file: UploadFile = File(...),
    parent_id: str | None = Form(default=None),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    raw = await file.read(20 * 1024 * 1024)
    try:
        content = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "That file is not a Jupyter notebook (.ipynb).") from exc
    parent = uuid.UUID(parent_id) if parent_id else None
    _check_parent(db, access, parent)
    for cell in content.get("cells", []):  # nbformat allows source as a list of lines
        if isinstance(cell.get("source"), list):
            cell["source"] = "".join(cell["source"])
    item = WorkspaceItem(
        project_id=access.project.id,
        parent_id=parent,
        type=ITEM_NOTEBOOK,
        name=(file.filename or "Imported").removesuffix(".ipynb"),
        content=_validate_notebook(content),
        created_by=access.user.id,
        updated_by=access.user.id,
    )
    db.add(item)
    db.commit()
    return item


@router.get("/workspace/{item_id}/export")
def export_notebook(
    item_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    item = _item(db, access, item_id)
    if item.type != ITEM_NOTEBOOK:
        raise HTTPException(422, "Only notebooks can be exported.")
    return Response(
        json.dumps(item.content, indent=1),
        media_type="application/x-ipynb+json",
        headers={"Content-Disposition": f'attachment; filename="{item.name}.ipynb"'},
    )


# --- notebook servers ---------------------------------------------------------------------------


class ServerIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    environment: str = "py311-sklearn"
    compute: ComputeIn = Field(default_factory=ComputeIn)
    requirements: str = Field(default="", max_length=20_000)
    idle_timeout_minutes: int = Field(default=60, ge=10, le=24 * 60)


class ServerOut(RunOut):
    owner: str | None = None
    environment: str | None = None


def _server_out(db: Session, run: Run) -> ServerOut:
    owner = db.get(User, run.created_by) if run.created_by else None
    out = ServerOut(**RunOut.model_validate(run).model_dump())
    out.owner = owner.username if owner else None
    out.environment = (run.spec or {}).get("environment")
    out.spec = {k: v for k, v in (run.spec or {}).items() if k != "token_enc"}
    return out


def _server(db: Session, access: ProjectAccess, server_id: uuid.UUID) -> Run:
    run = db.get(Run, server_id)
    if run is None or run.project_id != access.project.id or run.kind != KIND_NOTEBOOK:
        raise HTTPException(404, "Notebook server not found.")
    return run


@router.get("/notebook-servers", response_model=list[ServerOut])
def list_servers(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    active = db.scalars(
        select(Run)
        .where(
            Run.project_id == access.project.id,
            Run.kind == KIND_NOTEBOOK,
            Run.status.in_((QUEUED, *ACTIVE_STATUSES)),
        )
        .order_by(Run.created_at.desc())
    ).all()
    recent = db.scalars(
        select(Run)
        .where(
            Run.project_id == access.project.id, Run.kind == KIND_NOTEBOOK, Run.status.in_(TERMINAL_STATUSES)
        )
        .order_by(Run.created_at.desc())
        .limit(10)
    ).all()
    return [_server_out(db, r) for r in (*active, *recent)]


@router.post("/notebook-servers", response_model=ServerOut, status_code=201)
def start_server(
    body: ServerIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    project = access.project
    env = resolve_environment(db, project, body.environment)
    compute_type, machine_id = resolve_compute(db, project, body.compute, "notebook")
    if compute_type == COMPUTE_SERVERLESS:
        mine = db.scalar(
            select(Run).where(
                Run.project_id == project.id,
                Run.kind == KIND_NOTEBOOK,
                Run.compute_type == COMPUTE_SERVERLESS,
                Run.created_by == access.user.id,
                Run.status.in_((QUEUED, *ACTIVE_STATUSES)),
            )
        )
        if mine is not None:
            raise HTTPException(
                409, "You already have a serverless notebook server here. Attach to it or stop it first."
            )
    run = Run(
        project_id=project.id,
        kind=KIND_NOTEBOOK,
        name=body.name or f"{access.user.username}-{body.compute.size}",
        compute_type=compute_type,
        machine_id=machine_id,
        required_label="notebook",
        size=body.compute.size,
        environment_id=env.id,
        image=env.image,
        image_digest=env.image_digest,
        spec={
            "environment": env.name,
            "requirements": body.requirements,
            "idle_timeout_seconds": body.idle_timeout_minutes * 60,
            "token_enc": encrypt(secrets.token_urlsafe(32)).hex(),
        },
        created_by=access.user.id,
    )
    db.add(run)
    db.commit()
    return _server_out(db, run)


@router.get("/notebook-servers/{server_id}", response_model=ServerOut)
def get_server(
    server_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    return _server_out(db, _server(db, access, server_id))


@router.post("/notebook-servers/{server_id}/stop", response_model=ServerOut)
def stop_server(
    server_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    run = _server(db, access, server_id)
    if run.status == QUEUED:
        run.status = CANCELLED
        run.message = "Stopped before it started."
    run.cancel_requested = True
    db.commit()
    return _server_out(db, run)


# --- authenticated proxy to JupyterLab (FR-4.1) --------------------------------------------------


def _resolve_target(slug: str, server_id: uuid.UUID, token: str | None) -> tuple[str, str, str]:
    """Return (upstream base URL, Jupyter token, base path) or raise 401/404/409."""
    with session_scope() as db:
        user = user_from_token(db, token)
        if user is None:
            raise HTTPException(401, "Sign in to continue.")
        access = resolve_access(db, user, slug)
        run = _server(db, access, server_id)
        if run.status != RUNNING:
            raise HTTPException(409, f"The notebook server is {run.status}.")
        jupyter_token = decrypt(bytes.fromhex(run.spec["token_enc"]))
        if run.compute_type == COMPUTE_SERVERLESS:
            backend = get_serverless_backend()
            if backend is None or not run.backend_ref:
                raise HTTPException(409, "The notebook server is not reachable.")
            upstream = backend.notebook_upstream(run.backend_ref, slug)
        else:
            if not run.address:
                raise HTTPException(409, "The machine has not reported the notebook's address yet.")
            upstream = f"http://{run.address}"
        return upstream, jupyter_token, notebook_base_url(access.project, run)


def _request_token(request_headers, cookies, query) -> str | None:
    header = request_headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return cookies.get(SESSION_COOKIE) or query.get("mb_token")


@router.api_route(
    "/notebook-servers/{server_id}/proxy/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    include_in_schema=False,
)
async def proxy_http(project: str, server_id: uuid.UUID, path: str, request: Request):
    token = _request_token(request.headers, request.cookies, request.query_params)
    upstream, jupyter_token, base = await asyncio.to_thread(_resolve_target, project, server_id, token)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
    headers["Authorization"] = f"token {jupyter_token}"
    params = [(k, v) for k, v in request.query_params.multi_items() if k != "mb_token"]
    upstream_request = http_client().build_request(
        request.method, f"{upstream}{base}{path}", params=params, headers=headers, content=request.stream()
    )
    try:
        resp = await http_client().send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"The notebook server did not answer: {exc}") from exc
    out_headers = [(k, v) for k, v in resp.headers.multi_items() if k.lower() not in HOP_HEADERS - {"cookie"}]
    return StreamingResponse(
        resp.aiter_raw(),
        status_code=resp.status_code,
        headers=dict(out_headers),
        background=BackgroundTask(resp.aclose),
    )


@router.websocket("/notebook-servers/{server_id}/proxy/{path:path}")
async def proxy_websocket(websocket: WebSocket, project: str, server_id: uuid.UUID, path: str):
    from websockets.asyncio.client import connect

    token = _request_token(websocket.headers, websocket.cookies, websocket.query_params)
    try:
        upstream, jupyter_token, base = await asyncio.to_thread(_resolve_target, project, server_id, token)
    except HTTPException as exc:
        await websocket.close(code=4000 + exc.status_code, reason=str(exc.detail)[:120])
        return
    query = "&".join(f"{k}={v}" for k, v in websocket.query_params.multi_items() if k != "mb_token")
    url = f"{upstream.replace('http://', 'ws://', 1)}{base}{path}" + (f"?{query}" if query else "")
    requested = websocket.scope.get("subprotocols") or None
    try:
        async with connect(
            url,
            additional_headers={"Authorization": f"token {jupyter_token}"},
            subprotocols=requested,
            max_size=None,
            open_timeout=10,
        ) as remote:
            await websocket.accept(subprotocol=remote.subprotocol)

            async def client_to_remote():
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("text") is not None:
                        await remote.send(message["text"])
                    elif message.get("bytes") is not None:
                        await remote.send(message["bytes"])

            async def remote_to_client():
                async for message in remote:
                    if isinstance(message, str):
                        await websocket.send_text(message)
                    else:
                        await websocket.send_bytes(message)

            tasks = [asyncio.create_task(client_to_remote()), asyncio.create_task(remote_to_client())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
    except Exception:
        pass
    finally:
        with contextlib.suppress(RuntimeError):
            await websocket.close()
