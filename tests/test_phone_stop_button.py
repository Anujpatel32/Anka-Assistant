"""Tests for Task 3: Large Stop button, task cancellation, and reporting completed steps."""
from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import MagicMock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from core.controller import AnkaController
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app
from tasks.engine import PlanStep, StepStatus, TaskPlan


def test_mobile_stop_cancels_task_and_reports_completed_steps() -> None:
    ctrl = AnkaController.__new__(AnkaController)
    ctrl._task_engine = MagicMock()
    ctrl.interrupt_all = MagicMock()
    ctrl._voice = MagicMock()
    ctrl._voice.is_paused = False
    ctrl.orb = MagicMock()
    ctrl.orb.state.value = "executing"

    plan = TaskPlan(
        goal="Organize & backup",
        steps=[
            PlanStep(id=1, description="List files", tool_name="list_directory", status=StepStatus.COMPLETED),
            PlanStep(id=2, description="Create folder", tool_name="create_folder", status=StepStatus.RUNNING),
            PlanStep(id=3, description="Move files", tool_name="move_path", status=StepStatus.PENDING),
        ],
    )
    ctrl._active_task_plan = plan

    st = ctrl._get_mobile_status()
    assert st["task_running"] is True
    assert st["active_task_goal"] == "Organize & backup"

    res = ctrl._on_mobile_control("stop")
    ctrl._task_engine.cancel.assert_called_once()
    ctrl.interrupt_all.assert_called_once()
    assert res["completed_steps"] == ["Step 1: List files"]
    assert "Step 1: List files" in res["message"]


def test_control_stop_endpoint_and_android_stop_button(tmp_path) -> None:
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")

    app = create_mobile_app(
        MobileBridge(
            on_command=lambda c: c,
            on_control=lambda act: {"message": "Stopped task 'Demo'. Already completed: Step 1: A", "completed_steps": ["Step 1: A"]} if act == "stop" else None,
            get_status=lambda: {"state": "executing", "task_running": True, "active_task_goal": "Demo"},
        ),
        pairing_manager=pm,
    )
    client = TestClient(app)
    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    st = client.get("/system_status", headers=headers).json()
    assert st["task_running"] is True
    assert st["active_task_goal"] == "Demo"

    r_stop = client.post("/control", json={"action": "stop"}, headers=headers)
    assert r_stop.status_code == 200
    assert r_stop.json()["completed_steps"] == ["Step 1: A"]
    assert "Step 1: A" in r_stop.json()["message"]

    main_kt = (
        Path(__file__).resolve().parent.parent
        / "android"
        / "app"
        / "src"
        / "main"
        / "java"
        / "com"
        / "anka"
        / "companion"
        / "MainActivity.kt"
    ).read_text(encoding="utf-8")
    assert "STOP RUNNING TASK" in main_kt
    assert "height(56.dp)" in main_kt
