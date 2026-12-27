"""Tests for Task 1: Health check diagnostics and Settings Health tab."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from config.settings import ConfigManager
from core import health
from interface.settings_dialog import SettingsDialog
from security.credentials import CredentialStore


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def test_health_check_reports_all_subsystems_without_secrets(tmp_path, monkeypatch) -> None:
    cm = ConfigManager(tmp_path / "config.json")
    cm.config.mobile.enabled = True
    cm.config.mobile.port = 8765

    fake_secret = "nvapi-SUPERSECRETVALUE12345"
    monkeypatch.setattr(CredentialStore, "get_nvidia_api_key", staticmethod(lambda: fake_secret))
    monkeypatch.setattr(CredentialStore, "get_groq_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(health, "is_gmail_configured", lambda: True)
    monkeypatch.setattr(health, "has_oauth_client_file", lambda: True)

    fake_sd = type("FakeSD", (), {"query_devices": staticmethod(lambda: [{"name": "Built-in Mic", "max_input_channels": 2}])})
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    report = health.run_health_check(cm, probe_network=False, probe_local=False)

    assert report.microphone.ok is True
    assert report.ai_provider.ok is True
    assert fake_secret not in report.ai_provider.detail
    assert fake_secret not in report.ai_provider.status
    assert report.gmail.ok is True
    assert report.gmail.status == "Connected"
    assert report.phone_link.ok is True
    assert "8765" in report.phone_link.detail


def test_health_check_handles_missing_mic_key_gmail_and_disabled_phone(tmp_path, monkeypatch) -> None:
    cm = ConfigManager(tmp_path / "config.json")
    cm.config.mobile.enabled = False

    monkeypatch.setattr(CredentialStore, "get_nvidia_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(health, "is_gmail_configured", lambda: False)
    monkeypatch.setattr(health, "has_oauth_client_file", lambda: False)

    fake_sd = type("FakeSD", (), {"query_devices": staticmethod(lambda: [{"name": "Speakers", "max_input_channels": 0}])})
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    report = health.run_health_check(cm, probe_network=False, probe_local=False)

    assert report.microphone.ok is False
    assert report.ai_provider.ok is False
    assert report.gmail.ok is False
    assert report.phone_link.ok is False
    assert report.phone_link.status == "Disabled"


def test_settings_dialog_includes_health_tab(tmp_path, monkeypatch) -> None:
    _app()
    cm = ConfigManager(tmp_path / "config.json")
    monkeypatch.setattr(CredentialStore, "get_nvidia_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_groq_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_or_create_mobile_token", classmethod(lambda cls: "test-tok"))

    dlg = SettingsDialog(cm)
    tab_titles = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
    assert "Health" in tab_titles
    assert dlg._lbl_health_mic.text() != "-"
    assert dlg._lbl_health_ai.text() != "-"
    assert dlg._lbl_health_gmail.text() != "-"
    assert dlg._lbl_health_phone.text() != "-"
    dlg.close()
