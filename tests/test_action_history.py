"""Tests for Task 2: Action history audit log, secret/message redaction, and History UI."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ai.tools import ToolDefinition, ToolRegistry
from config.settings import ConfigManager
from interface.settings_dialog import SettingsDialog
from security.audit import ActionHistoryStore, sanitize_audit_summary
from security.credentials import CredentialStore
from security.permissions import ActionRequest, PermissionManager, RiskLevel


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def test_audit_redacts_keys_tokens_and_message_contents() -> None:
    s1 = sanitize_audit_summary("send_whatsapp", "To: Mummy | Message: secret OTP 998877")
    assert "998877" not in s1
    assert "Mummy" in s1

    s2 = sanitize_audit_summary("send_email", "To: boss@example.com | Subject: Status\nConfidential body text")
    assert "Confidential body text" not in s2
    assert "boss@example.com" in s2

    s3 = sanitize_audit_summary("run_powershell", "echo nvapi-1234567890abcdef Bearer tok_secret123")
    assert "nvapi-1234567890abcdef" not in s3
    assert "tok_secret123" not in s3
    assert "[REDACTED]" in s3


def test_permission_manager_records_local_and_remote_decisions(tmp_path) -> None:
    store = ActionHistoryStore(db_path=tmp_path / "audit.db")
    pm = PermissionManager(confirm_callback=lambda _r: True, audit_store=store)

    assert pm.authorize(ActionRequest("open_app", "Open Notepad", RiskLevel.LOW, target="notepad", origin="local")) is True
    assert pm.authorize(ActionRequest("delete_path", "Delete file", RiskLevel.HIGH, target="a.txt", origin="remote")) is False
    assert pm.authorize(ActionRequest("send_email", "Send email", RiskLevel.HIGH, target="To: a@b.com\nHi there", origin="local")) is True

    entries = store.list_recent(limit=10)
    assert len(entries) == 3
    # Newest first
    assert entries[0].action_name == "send_email"
    assert entries[0].origin == "PC"
    assert entries[0].approved is True
    assert "Hi there" not in entries[0].summary

    assert entries[1].action_name == "delete_path"
    assert entries[1].origin == "Phone"
    assert entries[1].approved is False

    assert entries[2].action_name == "open_app"
    assert entries[2].origin == "PC"
    assert entries[2].approved is True


def test_new_tool_with_allow_remote_false_is_blocked_from_phone(tmp_path) -> None:
    store = ActionHistoryStore(db_path=tmp_path / "audit.db")
    pm = PermissionManager(audit_store=store)
    reg = ToolRegistry(pm)
    reg.register(
        ToolDefinition(
            "view_action_history",
            "View recent actions",
            RiskLevel.LOW,
            lambda: "ok",
            allow_remote=False,
        )
    )

    assert reg.execute("view_action_history", origin="local") == "ok"
    try:
        reg.execute("view_action_history", origin="remote")
        assert False, "Expected PermissionError for non-allowlisted remote tool"
    except PermissionError:
        pass


def test_settings_dialog_history_tab_renders_entries(tmp_path, monkeypatch) -> None:
    _app()
    cm = ConfigManager(tmp_path / "config.json")
    store = ActionHistoryStore(db_path=tmp_path / "audit.db")
    store.record("open_url", "low", "remote", True, "https://example.com")

    monkeypatch.setattr(CredentialStore, "get_nvidia_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_groq_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_or_create_mobile_token", classmethod(lambda cls: "test-tok"))

    dlg = SettingsDialog(cm, audit_store=store)
    tabs = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
    assert "History" in tabs
    assert dlg._history_list.count() == 1
    assert "[Phone] open_url (low) -> Approved" in dlg._history_list.item(0).text()
    dlg.close()
