"""Tests for Task 11 Stage 2: /system_status and server-enforced allowlisted controls."""
from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile.pairing import DevicePairingManager
from mobile.server import ALLOWLISTED_CONTROLS, MobileBridge, create_mobile_app


def test_system_status_and_server_allowlisted_controls(tmp_path) -> None:
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")

    controls_received: list[str] = []
    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=controls_received.append,
        get_status=lambda: {"state": "listening"},
        on_mobile_chat=lambda msg: msg,
    )
    app = create_mobile_app(bridge, pairing_manager=pm)
    client = TestClient(app)

    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel 8", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    assert client.get("/system_status").status_code == 401
    r = client.get("/system_status", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "listening"
    assert body["allowlisted_controls"] == list(ALLOWLISTED_CONTROLS)

    for act in ("pause", "resume", "stop"):
        assert client.post("/control", json={"action": act}, headers=headers).status_code == 200
    assert client.post("/control", json={"action": "shutdown"}, headers=headers).status_code == 400
    assert controls_received == ["pause", "resume", "stop"]

    with client.websocket_connect(f"/ws?token={sess}&device_id={dev_id}") as ws:
        ws.send_json({"type": "control", "action": "delete_everything"})
        reply = ws.receive_text()
        assert "allowlist" in reply.lower()
    assert controls_received == ["pause", "resume", "stop"]


def test_android_client_uses_system_status_not_health() -> None:
    root = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main"
    api_kt = (root / "java" / "com" / "anka" / "companion" / "AnkaApiClient.kt").read_text(encoding="utf-8")
    manifest = (root / "AndroidManifest.xml").read_text(encoding="utf-8")

    assert "/system_status" in api_kt
    assert "/health" not in api_kt
    assert "android.permission.INTERNET" in manifest
    assert "RECORD_AUDIO" not in manifest
