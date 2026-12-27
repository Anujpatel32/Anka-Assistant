"""Tests for Option C: remote phone commands cannot run MEDIUM/HIGH actions or approve PC prompts."""
from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from ai.tools import ToolDefinition, ToolRegistry
from core.controller import AnkaController
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app
from security.permissions import ActionRequest, PermissionManager, RiskLevel
from tasks.engine import PlanStep, TaskEngine, TaskPlan


def test_unknown_or_default_origin_counts_as_remote_and_denies_medium_high(tmp_path) -> None:
    confirm_cb = MagicMock(return_value=True)
    pm = PermissionManager(confirm_callback=confirm_cb)
    pm.trust_medium_action("med_tool")

    # Default origin on ActionRequest is "remote"
    assert pm.authorize(ActionRequest("med_tool", "medium", RiskLevel.MEDIUM)) is False
    assert pm.authorize(ActionRequest("high_tool", "high", RiskLevel.HIGH)) is False
    # Explicit unknown origin also counts as remote
    assert pm.authorize(ActionRequest("med_tool", "medium", RiskLevel.MEDIUM, origin="unknown")) is False
    assert pm.authorize(ActionRequest("high_tool", "high", RiskLevel.HIGH, origin="")) is False
    # Allowlisted LOW risk is allowed remotely
    assert pm.authorize(ActionRequest("low_tool", "low", RiskLevel.LOW, origin="remote", allow_remote=True)) is True
    # PC voice/confirm callback must NEVER be called for remote/unknown requests
    confirm_cb.assert_not_called()

    # Local origin still works as expected
    assert pm.authorize(ActionRequest("med_tool", "medium", RiskLevel.MEDIUM, origin="local")) is True
    assert pm.authorize(ActionRequest("high_tool", "high", RiskLevel.HIGH, origin="local")) is True
    confirm_cb.assert_called_once()


def test_tool_registry_defaults_to_remote_and_blocks_medium_high() -> None:
    confirm_cb = MagicMock(return_value=True)
    pm = PermissionManager(confirm_callback=confirm_cb)
    reg = ToolRegistry(pm)
    ran = []

    reg.register(ToolDefinition("low_op", "low", RiskLevel.LOW, lambda: ran.append("low") or "ok", allow_remote=True))
    reg.register(ToolDefinition("med_op", "med", RiskLevel.MEDIUM, lambda: ran.append("med") or "ok"))
    reg.register(ToolDefinition("high_op", "high", RiskLevel.HIGH, lambda: ran.append("high") or "ok"))

    assert reg.execute("low_op") == "ok"
    for name in ("med_op", "high_op"):
        try:
            reg.execute(name)
            assert False, f"Expected PermissionError for {name} with default/remote origin"
        except PermissionError:
            pass
    confirm_cb.assert_not_called()
    assert ran == ["low"]


def test_task_engine_remote_plan_blocks_medium_and_high_steps(tmp_path) -> None:
    confirm_cb = MagicMock(return_value=True)
    pm = PermissionManager(confirm_callback=confirm_cb)
    reg = ToolRegistry(pm)
    ran = []

    reg.register(ToolDefinition("step_low", "low", RiskLevel.LOW, lambda: ran.append("low") or "done-low", allow_remote=True))
    reg.register(ToolDefinition("step_med", "med", RiskLevel.MEDIUM, lambda: ran.append("med") or "done-med"))
    reg.register(ToolDefinition("step_high", "high", RiskLevel.HIGH, lambda: ran.append("high") or "done-high"))

    engine = TaskEngine(db_path=tmp_path / "tasks.db", tool_registry=reg)
    plan = TaskPlan(
        goal="Remote multi-step test",
        steps=[
            PlanStep(id=1, description="Low step", tool_name="step_low"),
            PlanStep(id=2, description="Medium step", tool_name="step_med"),
            PlanStep(id=3, description="High step", tool_name="step_high"),
        ],
    )
    report = engine.execute_plan(plan, origin="remote")
    assert report.status == "cancelled"
    assert report.completed_steps == 1
    assert ran == ["low"]
    confirm_cb.assert_not_called()


