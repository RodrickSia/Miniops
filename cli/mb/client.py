"""Configuration and HTTP access for the mb CLI."""

import json
import os
from pathlib import Path

import httpx

CONFIG_PATH = Path(
    os.environ.get("MINIBRICKS_CONFIG", Path.home() / ".config" / "minibricks" / "config.json")
)


class CliError(Exception):
    pass


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text())
    except (FileNotFoundError, ValueError):
        data = {}
    if os.environ.get("MINIBRICKS_URL"):
        data["url"] = os.environ["MINIBRICKS_URL"]
    if os.environ.get("MINIBRICKS_TOKEN"):
        data["token"] = os.environ["MINIBRICKS_TOKEN"]
    return data


def save_config(data: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, indent=2))
    CONFIG_PATH.chmod(0o600)


class Client:
    transport: httpx.BaseTransport | None = None  # tests inject a MockTransport

    def __init__(self, url: str | None = None, token: str | None = None):
        config = load_config()
        self.url = (url or config.get("url") or "").rstrip("/")
        self.token = token or config.get("token")
        if not self.url:
            raise CliError("Not logged in. Run: mb login <platform URL>")
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        self.http = httpx.Client(
            base_url=self.url,
            headers=headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=self.transport,
        )

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            resp = self.http.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            raise CliError(f"Cannot reach {self.url}: {exc}") from exc
        if resp.status_code == 401:
            raise CliError("Not authenticated. Run: mb login <platform URL>")
        if resp.status_code >= 400:
            raise CliError(error_message(resp))
        return resp

    def get(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs).json()

    def post(self, path: str, **kwargs):
        resp = self.request("POST", path, **kwargs)
        return resp.json() if resp.content else None

    def stream_events(self, path: str):
        """Yield (event, data) pairs from a server-sent events endpoint."""
        with self.http.stream("GET", path, timeout=httpx.Timeout(None, connect=10.0)) as resp:
            if resp.status_code >= 400:
                resp.read()
                raise CliError(error_message(resp))
            event, data = "message", []
            for line in resp.iter_lines():
                if not line:
                    if data:
                        yield event, json.loads("\n".join(data))
                    event, data = "message", []
                elif line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].strip())


def error_message(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:300]}"
    if isinstance(detail, dict):
        return detail.get("message") or json.dumps(detail)
    if isinstance(detail, list):  # validation errors
        return "; ".join(f"{'.'.join(str(p) for p in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)
    return str(detail)
