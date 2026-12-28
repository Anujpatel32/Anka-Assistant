"""Tests for Task 2: PC status screen (CPU, RAM, disk, battery, top apps — no paths/cmdlines)."""
from __future__ import annotations

import base64
from types import SimpleNamespace

import psutil
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from core.resources import get_pc_status_details
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app


def test_pc_status_details_excludes_paths_and_command_lines(monkeypatch) -> None:
    fake_procs = [
        SimpleNamespace(info={"name": r"C:\Program Files\Chrome\chrome.exe", "memory_info": SimpleNamespace(rss=400 * 1024 * 1024), "cpu_percent": 12.5}),
        SimpleNamespace(info={"name": "python.exe", "memory_info": SimpleNamespace(rss=120 * 1024 * 1024), "cpu_percent": 3.0}),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: fake_procs)
    monkeypatch.setattr(psutil, "cpu_percent", lambda interval=None: 24.5)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(percent=61.0, used=4.9 * 1024**3, total=8.0 * 1024**3))
    monkeypatch.setattr(psutil, "disk_usage", lambda _p: SimpleNamespace(percent=70.0, free=50.0 * 1024**3))
    monkeypatch.setattr(psutil, "sensors_battery", lambda: SimpleNamespace(percent=82, power_plugged=True))

    details = get_pc_status_details(top_n=5)
    assert details["cpu_percent"] == 24.5
    assert details["ram_percent"] == 61.0
    assert details["disk_percent"] == 70.0
    assert details["battery_percent"] == 82
    assert details["battery_plugged"] is True
    assert details["top_apps"][0] == {"name": "chrome.exe", "ram_mb": 400.0, "cpu_percent": 12.5}
    for app in details["top_apps"]:
        assert set(app.keys()) == {"name", "ram_mb", "cpu_percent"}
        assert "\\" not in app["name"] and "/" not in app["name"]


def test_system_status_endpoint_returns_pc_metrics(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "mobile.server.get_pc_status_details",
        lambda: {
            "cpu_percent": 18.0,
            "ram_percent": 55.0,
            "ram_used_gb": 4.4,
            "ram_total_gb": 8.0,
            "disk_percent": 60.0,
            "disk_free_gb": 80.0,
            "battery_percent": 90,
            "battery_plugged": False,
            "top_apps": [{"name": "code.exe", "ram_mb": 350.0, "cpu_percent": 5.0}],
        },
    )
    pm = DevicePairingManager(db_path=tmp_path / "pair.db")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    app = create_mobile_app(
        MobileBridge(on_command=lambda c: c, on_control=lambda _: None, get_status=lambda: {"state": "idle"}),
        pairing_manager=pm,
    )
    client = TestClient(app)

    code = pm.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64}).json()["device_id"]
    pm.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    sess = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]

    r = client.get("/system_status", headers={"Authorization": f"Bearer {sess}", "X-Device-Id": dev_id})
    assert r.status_code == 200
    body = r.json()
    assert body["cpu_percent"] == 18.0
    assert body["disk_percent"] == 60.0
    assert body["battery_percent"] == 90
    assert body["top_apps"] == [{"name": "code.exe", "ram_mb": 350.0, "cpu_percent": 5.0}]
