"""Tests for Phase 8 approved-device FastAPI and WebSocket companion server."""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile.pairing import DevicePairingManager, build_qr_pairing_url
from mobile.server import MobileBridge, create_mobile_app


def _pair_and_session(client: TestClient, pm: DevicePairingManager) -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Phone", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    return dev_id, sess


def test_mobile_companion_auth_commands_and_websocket(tmp_path) -> None:
    url = build_qr_pairing_url("https://anka-pc.tailnet.ts.net", "123456-abcd")
    assert url == "https://anka-pc.tailnet.ts.net/?code=123456-abcd"

    commands: list[str] = []
    controls: list[str] = []
    bridge = MobileBridge(
        on_command=commands.append,
        on_control=controls.append,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: f"Mobile reply to: {msg}",
    )
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    app = create_mobile_app(bridge, pairing_manager=pm)
    client = TestClient(app)

    # Browser companion page removed; /system_status requires auth
    assert client.get("/").status_code == 404
    assert client.get("/system_status").status_code == 401
    assert client.post("/command", json={"command": "hi"}).status_code == 401

    dev_id, sess = _pair_and_session(client, pm)
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    assert client.get("/system_status", headers=headers).status_code == 200
    assert client.post("/command", headers=headers, json={"command": "list tasks"}).status_code == 200
    assert "list tasks" in commands
    assert client.post("/control", headers=headers, json={"action": "pause"}).status_code == 200
    assert "pause" in controls

    with client.websocket_connect(f"/ws?token={sess}&device_id={dev_id}") as ws:
        ws.send_json({"type": "command", "command": "hello from phone"})
        ws.send_json({"type": "mobile_chat", "command": "hi anka"})
        reply = ws.receive_text()
        assert "Mobile reply to: hi anka" in reply
        ws.send_json({"type": "control", "action": "stop"})

    assert "hello from phone" in commands
    assert "stop" in controls
