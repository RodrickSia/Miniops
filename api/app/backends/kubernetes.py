"""Serverless backend (spec 3.2, D8): Kubernetes Jobs and Deployments in a namespace per project.

Each project namespace gets a ResourceQuota, a LimitRange, a deny-by-default NetworkPolicy (egress only to
DNS, the platform namespace and the public internet; no cloud metadata, no other pods) and a `runner`
service account with no Kubernetes API token.
"""

import logging
from collections.abc import Iterator
from datetime import UTC, datetime

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from app.backends.base import (
    PHASE_FAILED,
    PHASE_MISSING,
    PHASE_PENDING,
    PHASE_RUNNING,
    PHASE_SUCCEEDED,
    BackendStatus,
    DeploymentStatus,
    RunPayload,
)
from app.backends.kube import load_kube_config
from app.config import SIZE_TIERS, get_settings
from app.models.runs import KIND_BUILD, KIND_NOTEBOOK, KIND_TERRAFORM

log = logging.getLogger(__name__)

LABEL_MANAGED = "minibricks.io/managed"
LABEL_PROJECT = "minibricks.io/project"
LABEL_RUN = "minibricks.io/run-id"
LABEL_KIND = "minibricks.io/kind"
LABEL_DEPLOYMENT = "minibricks.io/deployment"

BLOCKED_EGRESS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.169.254/32"]


def otlp_egress(s) -> list[dict]:
    """Egress to the trace collector's pods on its OTLP port only, when jobs and endpoints send traces."""
    if not s.runner_otlp_endpoint:
        return []
    return [
        {
            "to": [
                {
                    "namespaceSelector": {
                        "matchLabels": {"kubernetes.io/metadata.name": s.monitoring_namespace}
                    },
                    "podSelector": {"matchLabels": dict(s.otlp_collector_labels)},
                }
            ],
            "ports": [{"protocol": "TCP", "port": s.otlp_collector_port}],
        }
    ]


FATAL_WAIT_REASONS = {"ErrImagePull", "ImagePullBackOff", "InvalidImageName", "CreateContainerConfigError"}
FATAL_WAIT_GRACE_SECONDS = 180
NOTEBOOK_PORT = 8888
SERVING_PORT = 8080


def short_id(run_id: str) -> str:
    return run_id.replace("-", "")[:12]


def resource_name(kind: str, run_id: str) -> str:
    prefix = {KIND_NOTEBOOK: "nb", KIND_BUILD: "build", KIND_TERRAFORM: "tf"}.get(kind, "run")
    return f"{prefix}-{short_id(run_id)}"


