"""Tests for Task 11 Stage 2: /system_status and server-enforced allowlisted controls."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mobile.server import ALLOWLISTED_CONTROLS, MobileBridge, create_mobile_app
from mobile.tokens import PhoneTokenStore


def test_system_status_and_server_allowlisted_controls(tmp_path) -> None:
    store = PhoneTokenStore(db_path=tmp_path / "phones.db")
    _phone, tok = store.issue_token("Pixel 8")

    controls_received: list[str] = []
    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=controls_received.append,
        get_status=lambda: {"state": "listening"},
        on_mobile_chat=lambda msg: msg,
    )
    app = create_mobile_app(bridge, lambda: "", phone_token_store=store)
    client = TestClient(app)

    # /system_status requires auth
    assert client.get("/system_status").status_code == 401
    r = client.get("/system_status", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "listening"
    assert body["allowlisted_controls"] == list(ALLOWLISTED_CONTROLS)

    # Allowlisted controls work; non-allowlisted are rejected on server
    for act in ("pause", "resume", "stop"):
        assert client.post("/control", json={"action": act}, headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert client.post("/control", json={"action": "shutdown"}, headers={"Authorization": f"Bearer {tok}"}).status_code == 400
    assert controls_received == ["pause", "resume", "stop"]

    # WebSocket control also enforces allowlist on server
    with client.websocket_connect(f"/ws?token={tok}") as ws:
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
