"""Tests for Task 11 Stage 3: Missed-alerts backlog, reconnect delivery, and Android manifest."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mobile.server import MobileBridge, MobileServerManager
from mobile.tokens import PhoneTokenStore


def test_missed_alerts_backlog_http_and_ws_reconnect(tmp_path) -> None:
    store = PhoneTokenStore(db_path=tmp_path / "phones.db")
    _phone, tok = store.issue_token("Pixel 8")

    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=lambda _: None,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: msg,
    )
    mgr = MobileServerManager(bridge, lambda: "", phone_token_store=store)
    client = TestClient(mgr._app)

    # Emit 2 alerts while phone is disconnected
    mgr.broadcast_message("PC Alert: Battery is low (15%).")
    mgr.broadcast_message("PC Alert: A download finished.")

    # /alerts requires auth
    assert client.get("/alerts").status_code == 401
    r1 = client.get("/alerts?since_id=0", headers={"Authorization": f"Bearer {tok}"})
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["latest_id"] == 2
    assert len(data1["alerts"]) == 2
    assert "Battery" in data1["alerts"][0]["message"]

    # Emit a 3rd alert, then reconnect WebSocket with since_id=1 -> receives #2 and #3
    mgr.broadcast_message("PC Alert: Memory (RAM) usage is high (92%).")
    with client.websocket_connect(f"/ws?token={tok}&since_id=1") as ws:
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
