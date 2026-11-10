"""Runs claimed work as Docker containers and reports logs and status back to the platform.

Containers carry labels with their run ID, so an agent that restarts (upgrade, crash) adopts the containers
that are still running instead of losing them.
"""

import contextlib
import functools
import logging
import os
import queue
import tempfile
import threading
import time
from dataclasses import dataclass, field

import docker
import requests
from docker.errors import APIError, DockerException, ImageNotFound, NotFound

from minibricks_agent.client import AgentClient, Revoked, with_retry

log = logging.getLogger(__name__)

LABEL_MANAGED = "io.minibricks.managed"
LABEL_RUN = "io.minibricks.run-id"
LABEL_KIND = "io.minibricks.kind"
LABEL_DEADLINE = "io.minibricks.deadline"
MASK = "********"
PREFIX = "[minibricks]"


class Cancelled(Exception):
    pass


class LogShipper:
    """Buffers container output and ships it in batches. Secret values are masked before they leave the
    machine (the platform masks them again when it stores logs)."""

    def __init__(
        self, client: AgentClient, run_id: str, secrets: list[str] | None = None, interval: float = 1.0
    ):
        self.client = client
        self.run_id = run_id
        self.secrets = sorted({s for s in (secrets or []) if len(s) >= 4}, key=len, reverse=True)
        self.interval = interval
        self.queue: queue.Queue[dict] = queue.Queue()
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True, name=f"logs-{run_id[:8]}")
        self.thread.start()

    def mask(self, line: str) -> str:
        for secret in self.secrets:
            line = line.replace(secret, MASK)
        return line

    def add(self, stream: str, line: str) -> None:
        self.queue.put({"stream": stream, "line": self.mask(line)[:16_000]})

    def _drain(self, limit: int = 2000) -> list[dict]:
        items: list[dict] = []
        while len(items) < limit:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def _loop(self) -> None:
        while True:
            closed = self.closed.wait(self.interval)
            batch = self._drain()
            while batch:
                try:
                    with_retry(
                        functools.partial(self.client.logs, self.run_id, batch), "log upload", attempts=5
                    )
                except Exception as exc:  # logs are best effort; never block the run on them
                    log.warning("dropping %d log lines of run %s: %s", len(batch), self.run_id, exc)
                batch = self._drain()
            if closed:
                return

    def close(self) -> None:
        self.closed.set()
        self.thread.join(timeout=120)


def pump(container, shipper: LogShipper, stream: str, since: int | None = None) -> None:
    """Follow one output stream of a container and split it into lines."""
    kwargs = {"stream": True, "follow": True, "stdout": stream == "stdout", "stderr": stream == "stderr"}
    if since:
        kwargs["since"] = since
    buffer = b""
    try:
        for chunk in container.logs(**kwargs):
            buffer += chunk
            *lines, buffer = buffer.split(b"\n")
            for line in lines:
                shipper.add(stream, line.decode("utf-8", "replace").rstrip("\r"))
    except (DockerException, requests.RequestException) as exc:
        log.debug("log stream of %s ended: %s", container.name, exc)
    if buffer:
        shipper.add(stream, buffer.decode("utf-8", "replace"))


def final_status(
    kind: str, exit_code: int | None, cancelled: bool, timed_out: int | None, oom: bool, memory_mb
):
    """Map how a container ended to (status, message)."""
    if cancelled:
        return "cancelled", "Cancelled."
    if timed_out:
        return "failed", f"Timed out after {timed_out} seconds."
    if exit_code == 0:
        return "succeeded", "Stopped after being idle." if kind == "notebook" else None
    if oom or exit_code == 137:
        return (
            "failed",
            f"Out of memory (limit {memory_mb} MB). Choose a larger size."
            if oom
            else "Killed (exit code 137).",
        )
    return "failed", f"Exited with code {exit_code}."


