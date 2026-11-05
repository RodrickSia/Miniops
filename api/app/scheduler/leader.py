"""Leader election so exactly one API replica runs the scheduler and reconcilers (D4).

* `LeaseElector`: a Kubernetes coordination.k8s.io Lease (used on EKS). If the leader dies, its lease
  expires after `lease_duration_seconds` and another replica takes over.
* `PgAdvisoryElector`: a Postgres session advisory lock (local development without Kubernetes).
"""

import contextlib
import logging
import os
import socket
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine

log = logging.getLogger(__name__)

LEADER_LOCK_KEY = 7_231_002


def _identity() -> str:
    return os.environ.get("POD_NAME") or socket.gethostname()


def _micro(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class PgAdvisoryElector:
    def __init__(self) -> None:
        self.identity = _identity()
        self._conn = None
        self._held = False

    def acquire_or_renew(self) -> bool:
        try:
            if self._conn is None:
                self._conn = get_engine().connect().execution_options(isolation_level="AUTOCOMMIT")
            if self._held:
                self._conn.execute(text("SELECT 1"))  # still connected, so the session lock is still ours
                return True
            got = self._conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LEADER_LOCK_KEY}).scalar()
            self._held = bool(got)
            return self._held
        except Exception:  # connection lost: the lock went with it
            log.warning("leader connection lost", exc_info=True)
            self._drop()
            return False

    def release(self) -> None:
        if self._conn is not None and self._held:
            with contextlib.suppress(Exception):
                self._conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LEADER_LOCK_KEY})
        self._drop()

    def _drop(self) -> None:
        if self._conn is not None:
            try:
                self._conn.invalidate()
                self._conn.close()
            except Exception:
                pass
        self._conn = None
        self._held = False


class LeaseElector:
    def __init__(self) -> None:
        from kubernetes import client

        from app.backends.kube import load_kube_config

        settings = get_settings()
        load_kube_config()
        self.api = client.CoordinationV1Api()
        self.namespace = settings.platform_namespace
        self.name = settings.lease_name
        self.duration = settings.lease_duration_seconds
        self.identity = _identity()

    def acquire_or_renew(self) -> bool:
        from kubernetes.client.exceptions import ApiException

        now = datetime.now(UTC)
        try:
            lease = self.api.read_namespaced_lease(self.name, self.namespace)
        except ApiException as exc:
            if exc.status != 404:
                log.warning("cannot read lease: %s", exc.reason)
                return False
            body = {
                "apiVersion": "coordination.k8s.io/v1",
                "kind": "Lease",
                "metadata": {"name": self.name, "namespace": self.namespace},
                "spec": {
                    "holderIdentity": self.identity,
                    "leaseDurationSeconds": self.duration,
                    "acquireTime": _micro(now),
                    "renewTime": _micro(now),
                    "leaseTransitions": 0,
                },
            }
            try:
                self.api.create_namespaced_lease(self.namespace, body)
                return True
            except ApiException:
                return False

        spec = lease.spec
        holder = spec.holder_identity
        duration = spec.lease_duration_seconds or self.duration
        renew = spec.renew_time
        expired = renew is None or renew + timedelta(seconds=duration) < now
        if holder != self.identity and not expired:
            return False
        transitions = spec.lease_transitions or 0
        acquire = spec.acquire_time or now
        if holder != self.identity:
            transitions += 1
            acquire = now
            log.info("taking over scheduler lease from %s", holder or "nobody")
        body = {
            "apiVersion": "coordination.k8s.io/v1",
            "kind": "Lease",
            "metadata": {
                "name": self.name,
                "namespace": self.namespace,
                "resourceVersion": lease.metadata.resource_version,  # optimistic concurrency
            },
            "spec": {
                "holderIdentity": self.identity,
                "leaseDurationSeconds": self.duration,
                "acquireTime": _micro(acquire),
                "renewTime": _micro(now),
                "leaseTransitions": transitions,
            },
        }
        try:
            self.api.replace_namespaced_lease(self.name, self.namespace, body)
            return True
        except ApiException as exc:
            if exc.status != 409:  # 409 = another replica won the race
                log.warning("cannot renew lease: %s", exc.reason)
            return False

    def release(self) -> None:
        from kubernetes.client.exceptions import ApiException

        try:
            lease = self.api.read_namespaced_lease(self.name, self.namespace)
            if lease.spec.holder_identity != self.identity:
                return
            body = {
                "apiVersion": "coordination.k8s.io/v1",
                "kind": "Lease",
                "metadata": {
                    "name": self.name,
                    "namespace": self.namespace,
                    "resourceVersion": lease.metadata.resource_version,
                },
                "spec": {
                    "holderIdentity": None,
                    "leaseDurationSeconds": self.duration,
                    "leaseTransitions": lease.spec.lease_transitions or 0,
                },
            }
            self.api.replace_namespaced_lease(self.name, self.namespace, body)
        except ApiException:
            pass


def make_elector():
    if get_settings().leader_election == "lease":
        return LeaseElector()
    return PgAdvisoryElector()
