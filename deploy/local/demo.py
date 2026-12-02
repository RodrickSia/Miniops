#!/usr/bin/env python3
"""Seed the local stack the way a new user would: sign up, create a project, register this computer as
a machine (by running the install command the UI shows) and upload a dataset. New projects come with a
Quickstart notebook.

Standard library only. Safe to run again: existing users, projects and datasets are reused.

    python3 deploy/local/demo.py [--url http://localhost:8080] [--username demo] [--password ...]
"""

from __future__ import annotations

import argparse
import io
import json
import random
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

LIVE = ("online", "busy")


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.token: str | None = None

    def call(self, method: str, path: str, body=None, *, form: dict | None = None, files: dict | None = None):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if files is not None:
            data, content_type = multipart(form or {}, files)
            headers["Content-Type"] = content_type
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw.decode(errors="replace")

    def ok(self, method: str, path: str, body=None, **kwargs):
        status, payload = self.call(method, path, body, **kwargs)
        if status >= 300:
            sys.exit(f"{method} {path} failed with {status}: {payload}")
        return payload


def multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = io.BytesIO()
    for name, value in fields.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, content, content_type) in files.items():
        out.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode()
        )
        out.write(content)
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


def wait_for_api(api: Api, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = api.call("GET", "/api/auth/me")
            if status in (200, 401):
                return
        except OSError:
            pass
        time.sleep(2)
    sys.exit(f"The platform did not answer at {api.base}. Is the stack up (make up)?")


def sign_in(api: Api, username: str, password: str) -> None:
    status, payload = api.call(
        "POST", "/api/auth/signup", {"username": username, "password": password, "display_name": "Demo User"}
    )
    if status == 409:
        status, payload = api.call("POST", "/api/auth/login", {"username": username, "password": password})
    if status >= 300:
        sys.exit(f"Could not sign in as {username}: {payload}")
    api.token = payload["token"]


def ensure_project(api: Api, slug: str) -> None:
    projects = api.ok("GET", "/api/projects")
    if not any(p["slug"] == slug for p in projects):
        api.ok(
            "POST",
            "/api/projects",
            {"name": "Customer churn", "slug": slug, "description": "Predict which customers will cancel."},
        )
        print(f"created project {slug}")


def ensure_machine(api: Api, slug: str, name: str) -> dict:
    machines = api.ok("GET", f"/api/projects/{slug}/machines")
    machine = next((m for m in machines if m["name"] == name and m["status"] != "terminated"), None)
    agent_running = (
        subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", "minibricks-agent"], capture_output=True, text=True
        ).stdout.strip()
        == "true"
    )
    if machine and machine["status"] in LIVE and agent_running:
        return machine
    if machine is None:
        created = api.ok(
            "POST",
            f"/api/projects/{slug}/machines",
            {"name": name, "type": "self_hosted", "labels": ["runner", "notebook", "serving"]},
        )
    else:
        created = api.ok("POST", f"/api/projects/{slug}/machines/{machine['id']}/registration-token")
    command = created["install_command"]
    print("registering this computer as a machine:\n  " + command.replace(created["registration_token"], "<token>"))
    subprocess.run(["docker", "rm", "-f", "minibricks-agent"], capture_output=True)
    subprocess.run(["docker", "volume", "rm", "-f", "minibricks-agent"], capture_output=True)
    subprocess.run(shlex.split(command), check=True, stdout=subprocess.DEVNULL)
    machine_id = created["machine"]["id"]
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        machine = api.ok("GET", f"/api/projects/{slug}/machines/{machine_id}")
        if machine["status"] in LIVE:
            return machine
        time.sleep(2)
    sys.exit("The agent did not come online. Check: docker logs minibricks-agent")


def churn_csv(rows: int = 2000, seed: int = 7) -> bytes:
    """A synthetic customer table where churn depends on tenure, charges, support calls and contract."""
    rng = random.Random(seed)
    lines = ["tenure_months,monthly_charges,support_calls,contract,churned"]
    for _ in range(rows):
        tenure = rng.randint(1, 72)
        charges = round(rng.uniform(18, 120), 2)
        calls = min(10, int(rng.expovariate(0.6)))
        contract = rng.choices(["month", "year", "two_year"], weights=[5, 3, 2])[0]
        risk = 0.9 - tenure / 50 + charges / 110 + calls * 0.35 - {"month": 0, "year": 1.1, "two_year": 1.9}[contract]
        churned = 1 if risk + rng.gauss(0, 0.6) > 0.5 else 0
        lines.append(f"{tenure},{charges},{calls},{contract},{churned}")
    return ("\n".join(lines) + "\n").encode()


def ensure_dataset(api: Api, slug: str) -> None:
    datasets = api.ok("GET", f"/api/projects/{slug}/datasets")
    if any(d["name"] == "churn" for d in datasets):
        return
    api.ok(
        "POST",
        f"/api/projects/{slug}/datasets",
        form={"name": "churn", "description": "Customers and whether they cancelled.", "message": "Initial export"},
        files={"file": ("churn.csv", churn_csv(), "text/csv")},
    )
    print("uploaded dataset churn v1")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--username", default="demo")
    parser.add_argument("--password", default="minibricks-demo")
    parser.add_argument("--project", default="churn")
    parser.add_argument("--machine", default="laptop")
    parser.add_argument(
        "--no-machine", action="store_true", help="skip registering this computer (serverless compute on Kubernetes)"
    )
    args = parser.parse_args()

    api = Api(args.url)
    wait_for_api(api)
    sign_in(api, args.username, args.password)
    ensure_project(api, args.project)
    machine = None if args.no_machine else ensure_machine(api, args.project, args.machine)
    ensure_dataset(api, args.project)
    print(f"\nReady: {args.url}/p/{args.project}\n  sign in as {args.username} / {args.password}")
    if machine:
        print(f"  machine {machine['name']} is {machine['status']} (labels: {', '.join(machine['labels'])})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
