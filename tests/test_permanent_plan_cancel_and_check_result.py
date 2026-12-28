"""Failing-first tests for permanent per-plan cancel event and Android Check result button."""
from __future__ import annotations

import inspect
import threading
from pathlib import Path

from PySide6.QtWidgets import QApplication

from ai.planner import PlanStep, TaskPlan
from config.settings import ConfigManager
from core.controller import AnkaController
from tasks.engine import TaskEngine


def _make_controller(tmp_path: Path) -> AnkaController:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cm = ConfigManager(config_path=tmp_path / "config.json")
    cm.config.mobile.enabled = False
    cm.config.voice.enabled = False
    cm.config.privacy.proactive_mode = False
    return AnkaController(cm, start_minimized=True)


def test_stop_phone_plan_during_step1_and_pc_message_never_runs_step2(tmp_path: Path) -> None:
    # TaskEngine.execute_plan must accept a per-plan cancel_event
    sig = inspect.signature(TaskEngine.execute_plan)
    assert "cancel_event" in sig.parameters

    # handle_user_message must not clear a shared _task_engine._cancel_event
    src = inspect.getsource(AnkaController.handle_user_message)
    assert "_task_engine._cancel_event.clear()" not in src

    ctrl = _make_controller(tmp_path)
    try:
        step1_started = threading.Event()
        release_step1 = threading.Event()
        step2_ran = threading.Event()

        def step1_fn(**kwargs) -> str:
            step1_started.set()
            release_step1.wait(timeout=2.0)
            return "step1 done"

        def step2_fn(**kwargs) -> str:
            step2_ran.set()
            return "step2 done"

        ctrl._tools._tools["list_tasks"].handler = step1_fn
        ctrl._tools._tools["list_reminders"].handler = step2_fn
        ctrl._generator.generate_stream = lambda **kw: "PC reply"

        plan = TaskPlan(
            goal="Two step phone plan",
            steps=[
                PlanStep(id=1, description="Step 1", tool_name="list_tasks"),
                PlanStep(id=2, description="Step 2", tool_name="list_reminders"),
            ],
        )
        done = threading.Event()
        ctrl.run_task_plan(plan, step_args=[{}, {}], origin="approved_phone", on_complete=lambda _m: done.set())
        assert step1_started.wait(timeout=2.0)

        # Stop phone plan during step 1, then immediately send a PC message
        ctrl._on_mobile_control("stop")
        ctrl.handle_user_message("hello pc", origin="local")
        release_step1.set()

        assert done.wait(timeout=3.0)
        assert not step2_ran.is_set(), "Step 2 ran after Stop because PC message cleared shared cancel flag"
    finally:
        ctrl.shutdown()


def test_idle_stop_followed_by_new_plan_runs_all_steps_and_active_stop_blocks(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    try:
        ran_steps: list[int] = []
        ctrl._tools._tools["list_tasks"].handler = lambda **kw: (ran_steps.append(1), "s1")[1]
        ctrl._tools._tools["list_reminders"].handler = lambda **kw: (ran_steps.append(2), "s2")[1]

        # Press Stop while idle (no task running)
        ctrl._on_mobile_control("stop")

        # Next multi-step task must still run all steps
        done = threading.Event()
        res_box: dict[str, str] = {}
        plan1 = TaskPlan(
            goal="After idle stop",
            steps=[
                PlanStep(id=1, description="Step 1", tool_name="list_tasks"),
                PlanStep(id=2, description="Step 2", tool_name="list_reminders"),
            ],
        )
        ctrl.run_task_plan(
            plan1,
            step_args=[{}, {}],
            origin="approved_phone",
            on_complete=lambda m: (res_box.setdefault("msg", m), done.set()),
        )
        assert done.wait(timeout=3.0)
        assert ran_steps == [1, 2], f"Expected all steps to run after idle Stop, got {ran_steps} ({res_box})"

        # Now Stop during an active plan must still block remaining steps
        s1_started = threading.Event()
        s1_release = threading.Event()
        s2_ran = threading.Event()
        ctrl._tools._tools["list_tasks"].handler = lambda **kw: (s1_started.set(), s1_release.wait(timeout=2.0), "s1")[2]
        ctrl._tools._tools["list_reminders"].handler = lambda **kw: (s2_ran.set(), "s2")[1]

        done2 = threading.Event()
        plan2 = TaskPlan(
            goal="Stop mid-plan",
            steps=[
                PlanStep(id=1, description="Step 1", tool_name="list_tasks"),
                PlanStep(id=2, description="Step 2", tool_name="list_reminders"),
            ],
        )
        ctrl.run_task_plan(plan2, step_args=[{}, {}], origin="approved_phone", on_complete=lambda _m: done2.set())
        assert s1_started.wait(timeout=2.0)
        ctrl._on_mobile_control("stop")
        s1_release.set()
        assert done2.wait(timeout=3.0)
        assert not s2_ran.is_set(), "Step 2 ran despite Stop during Step 1"
    finally:
        ctrl.shutdown()


def test_android_timeout_shows_check_result_button_and_handles_running_done_not_found() -> None:
    root = Path(__file__).resolve().parent.parent
    main_kt = (root / "android/app/src/main/java/com/anka/companion/MainActivity.kt").read_text(encoding="utf-8")
    api_kt = (root / "android/app/src/main/java/com/anka/companion/AnkaApiClient.kt").read_text(encoding="utf-8")

    assert "Check result" in main_kt
    assert "fetchCommandResult" in main_kt
    assert "running" in main_kt.lower() and "not found" in main_kt.lower()
    assert "404" in api_kt and "not_found" in api_kt
