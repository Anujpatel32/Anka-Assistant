"""Tests for Task 4: Action history on the phone (authenticated, redacted, Android UI)."""
from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app
from security.audit import ActionHistoryStore


def test_action_history_endpoint_requires_auth_and_redacts_secrets(tmp_path) -> None:
    audit = ActionHistoryStore(db_path=tmp_path / "audit.db")
    audit.record("send_whatsapp", "high", "local", True, "To: Sam | Message: secret OTP 554433")
    audit.record("control_volume", "low", "approved_phone", True, "up")

    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")

    app = create_mobile_app(
        MobileBridge(
            on_command=lambda c: c,
            on_control=lambda _: None,
            get_status=lambda: {"state": "idle"},
            on_action_history=lambda limit: [
                {
                    "id": e.id,
                    "timestamp": e.timestamp,
                    "action_name": e.action_name,
                    "risk": e.risk,
                    "origin": e.origin,
                    "approved": e.approved,
                    "summary": e.summary,
                }
                for e in audit.list_recent(limit=limit)
            ],
        ),
        pairing_manager=pm,
    )
    client = TestClient(app)

    assert client.get("/action_history").status_code == 401

    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]

    r = client.get("/action_history?limit=10", headers={"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id})
    assert r.status_code == 200
    entries = r.json()["entries"]
    assert len(entries) == 2
    assert entries[0]["action_name"] == "control_volume"
    assert entries[0]["origin"] == "Phone"
    assert entries[1]["action_name"] == "send_whatsapp"
    assert "554433" not in entries[1]["summary"]


def test_android_wires_action_history_tab() -> None:
    root = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main" / "java" / "com" / "anka" / "companion"
    api_kt = (root / "AnkaApiClient.kt").read_text(encoding="utf-8")
    main_kt = (root / "MainActivity.kt").read_text(encoding="utf-8")
    assert "/action_history" in api_kt
    assert "HistoryTab" in main_kt
    assert '"History"' in main_kt