def test_controller_remote_tool_denied_notifies_phone_without_voice_prompt() -> None:
    confirm_cb = MagicMock(return_value=True)
    pm = PermissionManager(confirm_callback=confirm_cb)
    reg = ToolRegistry(pm)
    ran = []
    reg.register(ToolDefinition("delete_path", "Delete file", RiskLevel.HIGH, lambda path="": ran.append(path) or "deleted"))
    reg.register(ToolDefinition("create_folder", "Create folder", RiskLevel.MEDIUM, lambda path="": ran.append(path) or "created"))

    ctrl = AnkaController.__new__(AnkaController)
    ctrl._permissions = pm
    ctrl._tools = reg
    ctrl._generator = MagicMock()
    ctrl._state_changed = MagicMock()
    ctrl._system_note = MagicMock()
    ctrl._stream_finished = MagicMock()
    ctrl._stream_error = MagicMock()

    ctrl._execute_tool_dict("delete_path", {"path": "C:/temp/secret.txt"}, request_id="r1", origin="remote")
    ctrl._execute_tool_dict("create_folder", {"path": "C:/temp/new"}, request_id="r2", origin="remote")

    confirm_cb.assert_not_called()
    assert ran == []
    emitted = [c.args[0] for c in ctrl._stream_finished.emit.call_args_list]
    assert len(emitted) == 2
    assert all("PC" in msg and "phone" in msg.lower() for msg in emitted)


def test_phone_message_cannot_approve_pending_pc_confirmation() -> None:
    ctrl = AnkaController.__new__(AnkaController)
    ctrl._request_lock = MagicMock()
    ctrl._request_lock.__enter__ = MagicMock(return_value=None)
    ctrl._request_lock.__exit__ = MagicMock(return_value=False)
    ctrl._last_request_text = ""
    ctrl._last_request_ts = 0.0
    ctrl.interrupt_all = MagicMock()
    ctrl.chat = MagicMock()
    ctrl._state_changed = MagicMock()
    ctrl._execute_confirmed_pending = MagicMock()
    ctrl._execute_tool_dict = MagicMock()
    ctrl._generator = MagicMock()
    ctrl._generator.generate_stream.return_value = "Okay."
    ctrl._context_mgr = MagicMock()
    ctrl._context_mgr.build_context_for_query.return_value = ""
    ctrl._memory_mgr = MagicMock()
    ctrl._memory_mgr.build_memory_context.return_value = ""
    ctrl._tool_docs = ""
    ctrl._stream_started = MagicMock()
    ctrl._stream_chunk = MagicMock()
    ctrl._stream_finished = MagicMock()
    ctrl._stream_error = MagicMock()

    pending = {"type": "whatsapp_send", "recipient": "Mummy", "message": "hi"}
    ctrl._pending_confirmation = pending

    # Phone sends "yes" via handle_mobile_command -> must NOT confirm or clear PC's pending action
    ctrl.handle_mobile_command("yes")

    assert ctrl._pending_confirmation is pending
    ctrl._execute_confirmed_pending.assert_not_called()


def test_mobile_endpoints_command_ws_and_chat_are_remote_and_cannot_run_medium_high(tmp_path) -> None:
    import base64
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    confirm_cb = MagicMock(return_value=True)
    pm_sec = PermissionManager(confirm_callback=confirm_cb)
    reg = ToolRegistry(pm_sec)
    ran = []
    reg.register(ToolDefinition("run_powershell", "Run PS", RiskLevel.HIGH, lambda command="": ran.append(command) or "ran"))

    broadcasts: list[str] = []

    def _on_command(cmd: str) -> None:
        try:
            reg.execute("run_powershell", target=cmd, origin="remote", command=cmd)
        except PermissionError:
            broadcasts.append("Action 'run_powershell' requires local confirmation at the PC and cannot be approved from the phone.")

    bridge = MobileBridge(
        on_command=_on_command,
        on_control=lambda _: None,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: f"chat-only: {msg}",
    )
    pair_mgr = DevicePairingManager(db_path=tmp_path / "pair.db")
    app = create_mobile_app(bridge, pairing_manager=pair_mgr)
    client = TestClient(app)

    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    code = pair_mgr.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Phone", "public_key_b64": pub_b64}).json()["device_id"]
    pair_mgr.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    # /command cannot run HIGH tool
    r1 = client.post("/command", json={"command": "rm -rf"}, headers=headers)
    assert r1.status_code == 200
    assert ran == []
    assert broadcasts and "PC" in broadcasts[-1]

    # /chat is conversational only and cannot run tools
    r2 = client.post("/chat", json={"command": "delete everything"}, headers=headers)
    assert r2.status_code == 200
    assert r2.json()["reply"].startswith("chat-only:")
    assert ran == []

    # /ws command cannot run HIGH tool
    with client.websocket_connect(f"/ws?token={sess}&device_id={dev_id}") as ws:
        ws.send_json({"type": "command", "command": "whoami"})
        ws.send_json({"type": "mobile_chat", "command": "hello"})
        reply = ws.receive_text()
        assert "chat-only:" in reply

    assert ran == []
    confirm_cb.assert_not_called()
