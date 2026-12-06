"""mb: the MiniBricks command line. Used by people at a terminal and by CI pipelines (spec 3.7)."""

import io
import json
import os
import re
import socket
import sys
import tarfile
import time
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from mb import __version__
from mb.client import Client, CliError, error_message, load_config, save_config

app = typer.Typer(help="MiniBricks command line.", no_args_is_help=True, pretty_exceptions_enable=False)
project_app = typer.Typer(help="Projects.", no_args_is_help=True)
job_app = typer.Typer(help="Submit and follow jobs.", no_args_is_help=True)
dataset_app = typer.Typer(help="Versioned datasets.", no_args_is_help=True)
model_app = typer.Typer(help="Registered models and promotion.", no_args_is_help=True)
deploy_app = typer.Typer(help="Model serving endpoints.", no_args_is_help=True)
app.add_typer(project_app, name="project")
app.add_typer(job_app, name="job")
app.add_typer(dataset_app, name="dataset")
app.add_typer(model_app, name="model")
app.add_typer(deploy_app, name="deploy")

out = Console()
err = Console(stderr=True)
ProjectOpt = typer.Option(None, "--project", "-p", envvar="MINIBRICKS_PROJECT", help="Project slug.")
EXCLUDE = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "mlruns",
    ".dvc",
    ".mypy_cache",
    ".pytest_cache",
}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TERMINAL = {"succeeded", "failed", "cancelled"}


def fail(message: str, code: int = 1):
    err.print(f"[red]error:[/red] {message}")
    raise typer.Exit(code)


def need_project(project: str | None) -> str:
    if not project:
        fail("Pass --project or set MINIBRICKS_PROJECT.")
    return project


def emit(data, as_json: bool) -> bool:
    if as_json:
        out.print_json(json.dumps(data, default=str))
    return as_json


# --- auth ---------------------------------------------------------------------------------------


@app.command()
def login(
    url: str = typer.Argument(..., help="Platform URL, e.g. https://minibricks.example.com"),
    token: str | None = typer.Option(None, help="Use an existing API token (mbt_...) instead of a password."),
    username: str | None = typer.Option(None, "--username", "-u"),
):
    """Sign in and store an API token in ~/.config/minibricks."""
    url = url.rstrip("/")
    if not token:
        username = username or typer.prompt("Username")
        password = typer.prompt("Password", hide_input=True)
        client = Client(url=url, token=None)
        session = client.post("/api/auth/login", json={"username": username, "password": password})
        client = Client(url=url, token=session["token"])
        created = client.post("/api/tokens", json={"name": f"mb cli on {socket.gethostname()}"})
        token = created["token"]
    me = Client(url=url, token=token).get("/api/auth/me")
    save_config({"url": url, "token": token})
    out.print(f"Logged in to {url} as [bold]{me['username']}[/bold].")


@app.command()
def whoami():
    """Show the signed-in user and their projects."""
    me = Client().get("/api/auth/me")
    out.print(f"{me['username']} on {load_config().get('url')}")
    for p in me.get("projects", []):
        out.print(f"  {p['slug']:<24} {p['role']}")


@app.command()
def version():
    out.print(f"mb {__version__}")


# --- projects -----------------------------------------------------------------------------------


@project_app.command("list")
def project_list(as_json: bool = typer.Option(False, "--json")):
    projects = Client().get("/api/projects")
    if emit(projects, as_json):
        return
    table = Table("Slug", "Name", "Role")
    for p in projects:
        table.add_row(p["slug"], p["name"], p.get("role", ""))
    out.print(table)


@project_app.command("create")
def project_create(name: str, description: str = ""):
    project = Client().post("/api/projects", json={"name": name, "description": description})
    out.print(f"Created project [bold]{project['slug']}[/bold].")


# --- jobs ---------------------------------------------------------------------------------------


def _bundle(path: Path) -> tuple[str, bytes]:
    """A .py file is uploaded as is; a directory becomes a .tar.gz without VCS and cache folders."""
    if path.is_file():
        return path.name, path.read_bytes()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDE)
            for name in sorted(files):
                full = Path(root) / name
                tar.add(full, arcname=str(full.relative_to(path)))
    return f"{path.name or 'source'}.tar.gz", buf.getvalue()


def _default_entrypoint(path: Path) -> str:
    if path.is_file():
        return f"python {path.name}"
    for candidate in ("train.py", "main.py"):
        if (path / candidate).exists():
            return f"python {candidate}"
    return "python main.py"


