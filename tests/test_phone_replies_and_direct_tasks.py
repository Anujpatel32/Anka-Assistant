"""Tests for Task 1: Phone replies, busy isolation, timeout, and direct task/reminder endpoints."""
from __future__ import annotations

import base64
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from ai.context import ConversationContext
from ai.generator import ResponseGenerator
from ai.tools import ToolDefinition, ToolRegistry
from config.settings import ConfigManager
from core.controller import AnkaController
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app
from security.permissions import PermissionManager, RiskLevel
from tasks.engine import TaskEngine
from tasks.productivity import ProductivityStore
from tasks.registry import register_phase7_tools


def _make_controller(tmp_path) -> AnkaController:
    cm = ConfigManager(tmp_path / "config.json")
    pm = PermissionManager(confirm_callback=lambda _r: True)
    reg = ToolRegistry(pm)
    reg.register(ToolDefinition("echo_tool", "Echo", RiskLevel.LOW, lambda msg="ok": f"echo:{msg}"))
    reg.register(ToolDefinition("boom_tool", "Fail", RiskLevel.LOW, lambda: (_ for _ in ()).throw(RuntimeError("boom"))))

    ctrl = AnkaController.__new__(AnkaController)
    ctrl._cm = cm
    ctrl._permissions = pm
    ctrl._tools = reg
    ctrl._task_engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    ctrl._request_lock = threading.Lock()
    ctrl._pc_busy = threading.Event()
    ctrl._phone_cmd_lock = threading.Lock()
    ctrl._last_request_text = ""
    ctrl._last_request_ts = 0.0
    ctrl._pending_confirmation = None
    ctrl._last_external_hwnd = 0
    ctrl._tool_docs = "echo_tool, boom_tool"
    ctrl.interrupt_all = MagicMock()
    ctrl.chat = MagicMock()
    ctrl._state_changed = MagicMock()
    ctrl._stream_started = MagicMock()
    ctrl._stream_chunk = MagicMock()
    ctrl._stream_finished = MagicMock()
    ctrl._stream_error = MagicMock()
    ctrl._system_note = MagicMock()
    ctrl._task_plan_started = MagicMock()
    ctrl._task_step_updated = MagicMock()
    ctrl._task_plan_finished = MagicMock()
    ctrl._context_mgr = MagicMock()
    ctrl._context_mgr.build_context_for_query.return_value = "PC_SCREEN"
    ctrl._memory_mgr = MagicMock()
    ctrl._memory_mgr.build_memory_context.return_value = "PC_MEM"

    pc_prov = MagicMock()
    phone_prov = MagicMock()
    ctrl._generator = ResponseGenerator(cm, pc_prov, context=ConversationContext())
    ctrl._phone_generator = ResponseGenerator(cm, phone_prov, context=ConversationContext())
    ctrl._phone_control_generator = ResponseGenerator(cm, phone_prov, context=ConversationContext())
    return ctrl


def test_phone_command_returns_real_result_error_and_multistep_without_touching_pc(tmp_path) -> None:
    ctrl = _make_controller(tmp_path)

    # 1. Tool result returned directly to phone, never to PC _stream_finished
    ctrl._phone_control_generator.generate_stream = MagicMock(
        return_value='[[TOOL_CALL]]{"tool": "echo_tool", "args": {"msg": "hi"}}[[/TOOL_CALL]]'
    )
    res = ctrl.execute_mobile_command("echo hi")
    assert res == "echo:hi"
    ctrl.interrupt_all.assert_not_called()
    ctrl._stream_finished.emit.assert_not_called()
    assert len(ctrl._generator.context.get_history()) == 0
    assert len(ctrl._phone_control_generator.context.get_history()) > 0

    # 2. Tool error returned to phone
    ctrl._phone_control_generator.generate_stream = MagicMock(
        return_value='[[TOOL_CALL]]{"tool": "boom_tool", "args": {}}[[/TOOL_CALL]]'
    )
    err_res = ctrl.execute_mobile_command("run boom")
    assert "boom" in err_res
    ctrl._stream_error.emit.assert_not_called()

    # 3. Multi-step task plan result returned to phone
    ctrl._phone_control_generator.generate_stream = MagicMock(
        return_value=(
            '[[TASK_PLAN]]{"goal": "Two echoes", "steps": ['
            '{"description": "First", "tool": "echo_tool", "args": {"msg": "one"}}, '
            '{"description": "Second", "tool": "echo_tool", "args": {"msg": "two"}}]}[[/TASK_PLAN]]'
        )
    )
    plan_res = ctrl.execute_mobile_command("do two echoes")
    assert "Two echoes" in plan_res
    assert "completed (2/2 steps)" in plan_res
    assert "echo:one" in plan_res and "echo:two" in plan_res


