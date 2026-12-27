"""Rate-limited, privacy-safe PC system and download alerts for the phone companion."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

import psutil

_TEMP_DOWNLOAD_SUFFIXES = {".crdownload", ".part", ".tmp", ".opdownload", ".download"}


class PhoneAlertMonitor:
    """Checks battery, disk, RAM, and completed downloads without exposing private details."""

    def __init__(
        self,
        downloads_dir: Path | None = None,
        disk_path: str | Path = "/",
        battery_threshold: float = 20.0,
        disk_threshold: float = 90.0,
        ram_threshold: float = 90.0,
        cooldown_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._downloads_dir = downloads_dir or (Path.home() / "Downloads")
        self._disk_path = str(disk_path)
        self._battery_threshold = battery_threshold
        self._disk_threshold = disk_threshold
        self._ram_threshold = ram_threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._last_sent: dict[str, float] = {}
        self._known_downloads: set[str] | None = None

    def _can_emit(self, key: str) -> bool:
        now = self._clock()
        last = self._last_sent.get(key)
        if last is not None and (now - last) < self._cooldown:
            return False
        self._last_sent[key] = now
        return True

    def _scan_completed_downloads(self) -> set[str]:
        if not self._downloads_dir.exists() or not self._downloads_dir.is_dir():
            return set()
        completed: set[str] = set()
        try:
            for p in self._downloads_dir.iterdir():
                if p.is_file() and p.suffix.lower() not in _TEMP_DOWNLOAD_SUFFIXES:
                    completed.add(p.name)
        except Exception:
            return set()
        return completed

    def check_once(self) -> list[str]:
        """Return privacy-safe alert strings, respecting per-alert repeat cooldowns."""
        alerts: list[str] = []

        # 1. Low battery (unplugged)
        try:
            bat = psutil.sensors_battery()
            if bat is not None and not bat.power_plugged and bat.percent <= self._battery_threshold:
                if self._can_emit("low_battery"):
                    alerts.append(f"PC Alert: Battery is low ({int(bat.percent)}%).")
        except Exception:
            pass

        # 2. Full disk
        try:
            disk = psutil.disk_usage(self._disk_path)
            if disk.percent >= self._disk_threshold and self._can_emit("full_disk"):
                alerts.append(f"PC Alert: Disk space is almost full ({int(disk.percent)}% used).")
        except Exception:
            pass

        # 3. High RAM
        try:
            ram = psutil.virtual_memory()
            if ram.percent >= self._ram_threshold and self._can_emit("high_ram"):
                alerts.append(f"PC Alert: Memory (RAM) usage is high ({int(ram.percent)}%).")
        except Exception:
            pass

        # 4. Finished downloads (baseline on first scan; never include filenames)
        current_files = self._scan_completed_downloads()
        if self._known_downloads is None:
            self._known_downloads = current_files
        else:
            new_files = current_files - self._known_downloads
            self._known_downloads = current_files
            if new_files and self._can_emit("download_finished"):
                count = len(new_files)
                label = "A download" if count == 1 else f"{count} downloads"
                alerts.append(f"PC Alert: {label} finished.")

        return alerts
