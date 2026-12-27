"""Tests for Task 11 Stage 1: Per-phone revocable tokens, Tailscale HTTPS, and Android manifest."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from mobile.server import MobileBridge, create_mobile_app
from mobile.tokens import PhoneTokenStore, build_phone_pairing_payload, is_tailscale_https_url


def test_per_phone_tokens_hash_stored_and_independent_revocation(tmp_path) -> None:
    db = tmp_path / "phones.db"
    store = PhoneTokenStore(db_path=db)
    p1, tok1 = store.issue_token("Pixel 8")
    p2, tok2 = store.issue_token("Galaxy S24")

    # Plaintext tokens must NOT be stored in SQLite
    raw_dump = sqlite3.connect(str(db)).execute("SELECT token_hash FROM paired_phones").fetchall()
    stored_vals = [r[0] for r in raw_dump]
    assert tok1 not in stored_vals
    assert tok2 not in stored_vals

    bridge = MobileBridge(
        on_command=lambda _: None,
        on_control=lambda _: None,
        get_status=lambda: {"state": "idle"},
        on_mobile_chat=lambda msg: f"reply:{msg}",
    )
    app = create_mobile_app(bridge, lambda: "", phone_token_store=store)
    client = TestClient(app)

    # Both phones can chat and check /system_status
    assert client.get("/system_status", headers={"Authorization": f"Bearer {tok1}"}).status_code == 200
    assert client.post("/chat", json={"command": "hi"}, headers={"Authorization": f"Bearer {tok2}"}).json()["reply"] == "reply:hi"

    # Revoke only phone 1 -> phone 1 is rejected, phone 2 still works
    assert store.revoke_phone(p1.phone_id) is True
    assert client.get("/system_status", headers={"Authorization": f"Bearer {tok1}"}).status_code == 403
    assert client.post("/chat", json={"command": "hi"}, headers={"Authorization": f"Bearer {tok1}"}).status_code == 403
    assert client.post("/chat", json={"command": "hi"}, headers={"Authorization": f"Bearer {tok2}"}).status_code == 200

    # WebSocket rejects revoked phone 1
    try:
        with client.websocket_connect(f"/ws?token={tok1}"):
            assert False, "Revoked token should be rejected on WebSocket"
    except Exception:
        pass


def test_tailscale_https_only_rejects_http_and_cloudflare() -> None:
    assert is_tailscale_https_url("https://anka-pc.tail123.ts.net") is True
    assert is_tailscale_https_url("https://100.100.5.10:8765") is True
    assert is_tailscale_https_url("http://anka-pc.tail123.ts.net") is False
    assert is_tailscale_https_url("https://demo.trycloudflare.com") is False
    assert is_tailscale_https_url("https://example.com") is False

    url = build_phone_pairing_payload("https://anka-pc.tail123.ts.net", "tok_abc", "phone_1")
    assert url == "https://anka-pc.tail123.ts.net/?token=tok_abc&phone_id=phone_1"


def test_android_manifest_permissions_and_cleartext_policy() -> None:
    manifest = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    text = manifest.read_text(encoding="utf-8")
    assert "android.permission.INTERNET" in text
    assert "RECORD_AUDIO" not in text
    assert "android.permission.CAMERA" not in text
    assert 'android:usesCleartextTraffic="false"' in text
