"""Tests for Task 11 Stage 3: Missed-alerts backlog, reconnect delivery, and Android manifest."""
from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, MobileServerManager


def test_missed_alerts_backlog_http_and_ws_reconnect(tmp_path) -> None:
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")

    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=lambda _: None,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: msg,
    )
    mgr = MobileServerManager(bridge, pairing_manager=pm)
    client = TestClient(mgr._app)

    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel 8", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    mgr.broadcast_message("PC Alert: Battery is low (15%).")
    mgr.broadcast_message("PC Alert: A download finished.")

    assert client.get("/alerts").status_code == 401
    r1 = client.get("/alerts?since_id=0", headers=headers)
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["latest_id"] == 2
    assert len(data1["alerts"]) == 2
    assert "Battery" in data1["alerts"][0]["message"]

    mgr.broadcast_message("PC Alert: Memory (RAM) usage is high (92%).")
    with client.websocket_connect(f"/ws?token={sess}&device_id={dev_id}&since_id=1") as ws:
        msg2 = ws.receive_json()
        msg3 = ws.receive_json()
        assert msg2["type"] == "alert" and msg2["id"] == 2
        assert msg3["type"] == "alert" and msg3["id"] == 3


def test_android_stage3_manifest_and_off_by_default() -> None:
    root = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main"
    manifest = (root / "AndroidManifest.xml").read_text(encoding="utf-8")
    token_store_kt = (root / "java" / "com" / "anka" / "companion" / "SecureTokenStore.kt").read_text(encoding="utf-8")

    for perm in (
        "android.permission.INTERNET",
        "android.permission.POST_NOTIFICATIONS",
        "android.permission.FOREGROUND_SERVICE",
        "android.permission.FOREGROUND_SERVICE_DATA_SYNC",
    ):
        assert perm in manifest
    assert "RECORD_AUDIO" not in manifest
    assert "CAMERA" not in manifest
    assert 'android:usesCleartextTraffic="false"' in manifest
    assert 'getBoolean("alerts_enabled", false)' in token_store_kt
