"""Tests for Task 6 multi-step task progress UI and Stop cancellation."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ai.planner import PlanStep, TaskPlan
from ai.tools import ToolDefinition, ToolRegistry
from interface.chat_panel import ChatPanel
from security.permissions import PermissionManager, RiskLevel
from tasks.engine import TaskEngine


def test_chat_panel_shows_task_plan_progress_and_stop() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ChatPanel()
    stopped = {"flag": False}
    panel.stop_task_requested.connect(lambda: stopped.__setitem__("flag", True))

    panel.show_task_plan("Organize Downloads", ["Scan folder", "Categorize files", "Move files"])
    assert panel._task_box.isHidden() is False
    assert panel._task_steps_list.count() == 3
    assert panel._task_progress.maximum() == 3
    assert panel._task_progress.value() == 0

    panel.update_task_step(0, "running")
    assert panel._task_steps_list.item(0).text().startswith("[>]")

    panel.update_task_step(0, "completed")
    assert panel._task_steps_list.item(0).text().startswith("[x]")
    assert panel._task_progress.value() == 1

    panel._btn_stop_task.click()
    app.processEvents()
    assert stopped["flag"] is True

    panel.finish_task_plan("cancelled")
    assert panel._btn_stop_task.isEnabled() is False
    panel.close()


def test_task_engine_stop_cancels_remaining_steps(tmp_path: Path) -> None:
    reg = ToolRegistry(PermissionManager())
    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")

    def _step_one() -> str:
        engine.cancel()
        return "step 1 done"

    reg.register(ToolDefinition("s1", "Step 1", RiskLevel.LOW, _step_one))
    reg.register(ToolDefinition("s2", "Step 2", RiskLevel.LOW, lambda: "should not run"))

    plan = TaskPlan(
        goal="Cancellable plan",
        steps=[
            PlanStep(id=1, description="First", tool_name="s1"),
            PlanStep(id=2, description="Second", tool_name="s2"),
        ],
    )
    report = engine.execute_plan(plan, origin="local")
    assert report.status == "cancelled"
    assert report.completed_steps == 1


def test_task_plan_enforces_permission_check_on_every_step(tmp_path: Path) -> None:
    seen_actions: list[str] = []

    def _confirm(req):
        seen_actions.append(req.action_name)
        return False  # Deny sensitive step

    reg = ToolRegistry(PermissionManager(confirm_callback=_confirm))
    reg.register(ToolDefinition("inspect", "Inspect", RiskLevel.LOW, lambda: "found 3 files"))
    reg.register(ToolDefinition("wipe", "Delete", RiskLevel.HIGH, lambda: "deleted"))

    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    plan = TaskPlan(
        goal="Inspect then delete",
        steps=[
            PlanStep(id=1, description="Inspect folder", tool_name="inspect"),
            PlanStep(id=2, description="Delete file", tool_name="wipe"),
        ],
    )
    report = engine.execute_plan(plan, origin="local")
    assert report.status == "cancelled"
    assert report.completed_steps == 1
    assert seen_actions == ["wipe"]


def test_task_plan_regex_parses_multi_step_response() -> None:
    from core.controller import _TASK_PLAN_RE, _parse_tool_json

    reply = (
        '[[TASK_PLAN]]{"goal": "Check files", '
        '"steps": [{"description": "List downloads", "tool": "list_directory", "args": {"path": "downloads"}}, '
        '{"description": "Organize", "tool": "organize_folder", "args": {"path": "downloads"}}]}[[/TASK_PLAN]]'
    )
    m = _TASK_PLAN_RE.search(reply)
    assert m is not None
    parsed = _parse_tool_json(m.group(1))
    assert parsed["goal"] == "Check files"
    assert len(parsed["steps"]) == 2


def test_controller_dispatch_multi_tool_calls_uses_plan_step() -> None:
    from unittest.mock import MagicMock
    from core.controller import AnkaController

    ctrl = AnkaController.__new__(AnkaController)
    ctrl._stream_error = MagicMock()
    ctrl.run_task_plan = MagicMock()

    ctrl._dispatch_multi_tool_calls(
        "Check price",
        ['{"tool": "search_web", "args": {"query": "Campus Vulture"}}', '{"tool": "list_tasks", "args": {}}'],
        origin="local",
    )
    ctrl._stream_error.emit.assert_not_called()
    ctrl.run_task_plan.assert_called_once()
    plan = ctrl.run_task_plan.call_args.args[0]
    assert len(plan.steps) == 2
    assert plan.steps[0].tool_name == "search_web"
