"""minibricks-agent: register once, then heartbeat and pull work until the machine is removed."""

import argparse
import json
import logging
import os
import signal
import sys
import threading
from pathlib import Path

import httpx
import psutil

from minibricks_agent import __version__
from minibricks_agent.client import AgentClient, ApiError, Revoked, with_retry
from minibricks_agent.metrics import collect, detect_address, specs
from minibricks_agent.runner import DockerRunner

log = logging.getLogger("minibricks_agent")


class Agent:
    def __init__(
        self,
        url: str,
        registration_token: str | None,
        state_dir: str,
        address: str | None = None,
        network: str | None = None,
        max_runs: int = 4,
        verify: bool = True,
        runner: DockerRunner | None = None,
    ):
        self.url = url.rstrip("/")
        self.registration_token = registration_token
        self.state_path = Path(state_dir) / "agent.json"
        self.state = self._load_state()
        self.client = AgentClient(self.url, self.state.get("agent_token"), verify=verify)
        self.address = address or detect_address()
        self.runner = runner or DockerRunner(self.client, self.address, network)
        self.max_runs = max_runs
        self.interval = 15
        self.stopping = threading.Event()
        self.revoked = False

    # --- state -----------------------------------------------------------------------------------
    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return data if data.get("url") == self.url else {}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        os.chmod(tmp, 0o600)
        tmp.replace(self.state_path)

    def _forget(self) -> None:
        self.state = {}
        self.client.agent_token = None
        self.state_path.unlink(missing_ok=True)

    # --- lifecycle -------------------------------------------------------------------------------
    def register(self) -> None:
        if not self.registration_token:
            raise SystemExit(
                "This machine is not registered. Copy the install command from the project's Compute page."
            )
        data = with_retry(
            lambda: self.client.register(
                self.registration_token, specs(self.runner.docker_version()), self.address
            ),
            "register",
            attempts=20,
        )
        self.state = {
            "url": self.url,
            "machine_id": data["machine_id"],
            "name": data["name"],
            "project": data["project"],
            "agent_token": data["agent_token"],
        }
        self.interval = int(data.get("heartbeat_interval") or 15)
        self._save_state()
        log.info("registered as '%s' in project '%s'", data["name"], data["project"])

    def stop(self, *_args) -> None:
        log.info("stopping; running containers keep running and are adopted on restart")
        self.stopping.set()

    def heartbeat_once(self) -> None:
        running = self.runner.running_ids()
        reply = self.client.heartbeat(running, collect(len(running)), self.address)
        for run_id in reply.get("cancel", []):
            self.runner.cancel(run_id)

    def _heartbeat_loop(self) -> None:
        while not self.stopping.wait(self.interval):
            try:
                self.heartbeat_once()
            except Revoked as exc:
                log.error("the platform revoked this machine: %s", exc)
                self.revoked = True
                self.stopping.set()
            except (httpx.HTTPError, ApiError) as exc:
                log.warning("heartbeat failed: %s", exc)

    def run(self) -> int:
        if not self.client.agent_token:
            self.register()
        try:
            self.heartbeat_once()
        except Revoked:
            if not self.registration_token:
                log.error("this machine's token was revoked; register it again from the UI")
                return 3
            log.warning("saved token was revoked, registering again")
            self._forget()
            self.register()
        self.runner.recover()
        psutil.cpu_percent(interval=None)  # prime the CPU counter
        threading.Thread(target=self._heartbeat_loop, daemon=True, name="heartbeat").start()
        log.info(
            "minibricks-agent %s ready at %s, up to %d concurrent runs",
            __version__,
            self.address,
            self.max_runs,
        )
        backoff = 1.0
        while not self.stopping.is_set():
            if self.runner.active_count() >= self.max_runs:
                self.stopping.wait(2)
                continue
            try:
                payload = self.client.claim(wait=25)
                backoff = 1.0
            except Revoked as exc:
                log.error("the platform revoked this machine: %s", exc)
                self.revoked = True
                break
            except (httpx.HTTPError, ApiError) as exc:
                log.warning("claim failed: %s (retrying in %.0fs)", exc, backoff)
                self.stopping.wait(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            if payload:
                log.info("claimed %s run %s (%s)", payload["kind"], payload["id"], payload["name"])
                self.runner.start(payload)
        if self.revoked:
            self.runner.cancel_all()
            self._forget()
            return 3
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="minibricks-agent", description=__doc__)
    parser.add_argument("--url", default=os.environ.get("MB_API_URL"), help="platform URL")
    parser.add_argument(
        "--token", default=os.environ.get("MB_REGISTRATION_TOKEN"), help="one-time registration token"
    )
    parser.add_argument("--state-dir", default=os.environ.get("MB_STATE_DIR", "/var/lib/minibricks"))
    parser.add_argument(
        "--address", default=os.environ.get("MB_AGENT_ADDRESS"), help="address the platform can reach"
    )
    parser.add_argument(
        "--network", default=os.environ.get("MB_AGENT_NETWORK"), help="docker network for run containers"
    )
    parser.add_argument("--max-runs", type=int, default=int(os.environ.get("MB_MAX_RUNS", "4")))
    parser.add_argument("--insecure", action="store_true", default=os.environ.get("MB_INSECURE") == "1")
    parser.add_argument("--log-level", default=os.environ.get("MB_LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    if not args.url:
        parser.error("--url (or MB_API_URL) is required")
    agent = Agent(
        url=args.url,
        registration_token=args.token,
        state_dir=args.state_dir,
        address=args.address,
        network=args.network,
        max_runs=args.max_runs,
        verify=not args.insecure,
    )
    signal.signal(signal.SIGTERM, agent.stop)
    signal.signal(signal.SIGINT, agent.stop)
    return agent.run()


if __name__ == "__main__":
    sys.exit(main())
