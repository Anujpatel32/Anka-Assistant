"""Tests for Phase 9 performance optimizations and packaging readiness."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.events import OrbState
from core.resources import get_resource_snapshot
from interface.orb_widget import RedOrbWidget


def test_orb_adaptive_timer_and_hide_stops_timer() -> None:
    app = QApplication.instance() or QApplication([])
    orb = RedOrbWidget()
    orb.show()
    app.processEvents()
    assert orb._timer.isActive() is True
    assert orb._timer.interval() == 66  # 15 FPS idle

    orb.set_state(OrbState.SPEAKING)
    assert orb._timer.interval() == 33  # 30 FPS active

    orb.hide()
    app.processEvents()
    assert orb._timer.isActive() is False
    orb.close()


def test_resource_snapshot_and_packaging_files() -> None:
    snap = get_resource_snapshot()
    assert snap.process_ram_mb > 0
    assert "playwright" not in sys.modules
    assert Path("ANKA.spec").exists()
    assert Path("build_exe.ps1").exists()
