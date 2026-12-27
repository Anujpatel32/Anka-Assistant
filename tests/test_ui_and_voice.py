"""Smoke tests for Red Orb UI, ChatPanel, SettingsDialog, and VoicePipeline."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from config.settings import ConfigManager
from core.events import OrbState
from interface.chat_panel import ChatPanel
from interface.orb_widget import RedOrbWidget
from interface.settings_dialog import SettingsDialog
from voice.pipeline import VoicePipeline


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_red_orb_states_and_paint() -> None:
    _get_app()
    orb = RedOrbWidget()
    for state in OrbState:
        orb.set_state(state)
        orb.repaint()
    orb.set_paused(True)
    orb.repaint()
    orb.close()


def test_chat_panel_and_settings_dialog(tmp_path: Path) -> None:
    _get_app()
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    chat = ChatPanel()
    chat.append_user_message("Hello ANKA")
    chat.begin_assistant_message()
    chat.append_assistant_chunk("Hi! How can I help?")
    chat.end_assistant_message()
    chat.close()

    dlg = SettingsDialog(cm)
    dlg.close()


def test_voice_pipeline_lifecycle(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    vp = VoicePipeline(cm)
    vp.set_paused(True)
    assert vp.is_paused is True
    assert vp.listen_once() is None
    vp.shutdown()
