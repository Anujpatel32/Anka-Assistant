"""Autonomous multi-step task execution engine with retry, cancellation, and history."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ai.planner import PlanStep, StepStatus, TaskPlan
from ai.tools import ToolRegistry
from config.settings import DATA_DIR

logger = logging.getLogger("anka.tasks.engine")

TASKS_DB_PATH = DATA_DIR / "anka_tasks.db"


@dataclass
class TaskExecutionReport:
    goal: str
    status: str  # "completed" | "failed" | "cancelled"
    completed_steps: int
    total_steps: int
    step_results: list[str] = field(default_factory=list)


class TaskEngine:
    """Executes multi-step TaskPlans with retries, cancellation, verification, and SQLite history."""

    def __init__(self, tool_registry: ToolRegistry, db_path: Path = TASKS_DB_PATH) -> None:
        self._tools = tool_registry
        self._db_path = db_path
        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._active_cancel_event: threading.Event | None = None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal TEXT NOT NULL,
                    status TEXT NOT NULL,
                    completed_steps INTEGER NOT NULL,
                    total_steps INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def cancel(self) -> None:
        self._cancel_event.set()
        active = self._active_cancel_event
        if active is not None:
            active.set()

    def execute_plan(
        self,
        plan: TaskPlan,
        step_args: list[dict[str, Any]] | None = None,
        max_retries: int = 1,
        on_progress: Callable[[PlanStep], None] | None = None,
        origin: str = "remote",
        cancel_event: threading.Event | None = None,
    ) -> TaskExecutionReport:
        resolved_origin = origin if origin in ("local", "approved_phone") else "remote"
        if cancel_event is not None:
            ev = cancel_event
        else:
            self._cancel_event.clear()
            ev = self._cancel_event
        self._active_cancel_event = ev
        args_list = step_args or [{} for _ in plan.steps]
        results: list[str] = []
        completed = 0
        final_status = "completed"

        try:
            for idx, step in enumerate(plan.steps):
                if ev.is_set():
                    step.status = StepStatus.CANCELLED
                    final_status = "cancelled"
                    break

                step.status = StepStatus.RUNNING
                if on_progress:
                    on_progress(step)

                kwargs = args_list[idx] if idx < len(args_list) else {}
                last_err = ""
                succeeded = False

                for attempt in range(max_retries + 1):
                    if ev.is_set():
                        step.status = StepStatus.CANCELLED
                        final_status = "cancelled"
                        break
                    try:
                        if step.tool_name:
                            target = str(next(iter(kwargs.values()), ""))
                            out = self._tools.execute(step.tool_name, target=target, origin=resolved_origin, **kwargs)
                            step.result = (
                                "\n".join(str(item) for item in out)
                                if isinstance(out, list)
                                else str(out)
                            )
                        else:
                            step.result = "Step completed."
                        step.status = StepStatus.COMPLETED
                        completed += 1
                        results.append(f"Step {step.id} ({step.description}): {step.result}")
                        succeeded = True
                        break
                    except PermissionError as exc:
                        step.status = StepStatus.CANCELLED
                        step.result = str(exc)
                        results.append(f"Step {step.id} cancelled: {exc}")
                        final_status = "cancelled"
                        break
                    except Exception as exc:
                        last_err = str(exc)
                        logger.warning("Step %d attempt %d failed: %s", step.id, attempt + 1, exc)
                        if attempt < max_retries:
                            time.sleep(0.3)

                if final_status == "cancelled":
                    break
                if not succeeded:
                    step.status = StepStatus.FAILED
                    step.result = last_err
                    results.append(f"Step {step.id} failed: {last_err}")
                    final_status = "failed"
                    break

                if on_progress:
                    on_progress(step)
        finally:
            self._active_cancel_event = None

        report = TaskExecutionReport(
            goal=plan.goal,
            status=final_status,
            completed_steps=completed,
            total_steps=len(plan.steps),
            step_results=results,
        )
        self._record_history(report)
        return report

    def _record_history(self, report: TaskExecutionReport) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        summary = "\n".join(report.step_results)[:2000]
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO task_history (goal, status, completed_steps, total_steps, summary, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (report.goal, report.status, report.completed_steps, report.total_steps, summary, now),
            )
            conn.commit()

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM task_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
