"""Registers Phase 7 productivity & task tools in ToolRegistry."""
from __future__ import annotations

from ai.tools import ToolDefinition, ToolRegistry
from config.settings import ConfigManager
from security.permissions import RiskLevel
from tasks.doc_qa import search_chosen_documents
from tasks.engine import TaskEngine
from tasks.morning_brief import build_morning_brief
from tasks.productivity import ProductivityStore, organize_folder, read_document


def register_phase7_tools(
    registry: ToolRegistry,
    productivity: ProductivityStore,
    engine: TaskEngine,
    config_manager: ConfigManager | None = None,
) -> None:
    def _add_todo(title: str = "", priority: str = "normal", **kwargs) -> str:
        t = (title or kwargs.get("task") or "").strip()
        if not t:
            raise ValueError("Task title is required.")
        tid = productivity.add_todo(t, priority=priority)
        return f"Added task #{tid}: {t}"

    def _list_todos() -> str:
        items = productivity.list_todos()
        if not items:
            return "You have no pending tasks."
        return "\n".join(f"#{t['id']} [{t['priority']}] {t['title']}" for t in items)

    def _complete_todo(todo_id: int | str = 0, **kwargs) -> str:
        tid = int(todo_id or kwargs.get("id") or 0)
        ok = productivity.complete_todo(tid)
        return f"Completed task #{tid}." if ok else f"Task #{tid} not found."

    def _add_reminder(message: str = "", due_at: str = "", **kwargs) -> str:
        msg = (message or kwargs.get("text") or "").strip()
        due = (due_at or kwargs.get("time") or "").strip()
        if not msg or not due:
            raise ValueError("Both message and due_at (YYYY-MM-DDTHH:MM:SS) are required.")
        rid = productivity.add_reminder(msg, due)
        return f"Reminder #{rid} set for {due}: {msg}"

    def _list_reminders() -> str:
        items = productivity.list_reminders()
        if not items:
            return "No upcoming reminders."
        return "\n".join(f"#{r['id']} at {r['due_at']}: {r['message']}" for r in items)

    def _task_history() -> str:
        hist = engine.get_history(limit=10)
        if not hist:
            return "No task execution history yet."
        return "\n".join(
            f"[{h['created_at']}] {h['goal']} -> {h['status']} ({h['completed_steps']}/{h['total_steps']})"
            for h in hist
        )

    def _morning_brief(location: str = "", **kwargs) -> str:
        return build_morning_brief(productivity, location=str(location or ""))

    def _ask_my_documents(query: str = "", **kwargs) -> str:
        q = (query or kwargs.get("question") or "").strip()
        folders = config_manager.config.privacy.document_folders if config_manager else []
        return search_chosen_documents(q, allowed_folders=folders)

    registry.register(ToolDefinition("add_task", "Add a task to your personal to-do list (title, priority)", RiskLevel.LOW, _add_todo, allow_remote=True))
    registry.register(ToolDefinition("list_tasks", "List pending tasks on your to-do list", RiskLevel.LOW, _list_todos, allow_remote=True))
    registry.register(ToolDefinition("complete_task", "Mark a task as completed by ID (todo_id)", RiskLevel.LOW, _complete_todo, allow_remote=True))
    registry.register(ToolDefinition("add_reminder", "Set a reminder (message, due_at in ISO format YYYY-MM-DDTHH:MM:SS)", RiskLevel.LOW, _add_reminder, allow_remote=True))
    registry.register(ToolDefinition("list_reminders", "List upcoming reminders", RiskLevel.LOW, _list_reminders, allow_remote=True))
    registry.register(ToolDefinition("organize_folder", "Categorize and move loose files in a folder (e.g. downloads) — asks confirmation", RiskLevel.MEDIUM, organize_folder))
    registry.register(ToolDefinition("read_document", "Read text from a local document or PDF file (path)", RiskLevel.LOW, read_document))
    registry.register(ToolDefinition("task_history", "View recent autonomous task execution history", RiskLevel.LOW, _task_history))
    registry.register(
        ToolDefinition(
            "morning_brief",
            "Get a morning brief with reminders, to-dos, important emails, and weather (optional location)",
            RiskLevel.LOW,
            _morning_brief,
            allow_remote=False,
        )
    )
    registry.register(
        ToolDefinition(
            "ask_my_documents",
            "Search only your chosen document folders and return excerpts with exact source filenames (query)",
            RiskLevel.LOW,
            _ask_my_documents,
            allow_remote=False,
        )
    )
