"""Lightweight system and process resource monitoring."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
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


def get_pc_status_details(top_n: int = 5, disk_path: str = "/") -> dict[str, Any]:
    """Collect CPU, RAM, disk, battery, and top apps (app names & usage only, no paths/cmdlines)."""
    vm = psutil.virtual_memory()
    sys_cpu = round(float(psutil.cpu_percent(interval=None)), 1)

    disk_pct = 0.0
    disk_free_gb = 0.0
    try:
        d = psutil.disk_usage(disk_path)
        disk_pct = round(float(d.percent), 1)
        disk_free_gb = round(d.free / (1024 ** 3), 1)
    except Exception:
        pass

    bat_pct: int | None = None
    bat_plugged: bool | None = None
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            bat_pct = int(bat.percent)
            bat_plugged = bool(bat.power_plugged)
    except Exception:
        pass

    apps_by_name: dict[str, dict[str, float]] = {}
    try:
        for proc in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
            info = proc.info or {}
            raw_name = str(info.get("name") or "").strip()
            if not raw_name or raw_name.lower() in ("system idle process", "idle", "system"):
                continue
            app_name = Path(raw_name).name  # Strip any directory path if ever present
            mem_info = info.get("memory_info")
            rss_mb = (mem_info.rss / (1024 * 1024)) if mem_info is not None else 0.0
            cpu_pct = float(info.get("cpu_percent") or 0.0)
            agg = apps_by_name.setdefault(app_name, {"ram_mb": 0.0, "cpu_percent": 0.0})
            agg["ram_mb"] += rss_mb
            agg["cpu_percent"] += cpu_pct
    except Exception:
        pass

    top_apps = sorted(
        (
            {
                "name": name,
                "ram_mb": round(vals["ram_mb"], 1),
                "cpu_percent": round(vals["cpu_percent"], 1),
            }
            for name, vals in apps_by_name.items()
        ),
        key=lambda item: (item["ram_mb"], item["cpu_percent"]),
        reverse=True,
    )[: max(1, int(top_n))]

    return {
        "cpu_percent": sys_cpu,
        "ram_percent": round(float(vm.percent), 1),
        "ram_used_gb": round(vm.used / (1024 ** 3), 1),
        "ram_total_gb": round(vm.total / (1024 ** 3), 1),
        "disk_percent": disk_pct,
        "disk_free_gb": disk_free_gb,
        "battery_percent": bat_pct,
        "battery_plugged": bat_plugged,
        "top_apps": top_apps,
    }
