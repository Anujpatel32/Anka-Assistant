"""Lightweight system and process resource monitoring."""
from __future__ import annotations

from dataclasses import dataclass
import psutil


@dataclass(frozen=True)
class ResourceSnapshot:
    process_ram_mb: float
    process_cpu_percent: float
    system_ram_percent: float
    system_cpu_percent: float


_PROC = psutil.Process()


def get_resource_snapshot() -> ResourceSnapshot:
    mem_mb = _PROC.memory_info().rss / (1024 * 1024)
    proc_cpu = _PROC.cpu_percent(interval=None)
    sys_mem = psutil.virtual_memory().percent
    sys_cpu = psutil.cpu_percent(interval=None)
    return ResourceSnapshot(
        process_ram_mb=round(mem_mb, 1),
        process_cpu_percent=round(proc_cpu, 1),
        system_ram_percent=round(sys_mem, 1),
        system_cpu_percent=round(sys_cpu, 1),
    )
