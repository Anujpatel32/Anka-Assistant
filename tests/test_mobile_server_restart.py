"""Failing-first test for MobileServerManager stop() -> start() restart on Settings save."""
from __future__ import annotations

import socket
import time
from pathlib import Path

from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, MobileServerManager


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_port(port: int, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def test_mobile_server_stop_then_immediate_start_rebinds_port(tmp_path: Path) -> None:
    port = _free_port()
    mgr = MobileServerManager(
        bridge=MobileBridge(on_command=lambda c: "ok", on_control=lambda a: None, get_status=lambda: {"state": "idle"}),
        pairing_manager=DevicePairingManager(db_path=tmp_path / "pair.db"),
    )
    try:
        mgr.start(host="127.0.0.1", port=port)
        assert _wait_port(port), "Server did not start initially"

        # Simulate _reload_after_settings: stop() then immediate start()
        mgr.stop()
        mgr.start(host="127.0.0.1", port=port)
        time.sleep(0.3)
        assert _wait_port(port, timeout=3.0), "Server stopped listening after stop() -> start() restart"
    finally:
        mgr.stop()
