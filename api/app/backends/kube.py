"""Kubernetes client configuration (in-cluster on EKS, kubeconfig for local development)."""

from functools import lru_cache


@lru_cache
def load_kube_config() -> None:
    from kubernetes import config

    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
