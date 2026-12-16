"""End-to-end tests against a running MiniBricks.

    MB_E2E_URL=http://localhost:8090 uv run pytest            # kind
    MB_E2E_URL=http://<load balancer> uv run pytest           # AWS dev

Each run signs up two throwaway users (random names, random passwords that are never written down) and
creates one project, which is deleted at the end with everything in it. There is no way to delete a user,
so the accounts stay, unusable.
"""

import os
import secrets
import time
from collections.abc import Callable

import httpx
import pytest

URL = os.environ.get("MB_E2E_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not URL, reason="set MB_E2E_URL to a running MiniBricks")

TERMINAL = {"succeeded", "failed", "cancelled", "lost"}


def pytest_collection_modifyitems(items):
    if not URL:
        for item in items:
            item.add_marker(pytest.mark.skip(reason="set MB_E2E_URL to a running MiniBricks"))


class Api:
    """A signed-in user. Paths starting with 'p/' are relative to the test project."""

    def __init__(self, username: str, token: str, slug: str | None = None):
        self.username = username
        self.slug = slug
        self.http = httpx.Client(base_url=URL, timeout=60, headers={"Authorization": f"Bearer {token}"})

    def url(self, path: str) -> str:
        return f"/api/projects/{self.slug}/{path[2:]}" if path.startswith("p/") else path

    def get(self, path, **kw):
        return self.http.get(self.url(path), **kw)

    def post(self, path, **kw):
        return self.http.post(self.url(path), **kw)

    def put(self, path, **kw):
        return self.http.put(self.url(path), **kw)

    def patch(self, path, **kw):
        return self.http.patch(self.url(path), **kw)

    def delete(self, path, **kw):
        return self.http.delete(self.url(path), **kw)

    def ok(self, method: str, path: str, status: int = 200, **kw) -> dict:
        resp = getattr(self, method)(path, **kw)
        assert resp.status_code == status, f"{method.upper()} {path}: {resp.status_code} {resp.text[:500]}"
        return resp.json() if resp.content else {}

    def wait_run(self, run_id: str, timeout: float = 900) -> dict:
        run = wait(lambda: self.get(f"p/runs/{run_id}").json(), lambda r: r["status"] in TERMINAL, timeout)
        return run

    def run_log(self, run_id: str) -> str:
        return "\n".join(line["line"] for line in self.get(f"p/runs/{run_id}/logs").json()["lines"])


def wait(fetch: Callable, done: Callable, timeout: float, every: float = 5):
    """Poll fetch() until done(value); fail with the last value after timeout seconds."""
    deadline = time.monotonic() + timeout
    value = fetch()
    while not done(value):
        if time.monotonic() > deadline:
            pytest.fail(f"gave up after {timeout:.0f}s; last value: {str(value)[:800]}")
        time.sleep(every)
        value = fetch()
    return value


def signup() -> tuple[str, str, str]:
    username = f"e2e-{secrets.token_hex(4)}"
    password = secrets.token_urlsafe(24)
    resp = httpx.post(f"{URL}/api/auth/signup", json={"username": username, "password": password}, timeout=30)
    assert resp.status_code in (200, 201), resp.text
    return username, password, resp.json()["token"]


@pytest.fixture(scope="session")
def alice_login() -> tuple[str, str, str]:
    return signup()


@pytest.fixture(scope="session")
def alice(alice_login) -> Api:
    username, _, token = alice_login
    return Api(username, token)


@pytest.fixture(scope="session")
def bob() -> Api:
    username, _, token = signup()
    return Api(username, token)


@pytest.fixture(scope="session")
def project(alice, bob):
    """Alice's project, shared by every test in the run (bob uses its slug to try to get in)."""
    created = alice.ok("post", "/api/projects", 201, json={"name": f"E2E {secrets.token_hex(3)}"})
    alice.slug = bob.slug = created["slug"]
    yield created
    for dep in alice.get("p/deployments").json():
        alice.delete(f"p/deployments/{dep['name']}")
    alice.delete(f"/api/projects/{created['slug']}")


@pytest.fixture(scope="session")
def state() -> dict:
    """Values one test hands to the next (run IDs, model versions, endpoint keys)."""
    return {}
