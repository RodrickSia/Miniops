"""Execution backend registry.

The serverless backend is Kubernetes (EKS in AWS, kind locally). BYO machines need no backend object:
their agents pull work from the queue (see app.routers.agent).
"""

from app.config import get_settings

_backend = None
_resolved = False


def get_serverless_backend():
    """Return the serverless backend, or None when the platform runs without Kubernetes."""
    global _backend, _resolved
    if not _resolved:
        if get_settings().execution_backend == "kubernetes":
            from app.backends.kubernetes import KubernetesBackend

            _backend = KubernetesBackend()
        _resolved = True
    return _backend


def set_serverless_backend(backend) -> None:
    """Used by tests to plug in a fake backend."""
    global _backend, _resolved
    _backend = backend
    _resolved = True
