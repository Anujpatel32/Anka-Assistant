"""Task planning module for multi-step goal decomposition."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class PlanStep:
    id: int
    description: str
    tool_name: str | None = None
    requires_confirmation: bool = False
    status: StepStatus = StepStatus.PENDING
    result: str = ""


@dataclass
class TaskPlan:
    goal: str
    steps: list[PlanStep] = field(default_factory=list)


class TaskPlanner:
    """Decomposes user objectives into structured, verifiable steps."""

    def create_simple_plan(self, goal: str, step_descriptions: list[str]) -> TaskPlan:
        steps = [
            PlanStep(id=idx + 1, description=desc)
            for idx, desc in enumerate(step_descriptions)
        ]
        return TaskPlan(goal=goal, steps=steps)