class KubernetesBackend:
    name = "kubernetes"

    def __init__(self) -> None:
        load_kube_config()
        self.settings = get_settings()
        self.core = client.CoreV1Api()
        self.batch = client.BatchV1Api()
        self.apps = client.AppsV1Api()
        self.net = client.NetworkingV1Api()
        self.custom = client.CustomObjectsApi()
        self._ensured: set[str] = set()

    # ------------------------------------------------------------------------------------------
    # project namespaces
    # ------------------------------------------------------------------------------------------

    def namespace(self, slug: str) -> str:
        return f"{self.settings.namespace_prefix}{slug}"

    def _create_or_replace(self, create, read, replace, namespace: str, body: dict) -> None:
        name = body["metadata"]["name"]
        try:
            create(namespace, body)
        except ApiException as exc:
            if exc.status != 409:
                raise
            current = read(name, namespace)
            body["metadata"]["resourceVersion"] = current.metadata.resource_version
            replace(name, namespace, body)

    def ensure_project(self, slug: str) -> str:
        ns = self.namespace(slug)
        if ns in self._ensured:
            return ns
        s = self.settings
        labels = {LABEL_MANAGED: "true", LABEL_PROJECT: slug}
        try:
            self.core.create_namespace({"metadata": {"name": ns, "labels": labels}})
        except ApiException as exc:
            if exc.status != 409:
                raise
        self._create_or_replace(
            self.core.create_namespaced_resource_quota,
            self.core.read_namespaced_resource_quota,
            self.core.replace_namespaced_resource_quota,
            ns,
            {
                "metadata": {"name": "project-quota", "labels": labels},
                "spec": {
                    "hard": {
                        "requests.cpu": s.project_quota_cpu,
                        "requests.memory": s.project_quota_memory,
                        "pods": s.project_quota_pods,
                        "persistentvolumeclaims": "20",
                    }
                },
            },
        )
        self._create_or_replace(
            self.core.create_namespaced_limit_range,
            self.core.read_namespaced_limit_range,
            self.core.replace_namespaced_limit_range,
            ns,
            {
                "metadata": {"name": "defaults", "labels": labels},
                "spec": {
                    "limits": [
                        {
                            "type": "Container",
                            "default": {"cpu": "1", "memory": "2Gi"},
                            "defaultRequest": {"cpu": "250m", "memory": "512Mi"},
                            "max": {"cpu": "4", "memory": "8Gi"},
                        }
                    ]
                },
            },
        )
        platform_ns = {
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": s.platform_namespace}}
        }
        for policy in (
            {
                "metadata": {"name": "default-deny", "labels": labels},
                "spec": {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]},
            },
            {
                "metadata": {"name": "allow-egress", "labels": labels},
                "spec": {
                    "podSelector": {},
                    "policyTypes": ["Egress"],
                    "egress": [
                        {
                            "to": [
                                {
                                    "namespaceSelector": {
                                        "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                                    },
                                    "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
                                }
                            ],
                            "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}],
                        },
                        {"to": [platform_ns]},
                        *otlp_egress(s),
                        {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": BLOCKED_EGRESS}}]},
                    ],
                },
            },
            {
                "metadata": {"name": "allow-ingress-from-platform", "labels": labels},
                "spec": {
                    "podSelector": {},
                    "policyTypes": ["Ingress"],
                    "ingress": [
                        {
                            "from": [
                                platform_ns,
                                {"namespaceSelector": {"matchLabels": {"minibricks.io/ingress": "true"}}},
                                # Prometheus scrapes the endpoints' /metrics (FR-8.4)
                                {
                                    "namespaceSelector": {
                                        "matchLabels": {"kubernetes.io/metadata.name": s.monitoring_namespace}
                                    }
                                },
                            ]
                        }
                    ],
                },
            },
        ):
            self._create_or_replace(
                self.net.create_namespaced_network_policy,
                self.net.read_namespaced_network_policy,
                self.net.replace_namespaced_network_policy,
                ns,
                policy,
            )
        try:
            self.core.create_namespaced_service_account(
                ns, {"metadata": {"name": "runner", "labels": labels}, "automountServiceAccountToken": False}
            )
        except ApiException as exc:
            if exc.status != 409:
                raise
        self._ensure_pod_identity(ns)
        self._ensured.add(ns)
        return ns

    def _ensure_pod_identity(self, ns: str) -> None:
        """EKS only: give the namespace's runner service account the namespace-scoped runner role (D21)."""
        s = self.settings
        if not (s.eks_cluster_name and s.runner_role_arn):
            return
        import boto3

        eks = boto3.client("eks", region_name=s.s3_region)
        try:
            eks.create_pod_identity_association(
                clusterName=s.eks_cluster_name,
                namespace=ns,
                serviceAccount="runner",
                roleArn=s.runner_role_arn,
            )
        except eks.exceptions.ResourceInUseException:
            pass
        except Exception:
            log.exception("could not create the Pod Identity association for %s", ns)

    def delete_project(self, ns: str) -> None:
        try:
            self.core.delete_namespace(ns)
        except ApiException as exc:
            if exc.status != 404:
                raise
        self._ensured.discard(ns)

    def list_project_namespaces(self) -> list[str]:
        items = self.core.list_namespace(label_selector=f"{LABEL_MANAGED}=true").items
        return [n.metadata.name for n in items]

    # ------------------------------------------------------------------------------------------
    # runs (Jobs)
    # ------------------------------------------------------------------------------------------

    def _placement(self, kind: str, slug: str) -> tuple[str, str]:
        """Builds and Terraform runs are platform work: they run in the platform namespace with their
        own Pod Identity roles. Everything else runs in the project's namespace."""
        if kind == KIND_BUILD:
            return self.settings.platform_namespace, self.settings.kaniko_service_account
        if kind == KIND_TERRAFORM:
            return self.settings.platform_namespace, self.settings.terraform_service_account
        return self.ensure_project(slug), "runner"

    def submit(self, payload: RunPayload, slug: str) -> str:
        ns, service_account = self._placement(payload.kind, slug)
        name = resource_name(payload.kind, payload.run_id)
        labels = {
            LABEL_MANAGED: "true",
            LABEL_PROJECT: slug,
            LABEL_RUN: payload.run_id,
            LABEL_KIND: payload.kind,
        }
        secret_name = f"{name}-env"
        self.core.create_namespaced_secret(
            ns,
            {
                "metadata": {"name": secret_name, "labels": labels},
                "type": "Opaque",
                "stringData": payload.secret_env,
            },
        )
        tier = SIZE_TIERS.get(payload.size, SIZE_TIERS["small"])
        platform_job = payload.kind in (KIND_BUILD, KIND_TERRAFORM)
        container = {
            "name": "main",
            "image": payload.image,
            "imagePullPolicy": self.settings.image_pull_policy,
            "command": payload.command,
            "env": [{"name": k, "value": v} for k, v in payload.env.items()],
            "envFrom": [{"secretRef": {"name": secret_name}}],
            "resources": {
                "requests": {"cpu": tier["request_cpu"], "memory": tier["request_memory"]},
                "limits": {"cpu": str(payload.cpu), "memory": f"{payload.memory_mb}Mi"},
            },
            "terminationMessagePolicy": "FallbackToLogsOnError",
        }
        volumes: list[dict] = [{"name": "tmp", "emptyDir": {}}]
        mounts: list[dict] = [{"name": "tmp", "mountPath": "/tmp"}]
        pod_spec: dict = {
            "restartPolicy": "Never",
            "serviceAccountName": service_account,
            "enableServiceLinks": False,
            "containers": [container],
            "volumes": volumes,
        }
        if platform_job:
            container["terminationMessagePath"] = "/dev/termination-log"
        else:
            pod_spec["automountServiceAccountToken"] = False
            pod_spec["securityContext"] = {
                "runAsNonRoot": True,
                "runAsUser": 1000,
                "runAsGroup": 1000,
                "fsGroup": 1000,
                "seccompProfile": {"type": "RuntimeDefault"},
            }
            container["securityContext"] = {
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"]},
            }
            container["workingDir"] = "/workspace"
            claim = payload.extra.get("workspace_claim")
            if claim:
                self._ensure_workspace_claim(ns, claim, labels)
                volumes.append({"name": "workspace", "persistentVolumeClaim": {"claimName": claim}})
            else:
                volumes.append({"name": "workspace", "emptyDir": {}})
            mounts.append({"name": "workspace", "mountPath": "/workspace"})
        container["volumeMounts"] = mounts

        backoff = 0
        if payload.kind == KIND_NOTEBOOK:
            pod_spec["restartPolicy"] = "OnFailure"
            backoff = 3
            container["ports"] = [{"containerPort": NOTEBOOK_PORT, "name": "http"}]
            container["readinessProbe"] = {"tcpSocket": {"port": NOTEBOOK_PORT}, "periodSeconds": 5}
        job = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": name, "namespace": ns, "labels": labels},
            "spec": {
                "backoffLimit": backoff,
                "ttlSecondsAfterFinished": 3600,
                "template": {"metadata": {"labels": labels}, "spec": pod_spec},
            },
        }
        if payload.extra.get("timeout_seconds"):
            job["spec"]["activeDeadlineSeconds"] = int(payload.extra["timeout_seconds"])
        created = self.batch.create_namespaced_job(ns, job)
        owner = [
            {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "name": name,
                "uid": created.metadata.uid,
                "blockOwnerDeletion": False,
            }
        ]
        self.core.patch_namespaced_secret(secret_name, ns, {"metadata": {"ownerReferences": owner}})
        if payload.kind == KIND_NOTEBOOK:
            self.core.create_namespaced_service(
                ns,
                {
                    "metadata": {"name": name, "labels": labels, "ownerReferences": owner},
                    "spec": {
                        "selector": {LABEL_RUN: payload.run_id},
                        "ports": [{"name": "http", "port": NOTEBOOK_PORT, "targetPort": NOTEBOOK_PORT}],
                    },
                },
            )
        return name

    def _ensure_workspace_claim(self, ns: str, claim: str, labels: dict) -> None:
        body: dict = {
            "metadata": {
                "name": claim,
                "labels": {LABEL_MANAGED: "true", LABEL_PROJECT: labels[LABEL_PROJECT]},
            },
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "resources": {"requests": {"storage": self.settings.workspace_volume_size}},
            },
        }
        if self.settings.storage_class:
            body["spec"]["storageClassName"] = self.settings.storage_class
        try:
            self.core.create_namespaced_persistent_volume_claim(ns, body)
        except ApiException as exc:
            if exc.status != 409:
                raise

    def _run_namespace(self, kind: str, slug: str) -> str:
        if kind in (KIND_BUILD, KIND_TERRAFORM):
            return self.settings.platform_namespace
        return self.namespace(slug)

    def _latest_pod(self, ns: str, job_name: str):
        pods = self.core.list_namespaced_pod(ns, label_selector=f"job-name={job_name}").items
        if not pods:
            return None
        return max(pods, key=lambda p: p.metadata.creation_timestamp)

    def status(self, kind: str, ref: str, slug: str) -> BackendStatus:
        ns = self._run_namespace(kind, slug)
        try:
            job = self.batch.read_namespaced_job_status(ref, ns)
        except ApiException as exc:
            if exc.status == 404:
                return BackendStatus(PHASE_MISSING, message="The run's Kubernetes Job no longer exists.")
            raise
        pod = self._latest_pod(ns, ref)
        out = BackendStatus(PHASE_PENDING, started_at=job.status.start_time)
        terminated = None
        if pod is not None:
            for cs in pod.status.container_statuses or []:
                if cs.image_id and "@sha256:" in cs.image_id:
                    out.image_digest = "sha256:" + cs.image_id.split("@sha256:")[-1]
                if cs.state.terminated is not None:
                    terminated = cs.state.terminated
                elif cs.state.waiting is not None and cs.state.waiting.reason:
                    reason = cs.state.waiting.reason
                    out.message = f"{reason}: {cs.state.waiting.message or ''}".strip(": ")
                    age = (datetime.now(UTC) - pod.metadata.creation_timestamp).total_seconds()
                    if reason in FATAL_WAIT_REASONS and age > FATAL_WAIT_GRACE_SECONDS:
                        out.phase = PHASE_FAILED
                        out.finished_at = datetime.now(UTC)
                        return out
            if pod.status.phase == "Pending" and not out.message:
                for cond in pod.status.conditions or []:
                    if cond.type == "PodScheduled" and cond.status == "False":
                        out.message = f"Waiting for capacity: {cond.message}"
        if terminated is not None:
            out.exit_code = terminated.exit_code
            if kind == KIND_BUILD and terminated.exit_code == 0 and terminated.message:
                out.image_digest = terminated.message.strip()
        conditions = {c.type: c for c in (job.status.conditions or []) if c.status == "True"}
        if job.status.succeeded:
            out.phase = PHASE_SUCCEEDED
            out.exit_code = 0 if out.exit_code is None else out.exit_code
            out.finished_at = job.status.completion_time or datetime.now(UTC)
        elif "Failed" in conditions:
            out.phase = PHASE_FAILED
            cond = conditions["Failed"]
            out.message = out.message or f"{cond.reason}: {cond.message}"
            out.finished_at = cond.last_transition_time or datetime.now(UTC)
        elif pod is not None and pod.status.phase == "Running":
            ready = all(cs.ready for cs in pod.status.container_statuses or [])
            if kind != KIND_NOTEBOOK or ready:
                out.phase = PHASE_RUNNING
                out.message = None
        return out

    def cancel(self, kind: str, ref: str, slug: str) -> None:
        ns = self._run_namespace(kind, slug)
        try:
            self.batch.delete_namespaced_job(ref, ns, propagation_policy="Background")
        except ApiException as exc:
            if exc.status != 404:
                raise

    def read_logs(self, kind: str, ref: str, slug: str, follow: bool = False) -> Iterator[str]:
        ns = self._run_namespace(kind, slug)
        pod = self._latest_pod(ns, ref)
        if pod is None:
            return
        try:
            if not follow:
                text = self.core.read_namespaced_pod_log(pod.metadata.name, ns, container="main")
                yield from text.splitlines()
                return
            resp = self.core.read_namespaced_pod_log(
                pod.metadata.name, ns, container="main", follow=True, _preload_content=False
            )
            buffer = ""
            for chunk in resp.stream(1024):
                buffer += chunk.decode(errors="replace")
                *lines, buffer = buffer.split("\n")
                yield from lines
            if buffer:
                yield buffer
        except ApiException as exc:
            if exc.status not in (400, 404):  # container not started yet / pod gone
                raise

    def notebook_upstream(self, ref: str, slug: str) -> str:
        return f"http://{ref}.{self.namespace(slug)}.svc.cluster.local:{NOTEBOOK_PORT}"

    # ------------------------------------------------------------------------------------------
    # serving (Deployments)
    # ------------------------------------------------------------------------------------------

    def apply_deployment(
        self, slug: str, name: str, payload: RunPayload, replicas: int, revision: int
    ) -> None:
        ns = self.ensure_project(slug)
        resource = f"serve-{name}"
        labels = {LABEL_MANAGED: "true", LABEL_PROJECT: slug, LABEL_DEPLOYMENT: name}
        tier = SIZE_TIERS.get(payload.size, SIZE_TIERS["small"])
        secret = {
            "metadata": {"name": f"{resource}-env", "labels": labels},
            "type": "Opaque",
            "stringData": payload.secret_env,
        }
        self._create_or_replace(
            self.core.create_namespaced_secret,
            self.core.read_namespaced_secret,
            self.core.replace_namespaced_secret,
            ns,
            secret,
        )
        pod_labels = {
            **labels,
            "app.kubernetes.io/name": resource,
            # Prometheus copies this into a model_version label, so each version's traffic can be told apart
            "minibricks.io/model-version": str(payload.env.get("MB_MODEL_VERSION", "")),
        }
        annotations = {
            "minibricks.io/revision": str(revision),
            "prometheus.io/scrape": "true",
            "prometheus.io/port": str(SERVING_PORT),
        }
        body = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": resource, "namespace": ns, "labels": labels, "annotations": annotations},
            "spec": {
                "replicas": replicas,
                "revisionHistoryLimit": 5,
                "progressDeadlineSeconds": 300,
                "selector": {"matchLabels": {LABEL_DEPLOYMENT: name}},
                "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
                "template": {
                    "metadata": {"labels": pod_labels, "annotations": annotations},
                    "spec": {
                        "serviceAccountName": "runner",
                        "automountServiceAccountToken": False,
                        "enableServiceLinks": False,
                        "securityContext": {
                            "runAsNonRoot": True,
                            "runAsUser": 1000,
                            "runAsGroup": 1000,
                            "seccompProfile": {"type": "RuntimeDefault"},
                        },
                        "topologySpreadConstraints": [
                            {
                                "maxSkew": 1,
                                "topologyKey": "topology.kubernetes.io/zone",
                                "whenUnsatisfiable": "ScheduleAnyway",
                                "labelSelector": {"matchLabels": {LABEL_DEPLOYMENT: name}},
                            }
                        ],
                        "containers": [
                            {
                                "name": "model",
                                "image": payload.image,
                                "imagePullPolicy": self.settings.image_pull_policy,
                                "command": payload.command,
                                "ports": [{"containerPort": SERVING_PORT, "name": "http"}],
                                "env": [{"name": k, "value": v} for k, v in payload.env.items()],
                                "envFrom": [{"secretRef": {"name": f"{resource}-env"}}],
                                "resources": {
                                    "requests": {
                                        "cpu": tier["request_cpu"],
                                        "memory": tier["request_memory"],
                                    },
                                    "limits": {"cpu": str(payload.cpu), "memory": f"{payload.memory_mb}Mi"},
                                },
                                "startupProbe": {
                                    "httpGet": {"path": "/health", "port": SERVING_PORT},
                                    "periodSeconds": 5,
                                    "failureThreshold": 60,
                                },
                                "readinessProbe": {
                                    "httpGet": {"path": "/ready", "port": SERVING_PORT},
                                    "periodSeconds": 5,
                                },
                                "livenessProbe": {
                                    "httpGet": {"path": "/health", "port": SERVING_PORT},
                                    "periodSeconds": 10,
                                },
                                "securityContext": {
                                    "allowPrivilegeEscalation": False,
                                    "capabilities": {"drop": ["ALL"]},
                                },
                                "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                            }
                        ],
                        "volumes": [{"name": "tmp", "emptyDir": {}}],
                    },
                },
            },
        }
        self._create_or_replace(
            self.apps.create_namespaced_deployment,
            self.apps.read_namespaced_deployment,
            self.apps.replace_namespaced_deployment,
            ns,
            body,
        )
        service = {
            "metadata": {"name": resource, "labels": labels},
            "spec": {
                "selector": {LABEL_DEPLOYMENT: name},
                "ports": [{"name": "http", "port": SERVING_PORT, "targetPort": SERVING_PORT}],
            },
        }
        try:
            self.core.create_namespaced_service(ns, service)
        except ApiException as exc:
            if exc.status != 409:
                raise
        if self.settings.serving_ingress_enabled:
            ingress = {
                "metadata": {"name": resource, "labels": labels},
                "spec": {
                    "ingressClassName": self.settings.ingress_class,
                    "rules": [
                        {
                            "http": {
                                "paths": [
                                    {
                                        "path": f"/serving/{slug}/{name}",
                                        "pathType": "Prefix",
                                        "backend": {
                                            "service": {"name": resource, "port": {"number": SERVING_PORT}}
                                        },
                                    }
                                ]
                            }
                        }
                    ],
                },
            }
            self._create_or_replace(
                self.net.create_namespaced_ingress,
                self.net.read_namespaced_ingress,
                self.net.replace_namespaced_ingress,
                ns,
                ingress,
            )

    def deployment_status(self, slug: str, name: str) -> DeploymentStatus:
        ns = self.namespace(slug)
        try:
            dep = self.apps.read_namespaced_deployment_status(f"serve-{name}", ns)
        except ApiException as exc:
            if exc.status == 404:
                return DeploymentStatus("missing")
            raise
        desired = dep.spec.replicas or 0
        st = dep.status
        ready = st.ready_replicas or 0
        for cond in st.conditions or []:
            if cond.type == "Progressing" and cond.reason == "ProgressDeadlineExceeded":
                return DeploymentStatus("failed", ready, desired, cond.message)
        observed = (st.observed_generation or 0) >= (dep.metadata.generation or 0)
        settled = (st.updated_replicas or 0) == desired and (st.replicas or 0) == desired
        if observed and settled and (st.available_replicas or 0) == desired:
            return DeploymentStatus("ready", ready, desired)
        message = None
        pods = self.core.list_namespaced_pod(ns, label_selector=f"{LABEL_DEPLOYMENT}={name}").items
        for pod in pods:
            for cs in pod.status.container_statuses or []:
                if cs.state.waiting and cs.state.waiting.reason in FATAL_WAIT_REASONS | {"CrashLoopBackOff"}:
                    message = f"{cs.state.waiting.reason}: {cs.state.waiting.message or ''}".strip(": ")
        return DeploymentStatus("deploying", ready, desired, message)

    def delete_deployment(self, slug: str, name: str) -> None:
        ns = self.namespace(slug)
        resource = f"serve-{name}"
        for delete in (
            self.apps.delete_namespaced_deployment,
            self.core.delete_namespaced_service,
            self.core.delete_namespaced_secret,
            self.net.delete_namespaced_ingress,
        ):
            try:
                delete(
                    resource if delete is not self.core.delete_namespaced_secret else f"{resource}-env", ns
                )
            except ApiException as exc:
                if exc.status != 404:
                    raise

    # ------------------------------------------------------------------------------------------
    # project alert rules (FR-9.4)
    # ------------------------------------------------------------------------------------------

    _ALERT_OBJECTS = (
        ("monitoring.coreos.com", "v1", "prometheusrules"),
        ("monitoring.coreos.com", "v1alpha1", "alertmanagerconfigs"),
    )

    def apply_alerting(
        self, slug: str, prometheus_rule: dict, alertmanager_config: dict, secret: dict
    ) -> None:
        ns = self.ensure_project(slug)
        self._create_or_replace(
            self.core.create_namespaced_secret,
            self.core.read_namespaced_secret,
            self.core.replace_namespaced_secret,
            ns,
            secret,
        )
        for (group, version, plural), body in zip(
            self._ALERT_OBJECTS, (prometheus_rule, alertmanager_config), strict=True
        ):
            name = body["metadata"]["name"]
            try:
                self.custom.create_namespaced_custom_object(group, version, ns, plural, body)
            except ApiException as exc:
                if exc.status != 409:
                    raise
                current = self.custom.get_namespaced_custom_object(group, version, ns, plural, name)
                body["metadata"]["resourceVersion"] = current["metadata"]["resourceVersion"]
                self.custom.replace_namespaced_custom_object(group, version, ns, plural, name, body)

    def delete_alerting(self, slug: str) -> None:
        ns = self.namespace(slug)
        for group, version, plural in self._ALERT_OBJECTS:
            try:
                self.custom.delete_namespaced_custom_object(group, version, ns, plural, "mb-alerts")
            except ApiException as exc:
                if exc.status != 404:
                    raise
        try:
            self.core.delete_namespaced_secret("mb-alert-targets", ns)
        except ApiException as exc:
            if exc.status != 404:
                raise

    def deployment_upstream(self, slug: str, name: str) -> str:
        return f"http://serve-{name}.{self.namespace(slug)}.svc.cluster.local:{SERVING_PORT}"