@dataclass
class RunHandle:
    run_id: str
    kind: str
    memory_mb: int = 2048
    timeout: int | None = None
    deadline: float | None = None
    container: object | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)


class DockerRunner:
    def __init__(self, client: AgentClient, address: str, network: str | None = None, docker_client=None):
        self.client = client
        self.address = address
        self.network = network
        self.docker = docker_client or docker.from_env(timeout=300)
        self.runs: dict[str, RunHandle] = {}
        self.lock = threading.Lock()

    # --- bookkeeping -----------------------------------------------------------------------------
    def docker_version(self) -> str | None:
        try:
            return self.docker.version().get("Version")
        except DockerException:
            return None

    def running_ids(self) -> list[str]:
        with self.lock:
            return list(self.runs)

    def active_count(self) -> int:
        with self.lock:
            return len(self.runs)

    def _track(self, handle: RunHandle) -> None:
        with self.lock:
            self.runs[handle.run_id] = handle

    def _untrack(self, handle: RunHandle) -> None:
        with self.lock:
            self.runs.pop(handle.run_id, None)

    def start(self, payload: dict) -> None:
        extra = payload.get("extra") or {}
        handle = RunHandle(
            run_id=payload["id"],
            kind=payload["kind"],
            memory_mb=int(payload.get("memory_mb") or 2048),
            timeout=extra.get("timeout_seconds"),
        )
        self._track(handle)
        threading.Thread(
            target=self._execute, args=(handle, payload), daemon=True, name=f"run-{handle.run_id[:8]}"
        ).start()

    def cancel(self, run_id: str) -> None:
        with self.lock:
            handle = self.runs.get(run_id)
        if handle is None:  # not ours (any more): remove a leftover container if there is one
            for container in self._managed(run_id):
                self._remove(container)
            return
        log.info("cancelling run %s", run_id)
        handle.cancelled.set()
        if handle.container is not None:
            with contextlib.suppress(NotFound, APIError):
                handle.container.stop(timeout=10)

    def cancel_all(self) -> None:
        for run_id in self.running_ids():
            self.cancel(run_id)

    def _managed(self, run_id: str | None = None) -> list:
        label = f"{LABEL_RUN}={run_id}" if run_id else LABEL_MANAGED
        return self.docker.containers.list(all=True, filters={"label": label})

    @staticmethod
    def _remove(container) -> None:
        with contextlib.suppress(NotFound, APIError):
            container.remove(force=True)

    def _report(self, run_id: str, status: str, **fields) -> None:
        try:
            with_retry(
                functools.partial(self.client.status, run_id, status, **fields),
                f"status {status}",
                attempts=10,
            )
        except Revoked:
            raise
        except Exception as exc:
            log.error("could not report %s for run %s: %s", status, run_id, exc)

    # --- execution -------------------------------------------------------------------------------
    def _execute(self, handle: RunHandle, payload: dict) -> None:
        shipper = LogShipper(self.client, handle.run_id, payload.get("secret_values"))
        container = None
        final: tuple[str, dict] = ("failed", {"message": "The agent stopped unexpectedly."})
        try:
            if handle.kind == "build":
                digest = self._build(handle, payload, shipper)
                final = ("succeeded", {"exit_code": 0, "image_digest": digest})
                return
            shipper.add("stdout", f"{PREFIX} pulling {payload['image']}")
            digest = self._pull(payload)
            if handle.cancelled.is_set():
                raise Cancelled()
            container = self._create(handle, payload)
            handle.container = container
            container.start()
            address = self._address(container, payload)
            shipper.add(
                "stdout",
                f"{PREFIX} started on {self.address}" + (f", listening at {address}" if address else ""),
            )
            self._report(handle.run_id, "running", image_digest=digest, address=address)
            status, message, exit_code = self._supervise(handle, container, shipper)
            final = (status, {"exit_code": exit_code, "message": message})
        except Cancelled:
            final = ("cancelled", {"message": "Cancelled."})
        except Revoked:
            final = ("", {})
        except Exception as exc:
            log.exception("run %s failed", handle.run_id)
            shipper.add("stderr", f"{PREFIX} {exc}")
            final = ("failed", {"message": str(exc)[:2000]})
        finally:
            shipper.close()
            if container is not None:
                self._remove(container)
            if final[0]:
                with contextlib.suppress(Revoked):
                    self._report(handle.run_id, final[0], **final[1])
            self._untrack(handle)

    def _supervise(self, handle: RunHandle, container, shipper: LogShipper, since: int | None = None):
        pumps = [
            threading.Thread(target=pump, args=(container, shipper, stream, since), daemon=True)
            for stream in ("stdout", "stderr")
        ]
        for thread in pumps:
            thread.start()
        timed_out = None
        while True:
            try:
                exit_code = container.wait(timeout=5).get("StatusCode", 1)
                break
            except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError):
                if handle.deadline and time.time() > handle.deadline and not timed_out:
                    timed_out = handle.timeout or int(handle.deadline)
                    shipper.add("stderr", f"{PREFIX} time limit reached, stopping")
                    container.stop(timeout=10)
        for thread in pumps:
            thread.join(timeout=15)
        try:
            container.reload()
            oom = bool(container.attrs.get("State", {}).get("OOMKilled"))
        except (NotFound, APIError):
            oom = False
        status, message = final_status(
            handle.kind, exit_code, handle.cancelled.is_set(), timed_out, oom, handle.memory_mb
        )
        return status, message, exit_code

    def _pull(self, payload: dict) -> str:
        image = payload["image"]
        auth = payload.get("registry_auth")
        auth_config = {"username": auth["username"], "password": auth["password"]} if auth else None
        try:
            img = self.docker.images.pull(image, auth_config=auth_config)
        except (APIError, ImageNotFound) as exc:
            try:  # built on this machine and never pushed, or the registry is unreachable
                img = self.docker.images.get(image)
                log.info("using local image %s (%s)", image, getattr(exc, "explanation", exc))
            except ImageNotFound:
                raise RuntimeError(
                    f"Could not pull image {image}: {getattr(exc, 'explanation', exc)}"
                ) from exc
        digests = img.attrs.get("RepoDigests") or []
        return digests[0].split("@", 1)[1] if digests else img.id

    def _create(self, handle: RunHandle, payload: dict):
        extra = payload.get("extra") or {}
        labels = {LABEL_MANAGED: "1", LABEL_RUN: handle.run_id, LABEL_KIND: handle.kind}
        if handle.timeout:
            handle.deadline = time.time() + int(handle.timeout)
            labels[LABEL_DEADLINE] = str(int(handle.deadline))
        kwargs = {
            "image": payload["image"],
            "command": payload.get("command") or None,
            "environment": payload.get("env") or {},
            "name": f"mb-{handle.kind}-{handle.run_id.replace('-', '')[:12]}",
            "labels": labels,
            "detach": True,
            "nano_cpus": int(float(payload.get("cpu") or 1) * 1e9),
            "mem_limit": f"{handle.memory_mb}m",
            "security_opt": ["no-new-privileges"],
            "pids_limit": 4096,
            "init": True,
        }
        if self.network:
            kwargs["network"] = self.network
        elif payload.get("ports"):
            kwargs["ports"] = {f"{port}/tcp": None for port in payload["ports"]}  # random host ports
        if extra.get("workspace_volume"):
            kwargs["volumes"] = {extra["workspace_volume"]: {"bind": "/workspace", "mode": "rw"}}
        for old in self._managed(handle.run_id):  # a previous attempt of the same run
            self._remove(old)
        return self.docker.containers.create(**kwargs)

    def _address(self, container, payload: dict) -> str | None:
        ports = payload.get("ports") or []
        if not ports:
            return None
        if self.network:
            return f"{container.name}:{ports[0]}"
        for _ in range(10):
            container.reload()
            bindings = (container.ports or {}).get(f"{ports[0]}/tcp")
            if bindings:
                return f"{self.address}:{bindings[0]['HostPort']}"
            time.sleep(0.5)
        raise RuntimeError("Docker did not publish the container's port.")

    def _build(self, handle: RunHandle, payload: dict, shipper: LogShipper) -> str:
        """Build an environment image with the local Docker daemon (no Kaniko needed on a machine)."""
        extra = payload["extra"]
        destination = extra["destination"]
        auth = payload.get("registry_auth")
        if auth:
            self.docker.login(username=auth["username"], password=auth["password"], registry=auth["registry"])
        self._report(handle.run_id, "running")
        image_id = None
        with tempfile.TemporaryDirectory() as tmp:
            context = os.path.join(tmp, "context.tar.gz")
            shipper.add("stdout", f"{PREFIX} downloading the build context")
            self.client.download(extra["context_url"], context)
            with open(context, "rb") as fh:
                for item in self.docker.api.build(
                    fileobj=fh,
                    custom_context=True,
                    encoding="gzip",
                    tag=destination,
                    rm=True,
                    forcerm=True,
                    pull=True,
                    decode=True,
                ):
                    if handle.cancelled.is_set():
                        raise Cancelled()
                    if "stream" in item:
                        for line in item["stream"].splitlines():
                            if line.strip():
                                shipper.add("stdout", line)
                    elif "error" in item:
                        raise RuntimeError(item["error"].strip())
                    elif isinstance(item.get("aux"), dict) and "ID" in item["aux"]:
                        image_id = item["aux"]["ID"]
        if auth:  # share the image with serverless and other machines when the registry allows it
            shipper.add("stdout", f"{PREFIX} pushing {destination}")
            try:
                for item in self.docker.images.push(
                    destination,
                    auth_config={"username": auth["username"], "password": auth["password"]},
                    stream=True,
                    decode=True,
                ):
                    if "error" in item:
                        raise RuntimeError(item["error"])
                    if isinstance(item.get("aux"), dict) and item["aux"].get("Digest"):
                        image_id = item["aux"]["Digest"]
            except Exception as exc:
                shipper.add("stderr", f"{PREFIX} push failed, the image stays on this machine: {exc}")
        return image_id or destination

    # --- restart recovery ------------------------------------------------------------------------
    def recover(self) -> None:
        """Adopt containers from before an agent restart; report the ones that finished meanwhile."""
        for container in self._managed():
            run_id = container.labels.get(LABEL_RUN)
            kind = container.labels.get(LABEL_KIND, "job")
            if not run_id:
                continue
            if container.status == "running":
                deadline = container.labels.get(LABEL_DEADLINE)
                handle = RunHandle(
                    run_id=run_id,
                    kind=kind,
                    container=container,
                    deadline=float(deadline) if deadline else None,
                )
                self._track(handle)
                threading.Thread(target=self._adopt, args=(handle, container), daemon=True).start()
                log.info("adopted running container for run %s", run_id)
            else:
                exit_code = container.attrs.get("State", {}).get("ExitCode", 1)
                status, message = final_status(kind, exit_code, False, None, False, None)
                self._report(run_id, status, exit_code=exit_code, message=message)
                self._remove(container)

    def _adopt(self, handle: RunHandle, container) -> None:
        shipper = LogShipper(self.client, handle.run_id)
        final = ("failed", {"message": "Lost track of the container."})
        try:
            status, message, exit_code = self._supervise(handle, container, shipper, since=int(time.time()))
            final = (status, {"exit_code": exit_code, "message": message})
        except Revoked:
            final = ("", {})
        finally:
            shipper.close()
            self._remove(container)
            if final[0]:
                with contextlib.suppress(Revoked):
                    self._report(handle.run_id, final[0], **final[1])
            self._untrack(handle)
