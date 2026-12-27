"""Task execution engine, productivity, and history package (Phase 7)."""
from tasks.engine import TASKS_DB_PATH, TaskEngine, TaskExecutionReport
from tasks.productivity import (
    PRODUCTIVITY_DB_PATH,
    ProductivityStore,
    categorize_filename,
    organize_folder,
    read_document,
)
from tasks.registry import register_phase7_tools

__all__ = [
    "PRODUCTIVITY_DB_PATH",
    "ProductivityStore",
    "TASKS_DB_PATH",
    "TaskEngine",
    "TaskExecutionReport",
    "categorize_filename",
    "organize_folder",
    "read_document",
    "register_phase7_tools",
]