def _machine_id(client: Client, project: str, name: str) -> str:
    for machine in client.get(f"/api/projects/{project}/machines"):
        if machine["name"] == name or machine["id"] == name:
            return machine["id"]
    fail(f"No machine called '{name}' in project {project}.")


def _parse_params(params: list[str]) -> dict:
    parsed = {}
    for item in params:
        key, sep, value = item.partition("=")
        if not sep:
            fail(f"--param must look like key=value, got '{item}'.")
        try:
            parsed[key] = json.loads(value)
        except ValueError:
            parsed[key] = value
    return parsed


@job_app.command("submit")
def job_submit(
    source: Path | None = typer.Argument(None, help="A .py file or a project folder to upload."),
    project: str | None = ProjectOpt,
    name: str | None = typer.Option(None, help="Job name (also the MLflow experiment by default)."),
    entrypoint: str | None = typer.Option(None, help="Command to run, e.g. 'python train.py --epochs 5'."),
    git: str | None = typer.Option(None, help="Run from a Git repository instead of uploading."),
    ref: str = typer.Option("main", help="Git branch, tag or commit."),
    environment: str = typer.Option("py311-sklearn", "--env", help="Environment name."),
    size: str = typer.Option("small", help="small | medium | large"),
    machine: str | None = typer.Option(None, help="Run on this BYO machine instead of serverless."),
    dataset: str | None = typer.Option(None, help="Dataset to attach, as name or name:version."),
    param: list[str] = typer.Option([], "--param", help="Parameter key=value (repeatable)."),
    secret: list[str] = typer.Option([], "--secret", help="Project secret to inject (repeatable)."),
    requirements: Path | None = typer.Option(None, help="Extra pip requirements file."),
    experiment: str | None = typer.Option(None),
    timeout: int | None = typer.Option(None, help="Time limit in seconds."),
    wait: bool = typer.Option(False, "--wait", help="Stream logs and exit with the job's result."),
    as_json: bool = typer.Option(False, "--json"),
):
    """Submit a training job."""
    project = need_project(project)
    client = Client()
    if git:
        src = {"type": "git", "git_url": git, "git_ref": ref}
        default_entry = "python train.py"
    else:
        path = (source or Path(".")).resolve()
        if not path.exists():
            fail(f"{path} does not exist.")
        filename, data = _bundle(path)
        uploaded = client.post(f"/api/projects/{project}/sources", files={"file": (filename, data)})
        src = {"type": "bundle", "bundle_key": uploaded["bundle_key"]}
        default_entry = _default_entrypoint(path)
    body = {
        "name": name or (source.stem if source else Path.cwd().name),
        "source": src,
        "entrypoint": entrypoint or default_entry,
        "environment": environment,
        "compute": {"type": "machine", "machine_id": _machine_id(client, project, machine), "size": size}
        if machine
        else {"type": "serverless", "size": size},
        "params": _parse_params(param),
        "secrets": secret,
        "requirements": requirements.read_text() if requirements else "",
        "experiment": experiment,
        "timeout_seconds": timeout,
    }
    if dataset:
        ds_name, _, ds_version = dataset.partition(":")
        body["dataset"] = {"name": ds_name, "version": int(ds_version) if ds_version else None}
    run = client.post(f"/api/projects/{project}/jobs", json=body)
    if not emit(run, as_json and not wait):
        err.print(f"Submitted job [bold]{run['name']}[/bold] as run {run['id']}")
    if wait:
        _follow(client, project, run["id"])
        raise typer.Exit(_wait(client, project, run["id"], quiet=as_json, as_json=as_json))


def _follow(client: Client, project: str, run_id: str) -> None:
    for event, data in client.stream_events(f"/api/projects/{project}/runs/{run_id}/logs/stream"):
        if event == "end":
            return
        line = data.get("line", "")
        (err if data.get("stream") == "stderr" else out).print(
            line, markup=False, highlight=False, soft_wrap=True
        )


def _wait(
    client: Client, project: str, run_id: str, timeout: int | None = None, quiet=False, as_json=False
) -> int:
    started = time.monotonic()
    while True:
        run = client.get(f"/api/projects/{project}/runs/{run_id}")
        if run["status"] in TERMINAL:
            break
        if timeout and time.monotonic() - started > timeout:
            fail(f"Run {run_id} is still {run['status']} after {timeout}s.", code=2)
        time.sleep(3)
    if as_json:
        emit(run, True)
    elif not quiet:
        colour = "green" if run["status"] == "succeeded" else "red"
        err.print(
            f"Run {run_id} [{colour}]{run['status']}[/{colour}]"
            + (f": {run['message']}" if run.get("message") else "")
        )
    return 0 if run["status"] == "succeeded" else 1


