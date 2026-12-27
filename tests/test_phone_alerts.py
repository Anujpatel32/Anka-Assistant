"""Tests for Task 4: Phone alerts (battery, disk, RAM, downloads), privacy, and cooldowns."""
from __future__ import annotations

from types import SimpleNamespace

import psutil

from agents.proactive import ProactiveAgent
from config.settings import ConfigManager
from core.alerts import PhoneAlertMonitor
from tasks.productivity import ProductivityStore


def test_phone_alerts_battery_disk_ram_and_cooldown(tmp_path, monkeypatch) -> None:
    now = {"t": 1000.0}
    dl = tmp_path / "Downloads"
    dl.mkdir()

    monkeypatch.setattr(psutil, "sensors_battery", lambda: SimpleNamespace(percent=15.0, power_plugged=False))
    monkeypatch.setattr(psutil, "disk_usage", lambda _p: SimpleNamespace(percent=95.0))
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(percent=92.0))

    mon = PhoneAlertMonitor(
        downloads_dir=dl,
        cooldown_seconds=600.0,
        clock=lambda: now["t"],
    )

    first = mon.check_once()
    assert len(first) == 3
    assert any("Battery" in a for a in first)
    assert any("Disk" in a for a in first)
    assert any("RAM" in a for a in first)

    # Immediate repeat within cooldown -> suppressed
    now["t"] += 120.0
    assert mon.check_once() == []

    # After cooldown expires -> allowed again
    now["t"] += 600.0
    again = mon.check_once()
    assert len(again) == 3


def test_finished_downloads_alert_hides_filenames_and_ignores_temp_files(tmp_path, monkeypatch) -> None:
    dl = tmp_path / "Downloads"
    dl.mkdir()
    (dl / "existing_secret_doc.pdf").write_text("old", encoding="utf-8")

    monkeypatch.setattr(psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(psutil, "disk_usage", lambda _p: SimpleNamespace(percent=40.0))
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(percent=50.0))

    mon = PhoneAlertMonitor(downloads_dir=dl, cooldown_seconds=300.0, clock=lambda: 100.0)
    # First scan establishes baseline -> no alert for pre-existing files
    assert mon.check_once() == []

    # Partial/temp download -> no alert
    (dl / "movie.mp4.crdownload").write_text("part", encoding="utf-8")
    assert mon.check_once() == []

    # Completed download -> alert without filename or path
    (dl / "confidential_payroll_2026.pdf").write_text("done", encoding="utf-8")
    alerts = mon.check_once()
    assert len(alerts) == 1
    assert "download" in alerts[0].lower()
    assert "confidential_payroll_2026.pdf" not in alerts[0]
    assert str(dl) not in alerts[0]


def test_proactive_agent_emits_phone_alerts_when_mobile_enabled(tmp_path, monkeypatch) -> None:
    cm = ConfigManager(tmp_path / "config.json")
    cm.config.privacy.proactive_mode = True
    cm.config.privacy.quiet_hours_enabled = False
    cm.config.mobile.enabled = True

    store = ProductivityStore(db_path=tmp_path / "prod.db")
    seen: list[str] = []

    monkeypatch.setattr(psutil, "sensors_battery", lambda: SimpleNamespace(percent=12.0, power_plugged=False))
    monkeypatch.setattr(psutil, "disk_usage", lambda _p: SimpleNamespace(percent=40.0))
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(percent=50.0))

    mon = PhoneAlertMonitor(downloads_dir=tmp_path / "dl", cooldown_seconds=300.0)
    agent = ProactiveAgent(cm, store, on_notify=seen.append, alert_monitor=mon)
    out = agent.check_once()

    assert len(out) == 1
    assert seen == out
    assert "Battery" in seen[0]
