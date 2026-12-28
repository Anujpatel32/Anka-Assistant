"""Tests for safe phone <-> PC file transfer."""
from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from mobile import file_transfer as ft_mod
from mobile.file_transfer import FileTransferManager, MAX_FILE_BYTES
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app


def _make_keypair():
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_der = priv.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, pub_der


def _authed_headers(client: TestClient, pairing: DevicePairingManager) -> dict[str, str]:
    import base64
    priv, pub_der = _make_keypair()
    pub_b64 = base64.b64encode(pub_der).decode("ascii")
    code = pairing.create_pairing_code()
    r = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64})
    assert r.status_code == 200
    dev_id = r.json()["device_id"]
    assert pairing.approve_device(dev_id) is not None
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    tok = client.post(
        "/auth/session",
        json={"device_id": dev_id, "nonce": nonce, "signature_b64": base64.b64encode(sig).decode("ascii")},
    ).json()["session_token"]
    return {"Authorization": f"Bearer {tok}", "X-Device-Id": dev_id}


def _make_app_and_client(tmp_path: Path, folder_holder: dict[str, str]):
    pairing = DevicePairingManager(db_path=tmp_path / "pair.db")
    ft = FileTransferManager(lambda: folder_holder["path"])
    bridge = MobileBridge(
        on_command=lambda c: "ok",
        on_control=lambda a: None,
        get_status=lambda: {"status": "online", "state": "idle"},
        file_transfer=ft,
    )
    app = create_mobile_app(bridge, pairing_manager=pairing)
    return TestClient(app), pairing, ft


def test_file_transfer_disabled_until_folder_chosen(tmp_path: Path) -> None:
    holder = {"path": ""}
    client, pairing, _ = _make_app_and_client(tmp_path, holder)
    headers = _authed_headers(client, pairing)

    r_list = client.get("/files/list", headers=headers)
    assert r_list.status_code == 200
    assert r_list.json()["enabled"] is False

    r_up = client.post("/files/upload?name=hello.txt", content=b"hi", headers=headers)
    assert r_up.status_code == 403

    r_dn = client.get("/files/download?name=hello.txt", headers=headers)
    assert r_dn.status_code == 403


def test_upload_list_download_and_no_overwrite(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    holder = {"path": str(folder)}
    client, pairing, _ = _make_app_and_client(tmp_path, holder)
    headers = _authed_headers(client, pairing)

    r_up = client.post("/files/upload?name=notes.txt", content=b"original", headers=headers)
    assert r_up.status_code == 200
    assert (folder / "notes.txt").read_bytes() == b"original"

    # Never overwrite an existing file
    r_dup = client.post("/files/upload?name=notes.txt", content=b"evil", headers=headers)
    assert r_dup.status_code == 409
    assert (folder / "notes.txt").read_bytes() == b"original"

    r_list = client.get("/files/list", headers=headers)
    assert r_list.status_code == 200
    assert r_list.json()["enabled"] is True
    assert r_list.json()["files"] == [{"name": "notes.txt", "size_bytes": 8}]

    r_dn = client.get("/files/download?name=notes.txt", headers=headers)
    assert r_dn.status_code == 200
    assert r_dn.content == b"original"


def test_file_transfer_blocks_traversal_and_links(tmp_path: Path, monkeypatch) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret")
    folder = tmp_path / "shared"
    folder.mkdir()
    (folder / "sub").mkdir()
    holder = {"path": str(folder)}
    client, pairing, _ = _make_app_and_client(tmp_path, holder)
    headers = _authed_headers(client, pairing)

    for bad_name in ["../outside.txt", "..\\outside.txt", "sub/a.txt", "C:a.txt", "..", "."]:
        assert client.post(f"/files/upload?name={bad_name}", content=b"x", headers=headers).status_code in (400, 403)
        assert client.get(f"/files/download?name={bad_name}", headers=headers).status_code in (400, 403)

    # Simulate a symlink/junction inside the chosen folder
    link_file = folder / "escape.txt"
    link_file.write_bytes(b"placeholder")
    monkeypatch.setattr(ft_mod, "_is_link_or_reparse", lambda p: Path(p).name == "escape.txt")

    r_list = client.get("/files/list", headers=headers)
    assert r_list.status_code == 200
    assert r_list.json()["files"] == []

    r_dn = client.get("/files/download?name=escape.txt", headers=headers)
    assert r_dn.status_code == 403


def test_file_transfer_100mb_limit_enforced(tmp_path: Path, monkeypatch) -> None:
    assert MAX_FILE_BYTES == 100 * 1024 * 1024
    folder = tmp_path / "shared"
    folder.mkdir()
    holder = {"path": str(folder)}
    client, pairing, _ = _make_app_and_client(tmp_path, holder)
    headers = _authed_headers(client, pairing)

    # Lower limit temporarily in module/server to test 413 without allocating 100+ MB
    monkeypatch.setattr(ft_mod, "MAX_FILE_BYTES", 10)
    monkeypatch.setattr("mobile.server.MAX_FILE_BYTES", 10)

    r_big_up = client.post("/files/upload?name=big.bin", content=b"01234567890", headers=headers)
    assert r_big_up.status_code == 413
    assert not (folder / "big.bin").exists()

    (folder / "large_existing.bin").write_bytes(b"01234567890")
    r_big_dn = client.get("/files/download?name=large_existing.bin", headers=headers)
    assert r_big_dn.status_code == 413


def test_android_files_tab_present() -> None:
    root = Path(__file__).resolve().parent.parent
    api_kt = (root / "android/app/src/main/java/com/anka/companion/AnkaApiClient.kt").read_text(encoding="utf-8")
    main_kt = (root / "android/app/src/main/java/com/anka/companion/MainActivity.kt").read_text(encoding="utf-8")
    assert "fetchFiles" in api_kt and "/files/upload" in api_kt and "/files/download" in api_kt
    assert "FilesTab" in main_kt and '"Files"' in main_kt
