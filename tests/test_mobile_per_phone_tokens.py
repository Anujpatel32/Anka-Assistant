"""Tests for Android Stage 1/2/3 manifest, Tailscale HTTPS, and server allowlists."""
from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile.pairing import DevicePairingManager
from mobile.server import ALLOWLISTED_CONTROLS, MobileBridge, MobileServerManager
from mobile.tokens import is_tailscale_https_url


def _pair_and_session(client: TestClient, pm: DevicePairingManager) -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel 8", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    return dev_id, sess


def test_tailscale_https_only_rejects_http_and_cloudflare() -> None:
    assert is_tailscale_https_url("https://anka-pc.tail123.ts.net") is True
    assert is_tailscale_https_url("https://100.100.5.10:8765") is True
    assert is_tailscale_https_url("http://anka-pc.tail123.ts.net") is False
    assert is_tailscale_https_url("https://demo.trycloudflare.com") is False
    assert is_tailscale_https_url("https://example.com") is False


def test_system_status_allowlist_and_missed_alerts(tmp_path) -> None:
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    controls: list[str] = []
    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=controls.append,
        get_status=lambda: {"state": "listening"},
        on_mobile_chat=lambda msg: msg,
    )
    mgr = MobileServerManager(bridge, pairing_manager=pm)
    client = TestClient(mgr._app)

    dev_id, sess = _pair_and_session(client, pm)
    headers = {"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id}

    st = client.get("/system_status", headers=headers).json()
    assert st["state"] == "listening"
    assert st["allowlisted_controls"] == list(ALLOWLISTED_CONTROLS)

    assert client.post("/control", json={"action": "shutdown"}, headers=headers).status_code == 400
    assert client.post("/control", json={"action": "pause"}, headers=headers).status_code == 200
    assert controls == ["pause"]

    mgr.broadcast_message("PC Alert: Battery is low (15%).")
    r_alerts = client.get("/alerts?since_id=0", headers=headers)
    assert r_alerts.status_code == 200
    assert len(r_alerts.json()["alerts"]) == 1


def test_android_manifest_and_lockscreen_privacy() -> None:
    root = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main"
    manifest = (root / "AndroidManifest.xml").read_text(encoding="utf-8")
    notif_svc = (root / "java" / "com" / "anka" / "companion" / "AnkaNotificationService.kt").read_text(encoding="utf-8")
    api_kt = (root / "java" / "com" / "anka" / "companion" / "AnkaApiClient.kt").read_text(encoding="utf-8")

    assert "RECORD_AUDIO" not in manifest
    assert "CAMERA" not in manifest
    assert 'android:usesCleartextTraffic="false"' in manifest
    assert "VISIBILITY_PRIVATE" in notif_svc
    assert "ANKA notification" in notif_svc
    assert "/system_status" in api_kt
    assert "/health" not in api_kt
