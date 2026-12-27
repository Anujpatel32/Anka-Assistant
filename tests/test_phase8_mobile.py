"""Tests for Phase 8 Phone-to-PC FastAPI and WebSocket companion server."""
from __future__ import annotations

from fastapi.testclient import TestClient

from mobile.server import MobileBridge, build_pairing_url, create_mobile_app


def test_mobile_companion_auth_commands_and_websocket() -> None:
    url = build_pairing_url(8765, "secret-tok-123", host="192.168.1.10")
    assert url == "http://192.168.1.10:8765/?token=secret-tok-123"
    commands: list[str] = []
    controls: list[str] = []
    bridge = MobileBridge(
        on_command=commands.append,
        on_control=controls.append,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: f"Mobile reply to: {msg}",
    )
    app = create_mobile_app(bridge, token_provider=lambda: "secret-tok-123")
    client = TestClient(app)

    # Companion page & health
    assert client.get("/").status_code == 200
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["status"] == "running"

    # Unauthenticated / invalid token rejected
    assert client.post("/command", json={"command": "hi"}).status_code == 401
    assert client.post("/command", headers={"Authorization": "Bearer wrong"}, json={"command": "hi"}).status_code == 403

    # Authenticated command & control
    headers = {"Authorization": "Bearer secret-tok-123"}
    r_cmd = client.post("/command", headers=headers, json={"command": "open notepad"})
    assert r_cmd.status_code == 200 and commands == ["open notepad"]

    r_ctrl = client.post("/control", headers=headers, json={"action": "pause"})
    assert r_ctrl.status_code == 200 and controls == ["pause"]

    # WebSocket authenticated command & mobile_chat
    with client.websocket_connect("/ws?token=secret-tok-123") as ws:
        ws.send_json({"type": "command", "command": "hello from phone"})
        ws.send_json({"type": "mobile_chat", "command": "hi anka"})
        reply = ws.receive_text()
        assert "Mobile reply to: hi anka" in reply
        ws.send_json({"type": "control", "action": "stop"})

    assert "hello from phone" in commands
    assert "stop" in controls