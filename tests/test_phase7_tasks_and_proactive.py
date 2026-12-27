"""Tests for Phase 7 autonomous task engine, productivity tools, and proactive agent."""
from __future__ import annotations

from pathlib import Path

from agents.proactive import ProactiveAgent, is_within_quiet_hours
from ai.planner import PlanStep, TaskPlan
from ai.tools import ToolDefinition, ToolRegistry
from config.settings import ConfigManager
from security.permissions import PermissionManager, RiskLevel
from tasks.engine import TaskEngine
from tasks.productivity import ProductivityStore, categorize_filename, organize_folder, read_document
from tasks.registry import register_phase7_tools


def test_task_engine_retry_and_history(tmp_path: Path) -> None:
    reg = ToolRegistry(PermissionManager())
    attempts = {"count": 0}

    def _flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("transient error")
        return "recovered"

    reg.register(ToolDefinition("flaky", "Flaky step", RiskLevel.LOW, _flaky))
    reg.register(ToolDefinition("done", "Final step", RiskLevel.LOW, lambda: "all good"))

    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    plan = TaskPlan(
        goal="Test recovery",
        steps=[
            PlanStep(id=1, description="Run flaky", tool_name="flaky"),
            PlanStep(id=2, description="Finish", tool_name="done"),
        ],
    )
    report = engine.execute_plan(plan, max_retries=1, origin="local")
    assert report.status == "completed"
    assert report.completed_steps == 2
    assert len(engine.get_history()) == 1


def test_productivity_store_and_folder_organizer(tmp_path: Path) -> None:
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    tid = store.add_todo("Finish Phase 7", priority="high")
    assert len(store.list_todos()) == 1
    assert store.complete_todo(tid) is True
    assert store.list_todos() == []

    store.add_reminder("Standup meeting", "2020-01-01T09:00:00")
    due = store.pop_due_reminders("2026-12-23T10:00:00")
    assert len(due) == 1 and due[0]["message"] == "Standup meeting"
    assert store.pop_due_reminders("2026-12-23T10:00:00") == []

    # Folder organization & document reading
    dl = tmp_path / "downloads"
    dl.mkdir()
    (dl / "report.txt").write_text("Quarterly summary", encoding="utf-8")
    (dl / "photo.png").write_bytes(b"PNG")
    assert categorize_filename("report.txt") == "Documents"
    assert categorize_filename("photo.png") == "Images"

    summary = organize_folder(str(dl))
    assert "Documents: 1" in summary and "Images: 1" in summary
    assert "Quarterly summary" in read_document(str(dl / "Documents" / "report.txt"))


def test_proactive_agent_and_quiet_hours(tmp_path: Path) -> None:
    assert is_within_quiet_hours("23:30", "22:00", "08:00") is True
    assert is_within_quiet_hours("14:00", "22:00", "08:00") is False

    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    store.add_reminder("Check build", "2020-01-01T09:00:00")

    alerts: list[str] = []
    agent = ProactiveAgent(cm, store, on_notify=alerts.append)

    cm.update("privacy", proactive_mode=False)
    assert agent.check_once() == []

    cm.update("privacy", proactive_mode=True, quiet_hours_enabled=False)
    res = agent.check_once()
    assert len(res) == 1 and "Check build" in alerts[0]


def test_phase7_tools_permission_gate(tmp_path: Path) -> None:
    reg = ToolRegistry(PermissionManager(confirm_callback=lambda req: False))
    store = ProductivityStore(db_path=tmp_path / "prod.db")
    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    register_phase7_tools(reg, store, engine)

    assert "Added task" in reg.execute("add_task", title="Buy milk")
    try:
        reg.execute("organize_folder", path=str(tmp_path))
        assert False, "Expected PermissionError"
    except PermissionError:
        pass
