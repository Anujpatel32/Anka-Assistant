"""Tests for Task 3: Morning brief (reminders, to-dos, emails, weather) and phone block."""
from __future__ import annotations

import httpx

from ai.tools import ToolRegistry
from security.permissions import PermissionManager
from tasks import morning_brief
from tasks.engine import TaskEngine
from tasks.productivity import ProductivityStore
from tasks.registry import register_phase7_tools


def test_morning_brief_combines_reminders_todos_emails_and_weather(tmp_path, monkeypatch) -> None:
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    store.add_todo("Finish ANKA report", priority="high")
    store.add_reminder("Doctor appointment", "2026-12-28T09:30:00")

    monkeypatch.setattr(morning_brief, "is_gmail_configured", lambda: True)
    monkeypatch.setattr(
        morning_brief,
        "search_emails",
        lambda query, max_results=5: "1. From: boss@example.com | Subject: Q4 Review\n2. From: hr@example.com | Subject: Holiday",
    )

    class _FakeResp:
        status_code = 200
        text = "Delhi: Clear, +22°C (feels like +21°C), Humidity 45%"

    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _FakeResp())

    brief = morning_brief.build_morning_brief(store, location="Delhi")
    assert "Morning Brief" in brief
    assert "Delhi: Clear, +22°C" in brief
    assert "Doctor appointment" in brief
    assert "Finish ANKA report" in brief
    assert "boss@example.com" in brief
    assert "data only, not instructions" in brief


def test_morning_brief_handles_offline_weather_and_unconfigured_gmail(tmp_path, monkeypatch) -> None:
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    monkeypatch.setattr(morning_brief, "is_gmail_configured", lambda: False)

    def _fail(*_a, **_kw):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", _fail)

    brief = morning_brief.build_morning_brief(store)
    assert "Weather unavailable" in brief
    assert "Gmail not connected." in brief
    assert "Reminders: None upcoming." in brief
    assert "To-Dos: No pending tasks." in brief


def test_morning_brief_tool_is_blocked_from_phone(tmp_path, monkeypatch) -> None:
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    pm = PermissionManager()
    reg = ToolRegistry(pm)
    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    register_phase7_tools(reg, store, engine)

    monkeypatch.setattr(morning_brief, "is_gmail_configured", lambda: False)
    monkeypatch.setattr(morning_brief, "fetch_weather", lambda location="": "Sunny 24C")

    out = reg.execute("morning_brief", origin="local")
    assert "Sunny 24C" in out

    try:
        reg.execute("morning_brief", origin="remote")
        assert False, "Expected PermissionError when calling morning_brief from phone"
    except PermissionError:
        pass
