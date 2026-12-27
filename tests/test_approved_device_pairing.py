"""Comprehensive tests for approved-device pairing, default-deny tools, and isolated phone chat."""
from __future__ import annotations

import base64
from unittest.mock import MagicMock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from ai.tools import ToolRegistry
from automation.registry import register_phase3_tools
from config.settings import ConfigManager
from core.controller import AnkaController
from integrations.registry import register_phase6_tools
from memory.learner import MemoryManager
from memory.store import MemoryStore
from memory.tools import register_memory_tools
from mobile.pairing import DevicePairingManager, build_qr_pairing_url, compute_key_code
from mobile.server import MobileBridge, MobileServerManager, create_mobile_app
from security.permissions import PermissionManager
from tasks.engine import TaskEngine
from tasks.productivity import ProductivityStore
from tasks.registry import register_phase7_tools


def _gen_ec_device() -> tuple[ec.EllipticCurvePrivateKey, str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_der = priv.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, base64.b64encode(pub_der).decode("ascii"), compute_key_code(pub_der)


def _sign(priv: ec.EllipticCurvePrivateKey, nonce: str, device_id: str) -> str:
    sig = priv.sign(f"{nonce}:{device_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(sig).decode("ascii")


def _make_server(tmp_path, clock=None):
    pm = DevicePairingManager(db_path=tmp_path / "pair.db", clock=clock or (lambda: 1000.0))
    bridge = MobileBridge(
        on_command=lambda c: f"ran:{c}",
        on_control=lambda _a: None,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda m: f"phone-chat:{m}",
        on_list_tasks=lambda: "No pending tasks.",
        on_list_reminders=lambda: "No upcoming reminders.",
    )
    mgr = MobileServerManager(bridge, pairing_manager=pm)
    return pm, mgr, TestClient(mgr._app)


def test_qr_contains_only_tailscale_https_and_one_time_code() -> None:
    url = build_qr_pairing_url("https://anka-pc.tail123.ts.net", "123456-abcd")
    assert url == "https://anka-pc.tail123.ts.net/?code=123456-abcd"
    assert "token=" not in url


def test_refuses_expired_and_reused_pairing_codes(tmp_path) -> None:
    now = {"t": 1000.0}
    pm, _mgr, client = _make_server(tmp_path, clock=lambda: now["t"])
    _priv, pub_b64, _vcode = _gen_ec_device()

    # 1. Expired code (> 120s) is refused
    code1 = pm.create_pairing_code()
    now["t"] += 121.0
    r_exp = client.post("/pair/request", json={"code": code1, "device_name": "Pixel 8", "public_key_b64": pub_b64})
    assert r_exp.status_code == 403

    # 2. Valid code works once; reusing it is refused
    code2 = pm.create_pairing_code()
    r_ok = client.post("/pair/request", json={"code": code2, "device_name": "Pixel 8", "public_key_b64": pub_b64})
    assert r_ok.status_code == 200
    assert r_ok.json()["approved"] is False

    r_reuse = client.post("/pair/request", json={"code": code2, "device_name": "Pixel 8", "public_key_b64": pub_b64})
    assert r_reuse.status_code == 403


def test_refuses_unapproved_device_and_second_device(tmp_path) -> None:
    pm, _mgr, client = _make_server(tmp_path)
    priv1, pub1, vcode1 = _gen_ec_device()
    _priv2, pub2, _vcode2 = _gen_ec_device()

    code = pm.create_pairing_code()
    r = client.post("/pair/request", json={"code": code, "device_name": "Pixel 8", "public_key_b64": pub1})
    dev_id = r.json()["device_id"]
    assert r.json()["verification_code"] == vcode1

    # Unapproved device cannot get a challenge or access any endpoint
    assert client.post("/auth/challenge", json={"device_id": dev_id}).status_code == 403
    assert client.get("/system_status").status_code == 401
    assert client.get("/").status_code == 404  # Browser companion removed

    # Approve phone 1 -> challenge-response session succeeds
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sess = client.post(
        "/auth/session",
        json={"device_id": dev_id, "nonce": nonce, "signature_b64": _sign(priv1, nonce, dev_id)},
    ).json()["session_token"]
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}).status_code == 200

    # Second device is refused while phone 1 is paired
    try:
        pm.create_pairing_code()
        assert False, "Expected RuntimeError when a phone is already paired"
    except RuntimeError:
        pass
    r2 = client.post("/pair/request", json={"code": "000000-fake", "device_name": "Other", "public_key_b64": pub2})
    assert r2.status_code == 409


