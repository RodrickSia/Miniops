"""Machine specs and resource metrics reported to the platform (FR-9.1 for BYO machines)."""

import os
import platform
import socket

import psutil


def specs(docker_version: str | None = None) -> dict:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "cpu_count": psutil.cpu_count() or 1,
        "memory_mb": vm.total // (1024 * 1024),
        "disk_gb": round(disk.total / 1024**3, 1),
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "docker_version": docker_version,
    }


def collect(running_runs: int) -> dict:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    load1, load5, _ = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "memory_percent": vm.percent,
        "memory_used_mb": (vm.total - vm.available) // (1024 * 1024),
        "disk_percent": disk.percent,
        "load1": round(load1, 2),
        "load5": round(load5, 2),
        "running_runs": running_runs,
    }


def detect_address() -> str:
    """The machine's primary IPv4 address (the one used for outbound traffic)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