def test_phone_command_busy_and_timeout_semantics(tmp_path) -> None:
    ctrl = _make_controller(tmp_path)

    # Busy PC command -> phone told ANKA is busy, PC is not interrupted
    ctrl._pc_busy.set()
    busy_msg = ctrl.execute_mobile_command("open notepad")
    assert "busy" in busy_msg.lower()
    ctrl.interrupt_all.assert_not_called()
    ctrl._pc_busy.clear()

    # Timeout -> returns "still running or unknown", never retries
    calls = {"n": 0}

    def _slow(**_kw):
        calls["n"] += 1
        time.sleep(0.3)
        return "late"

    ctrl._phone_control_generator.generate_stream = _slow
    t_msg = ctrl.execute_mobile_command("slow cmd", timeout_seconds=0.05)
    assert "still running or unknown" in t_msg.lower()
    time.sleep(0.35)
    assert calls["n"] == 1


def test_direct_task_and_reminder_endpoints(tmp_path) -> None:
    pm_pair = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")

    perm = PermissionManager()
    reg = ToolRegistry(perm)
    prod = ProductivityStore(db_path=tmp_path / "prod.db")
    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    register_phase7_tools(reg, prod, engine)

    bridge = MobileBridge(
        on_command=lambda c: c,
        on_control=lambda _: None,
        get_status=lambda: {"state": "idle"},
        on_list_tasks=lambda: reg.execute("list_tasks", origin="approved_phone"),
        on_list_reminders=lambda: reg.execute("list_reminders", origin="approved_phone"),
        on_add_task=lambda title, prio: reg.execute("add_task", origin="approved_phone", title=title, priority=prio),
        on_complete_task=lambda tid: reg.execute("complete_task", origin="approved_phone", todo_id=tid),
        on_add_reminder=lambda msg, due: reg.execute("add_reminder", origin="approved_phone", message=msg, due_at=due),
    )
    app = create_mobile_app(bridge, pairing_manager=pm_pair)
    client = TestClient(app)

    code = pm_pair.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64}).json()["device_id"]
    pm_pair.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    r_add = client.post("/tasks/add", json={"title": "Buy milk", "priority": "high"}, headers=headers)
    assert r_add.status_code == 200 and "Buy milk" in r_add.json()["result"]

    r_rem = client.post("/reminders/add", json={"message": "Call mom", "due_at": "2026-12-29T10:00:00"}, headers=headers)
    assert r_rem.status_code == 200 and "Call mom" in r_rem.json()["result"]

    r_done = client.post("/tasks/complete", json={"todo_id": 1}, headers=headers)
    assert r_done.status_code == 200 and "Completed task #1" in r_done.json()["result"]


def test_android_command_timeout_is_longer_than_server_and_no_auto_retry() -> None:
    api_kt = (
        Path(__file__).resolve().parent.parent
        / "android"
        / "app"
        / "src"
        / "main"
        / "java"
        / "com"
        / "anka"
        / "companion"
        / "AnkaApiClient.kt"
    ).read_text(encoding="utf-8")
    assert "readTimeout(45, TimeUnit.SECONDS)" in api_kt
    assert "retryOnConnectionFailure(false)" in api_kt
    assert "/tasks/add" in api_kt
    assert "/tasks/complete" in api_kt
    assert "/reminders/add" in api_kt
