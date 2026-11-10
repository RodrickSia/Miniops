"""HTTP client for the agent protocol. Every call is outbound HTTPS to the platform (spec 3.5)."""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

import httpx

from minibricks_agent import __version__

log = logging.getLogger(__name__)
T = TypeVar("T")


class Revoked(Exception):
    """The platform rejected our token: the machine was removed or its token rotated."""


class ApiError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(f"{status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


class AgentClient:
    def __init__(self, url: str, agent_token: str | None = None, verify: bool | str = True):
        self.url = url.rstrip("/")
        self.agent_token = agent_token
        self.http = httpx.Client(
            base_url=self.url,
            timeout=httpx.Timeout(75.0, connect=10.0),
            headers={"User-Agent": f"minibricks-agent/{__version__}"},
            verify=verify,
        )

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if self.agent_token:
            headers["Authorization"] = f"Bearer {self.agent_token}"
        resp = self.http.request(method, path, headers=headers, **kwargs)
        if resp.status_code == 401:
            raise Revoked(_detail(resp))
        if resp.status_code >= 400:
            raise ApiError(resp.status_code, _detail(resp))
        return resp

    # --- protocol --------------------------------------------------------------------------------
    def register(self, registration_token: str, specs: dict, address: str | None) -> dict:
        resp = self._request(
            "POST",
            "/agent/v1/register",
            json={"registration_token": registration_token, "specs": specs, "address": address},
        )
        data = resp.json()
        self.agent_token = data["agent_token"]
        return data

    def heartbeat(self, running_runs: list[str], metrics: dict, address: str | None) -> dict:
        body = {"running_runs": running_runs, "metrics": metrics, "address": address}
        return self._request("POST", "/agent/v1/heartbeat", json=body).json()

    def claim(self, wait: int = 30) -> dict | None:
        resp = self._request("GET", "/agent/v1/claim", params={"wait": wait})
        if resp.status_code == 204:
            return None
        return resp.json()["run"]

    def logs(self, run_id: str, lines: list[dict]) -> None:
        for start in range(0, len(lines), 2000):
            self._request(
                "POST", f"/agent/v1/runs/{run_id}/logs", json={"lines": lines[start : start + 2000]}
            )

    def status(self, run_id: str, status: str, **fields) -> dict:
        body = {"status": status, **{k: v for k, v in fields.items() if v is not None}}
        return self._request("POST", f"/agent/v1/runs/{run_id}/status", json=body).json()

    def download(self, url: str, dest: str) -> None:
        with httpx.stream(
            "GET", url, timeout=httpx.Timeout(300.0, connect=10.0), follow_redirects=True
        ) as resp:
            resp.raise_for_status()
            with open(dest, "wb") as fh:
                for chunk in resp.iter_bytes(1024 * 1024):
                    fh.write(chunk)


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return resp.text[:300]
    return detail if isinstance(detail, str) else str(detail)


def with_retry[T](
    fn: Callable[[], T], what: str, attempts: int = 8, stop: Callable[[], bool] | None = None
) -> T:
    """Retry transient failures (network errors, 5xx) with capped exponential backoff."""
    delay = 1.0
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Revoked:
            raise
        except ApiError as exc:
            if exc.status_code < 500 or attempt == attempts:
                raise
            log.warning("%s failed (%s), retrying in %.0fs", what, exc, delay)
        except httpx.TransportError as exc:
            if attempt == attempts:
                raise
            log.warning("%s failed (%s), retrying in %.0fs", what, exc, delay)
        if stop is not None and stop():
            raise RuntimeError(f"{what} interrupted")
        time.sleep(delay)
        delay = min(delay * 2, 30.0)
    raise RuntimeError("unreachable")