@job_app.command("logs")
def job_logs(
    run_id: str, project: str | None = ProjectOpt, follow: bool = typer.Option(False, "--follow", "-f")
):
    """Print a run's logs (or follow them live)."""
    project = need_project(project)
    client = Client()
    if follow:
        _follow(client, project, run_id)
        return
    after = 0
    while True:
        page = client.get(
            f"/api/projects/{project}/runs/{run_id}/logs", params={"after": after, "limit": 5000}
        )
        for entry in page["lines"]:
            out.print(entry["line"], markup=False, highlight=False, soft_wrap=True)
        if len(page["lines"]) < 5000:
            break
        after = page["next"]


@job_app.command("wait")
def job_wait(
    run_id: str,
    project: str | None = ProjectOpt,
    timeout: int | None = typer.Option(None),
    as_json: bool = typer.Option(False, "--json"),
):
    """Wait for a run to finish; the exit code is 0 only if it succeeded."""
    raise typer.Exit(_wait(Client(), need_project(project), run_id, timeout, as_json=as_json))


@job_app.command("cancel")
def job_cancel(run_id: str, project: str | None = ProjectOpt):
    run = Client().post(f"/api/projects/{need_project(project)}/runs/{run_id}/cancel")
    out.print(f"Run {run_id}: {run['status']}")


@job_app.command("list")
def job_list(
    project: str | None = ProjectOpt,
    status: str | None = typer.Option(None),
    limit: int = typer.Option(20),
    as_json: bool = typer.Option(False, "--json"),
):
    params = {"limit": limit, "kind": "job"}
    if status:
        params["status"] = status
    page = Client().get(f"/api/projects/{need_project(project)}/runs", params=params)
    if emit(page["items"], as_json):
        return
    table = Table("Run", "Name", "Status", "Compute", "Created")
    for run in page["items"]:
        table.add_row(run["id"][:8], run["name"], run["status"], run["compute_type"], run["created_at"][:19])
    out.print(table)


@job_app.command("metrics")
def job_metrics(run_id: str, project: str | None = ProjectOpt, as_json: bool = typer.Option(False, "--json")):
    """Show the MLflow metrics and params of a job (handy for CI comments)."""
    project = need_project(project)
    client = Client()
    run = client.get(f"/api/projects/{project}/runs/{run_id}")
    if not run.get("mlflow_run_id"):
        fail("This run has no MLflow run.")
    mlflow_run = client.get(f"/api/projects/{project}/mlflow-runs/{run['mlflow_run_id']}")
    data = {
        "run_id": run_id,
        "mlflow_run_id": run["mlflow_run_id"],
        "status": run["status"],
        "metrics": mlflow_run.get("metrics", {}),
        "params": mlflow_run.get("params", {}),
    }
    if emit(data, as_json):
        return
    table = Table("Metric", "Value")
    for key, value in sorted(data["metrics"].items()):
        table.add_row(key, f"{value:.6g}" if isinstance(value, float) else str(value))
    out.print(table)


# --- datasets -----------------------------------------------------------------------------------


@dataset_app.command("upload")
def dataset_upload(
    file: Path,
    name: str = typer.Option(..., help="Dataset name."),
    project: str | None = ProjectOpt,
    message: str = typer.Option("", "-m", "--message"),
):
    """Upload a file as a new dataset version (identical content is not duplicated)."""
    project = need_project(project)
    with file.open("rb") as fh:
        version = Client().post(
            f"/api/projects/{project}/datasets",
            data={"name": name, "message": message},
            files={"file": (file.name, fh)},
            timeout=None,
        )
    out.print(f"{name} v{version['version']}  md5 {version['md5']}  {version['size_bytes']} bytes")


@dataset_app.command("list")
def dataset_list(project: str | None = ProjectOpt, as_json: bool = typer.Option(False, "--json")):
    datasets = Client().get(f"/api/projects/{need_project(project)}/datasets")
    if emit(datasets, as_json):
        return
    table = Table("Name", "Versions", "Latest", "Size")
    for d in datasets:
        latest = d.get("latest") or {}
        table.add_row(
            d["name"],
            str(d["version_count"]),
            f"v{latest.get('version', '-')}",
            str(latest.get("size_bytes", "")),
        )
    out.print(table)


# --- models -------------------------------------------------------------------------------------