def test_refuses_copied_sessions_and_removed_devices(tmp_path) -> None:
    now = {"t": 1000.0}
    pm, mgr, client = _make_server(tmp_path, clock=lambda: now["t"])
    priv, pub_b64, _ = _gen_ec_device()

    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel 8", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)

    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sess = client.post(
        "/auth/session",
        json={"device_id": dev_id, "nonce": nonce, "signature_b64": _sign(priv, nonce, dev_id)},
    ).json()["session_token"]

    # Copied session without matching X-Device-Id is refused
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess}", "X-Device-Id": "dev_other"}).status_code == 403
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess}"}).status_code == 401

    # Re-issuing a new session invalidates the old/copied session
    nonce2 = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sess2 = client.post(
        "/auth/session",
        json={"device_id": dev_id, "nonce": nonce2, "signature_b64": _sign(priv, nonce2, dev_id)},
    ).json()["session_token"]
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}).status_code == 403
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess2}", "X-Device-Id": dev_id}).status_code == 200

    # Removing device disconnects & invalidates session immediately
    assert mgr.remove_device() is True
    assert client.get("/system_status", headers={"Authorization": f"Bearer {sess2}", "X-Device-Id": dev_id}).status_code == 403
    assert client.post("/auth/challenge", json={"device_id": dev_id}).status_code == 403


def test_approved_phone_allows_all_tools_while_unverified_remote_denies_medium_high(tmp_path) -> None:
    cm = ConfigManager(tmp_path / "config.json")
    pm = PermissionManager(confirm_callback=lambda _r: True)
    reg = ToolRegistry(pm)
    register_phase3_tools(reg)
    register_phase6_tools(reg)
    mem_mgr = MemoryManager(cm, store=MemoryStore(db_path=tmp_path / "mem.db"))
    register_memory_tools(reg, mem_mgr)
    prod = ProductivityStore(db_path=tmp_path / "prod.db")
    engine = TaskEngine(reg, db_path=tmp_path / "tasks.db")
    register_phase7_tools(reg, prod, engine, config_manager=cm)

    # Unverified remote origin still cannot run MEDIUM or HIGH tools
    for blocked in ("delete_path", "run_powershell", "send_email", "create_folder"):
        try:
            reg.execute(blocked, origin="remote")
            assert False, f"Expected PermissionError for unverified remote {blocked}"
        except PermissionError:
            pass

    # Keystore-approved phone origin is authorized for LOW, MEDIUM, and HIGH tools
    from security.permissions import ActionRequest, RiskLevel

    assert pm.authorize(ActionRequest("list_tasks", "List tasks", RiskLevel.LOW, origin="approved_phone")) is True
    assert pm.authorize(ActionRequest("create_folder", "Create folder", RiskLevel.MEDIUM, origin="approved_phone")) is True
    assert pm.authorize(ActionRequest("delete_path", "Delete path", RiskLevel.HIGH, origin="approved_phone")) is True


def test_phone_chat_is_isolated_and_pc_replies_never_broadcast() -> None:
    ctrl = AnkaController.__new__(AnkaController)
    ctrl.chat = MagicMock()
    ctrl._mobile_server = MagicMock()
    ctrl._cm = MagicMock()
    ctrl._cm.config.voice.enabled = False
    ctrl._state_changed = MagicMock()
    ctrl._phone_generator = MagicMock()
    ctrl._phone_generator.generate_stream.return_value = "Isolated phone reply"

    # PC _on_ai_finished must NEVER broadcast PC replies to the phone
    ctrl._on_ai_finished("Private PC reply")
    ctrl._mobile_server.broadcast_message.assert_not_called()

    # Phone chat uses _phone_generator with no memory/screen/email/doc context
    out = ctrl.handle_phone_chat("Hello from phone")
    assert out == "Isolated phone reply"
    ctrl._phone_generator.generate_stream.assert_called_once()
    kwargs = ctrl._phone_generator.generate_stream.call_args.kwargs
    assert "no access to PC memory, screen, emails, or documents" in kwargs["extra_context"]