@model_app.command("register")
def model_register(
    name: str,
    run: str = typer.Option(..., "--run", help="Job run ID or MLflow run ID that logged the model."),
    artifact_path: str = typer.Option("model"),
    project: str | None = ProjectOpt,
    as_json: bool = typer.Option(False, "--json"),
):
    """Register a logged model as a new version."""
    project = need_project(project)
    client = Client()
    mlflow_run_id = run
    if UUID_RE.match(run):
        mlflow_run_id = client.get(f"/api/projects/{project}/runs/{run}").get("mlflow_run_id")
        if not mlflow_run_id:
            fail("That job has no MLflow run.")
    result = client.post(
        f"/api/projects/{project}/models",
        json={"name": name, "run_id": mlflow_run_id, "artifact_path": artifact_path},
    )
    if not emit(result, as_json):
        out.print(f"Registered {result['name']} version {result['version']}")


@model_app.command("promote")
def model_promote(
    name: str, version: str, alias: str = typer.Option("production"), project: str | None = ProjectOpt
):
    """Point an alias at a version. 'production' is gated by the project's metric threshold."""
    project = need_project(project)
    client = Client()
    resp = client.http.post(
        f"/api/projects/{project}/models/{name}/versions/{version}/promote", json={"alias": alias}
    )
    if resp.status_code == 409:
        fail(error_message(resp))
    if resp.status_code >= 400:
        fail(error_message(resp))
    out.print(f"{name} v{version} is now @{alias}.")


@model_app.command("list")
def model_list(project: str | None = ProjectOpt, as_json: bool = typer.Option(False, "--json")):
    models = Client().get(f"/api/projects/{need_project(project)}/models")
    if emit(models, as_json):
        return
    table = Table("Model", "Latest", "Aliases")
    for m in models:
        table.add_row(
            m["name"],
            str(m.get("latest_version", "")),
            ", ".join(f"@{a}=v{v}" for a, v in m.get("aliases", {}).items()),
        )
    out.print(table)


# --- deployments --------------------------------------------------------------------------------


@deploy_app.command("create")
def deploy_create(
    name: str,
    model: str = typer.Option(...),
    version: str | None = typer.Option(None),
    alias: str | None = typer.Option(None),
    size: str = typer.Option("small"),
    replicas: int = typer.Option(2),
    machine: str | None = typer.Option(None, help="Serve on this BYO machine."),
    project: str | None = ProjectOpt,
):
    """Deploy a model version as a REST endpoint. The API key is shown once."""
    project = need_project(project)
    client = Client()
    compute = {"type": "serverless", "size": size}
    if machine:
        compute = {"type": "machine", "machine_id": _machine_id(client, project, machine), "size": size}
    created = client.post(
        f"/api/projects/{project}/deployments",
        json={
            "name": name,
            "model": model,
            "version": version,
            "alias": alias,
            "compute": compute,
            "replicas": replicas,
        },
    )
    dep = created["deployment"]
    out.print(f"Endpoint [bold]{dep['name']}[/bold] → {dep['model_name']} v{dep['model_version']}")
    out.print(f"URL:     {dep['url']}")
    out.print(f"API key: {created['api_key']}  (shown once)")


@deploy_app.command("update")
def deploy_update(
    name: str, version: str | None = None, alias: str | None = None, project: str | None = ProjectOpt
):
    """Roll the endpoint to another model version."""
    dep = Client().post(
        f"/api/projects/{need_project(project)}/deployments/{name}/update",
        json={"version": version, "alias": alias},
    )
    out.print(f"{name}: rolling to v{dep['model_version']} (revision {dep['current_revision']})")


@deploy_app.command("rollback")
def deploy_rollback(name: str, revision: int | None = None, project: str | None = ProjectOpt):
    """Redeploy the previous model version (or a given revision)."""
    dep = Client().post(
        f"/api/projects/{need_project(project)}/deployments/{name}/rollback", json={"revision": revision}
    )
    out.print(f"{name}: rolled back to v{dep['model_version']} (revision {dep['current_revision']})")


@deploy_app.command("list")
def deploy_list(project: str | None = ProjectOpt, as_json: bool = typer.Option(False, "--json")):
    deps = Client().get(f"/api/projects/{need_project(project)}/deployments")
    if emit(deps, as_json):
        return
    table = Table("Endpoint", "Model", "Status", "URL")
    for d in deps:
        table.add_row(d["name"], f"{d['model_name']} v{d['model_version']}", d["status"], d["url"])
    out.print(table)


def main() -> None:
    try:
        app()
    except CliError as exc:
        err.print(f"[red]error:[/red] {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
