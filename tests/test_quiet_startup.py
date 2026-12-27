"""Tests for Task 9: Optional quiet Windows startup in tray (off by default)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from config.settings import ConfigManager, UIConfig
from core import controller as ctrl_mod
from core.startup import RUN_KEY_PATH, RUN_VALUE_NAME, build_startup_command, set_windows_startup


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def test_windows_startup_is_off_by_default(tmp_path) -> None:
    ui = UIConfig()
    assert ui.start_with_windows is False
    assert ui.start_minimized is False

    cm = ConfigManager(tmp_path / "config.json")
    assert cm.config.ui.start_with_windows is False
    assert cm.config.ui.start_minimized is False


def test_build_startup_command_and_registry_helper(tmp_path) -> None:
    cmd_py = build_startup_command(
        executable=r"C:\Python311\python.exe",
        main_script=Path(r"C:\ANKA\main.py"),
        frozen=False,
        minimized=True,
    )
    assert cmd_py == '"C:\\Python311\\python.exe" "C:\\ANKA\\main.py" --minimized'

    cmd_exe = build_startup_command(
        executable=r"C:\ANKA\ANKA.exe",
        frozen=True,
        minimized=True,
    )
    assert cmd_exe == '"C:\\ANKA\\ANKA.exe" --minimized'

    fake_reg = MagicMock()
    fake_reg.HKEY_CURRENT_USER = 1
    fake_reg.KEY_SET_VALUE = 2
    fake_reg.REG_SZ = 1
    key_ctx = fake_reg.OpenKey.return_value.__enter__.return_value

    assert set_windows_startup(True, winreg_module=fake_reg) is True
    fake_reg.OpenKey.assert_called_with(1, RUN_KEY_PATH, 0, 2)
    key_ctx.SetValueEx if hasattr(key_ctx, "SetValueEx") else None
    assert fake_reg.SetValueEx.call_args.args[1] == RUN_VALUE_NAME
    assert "--minimized" in fake_reg.SetValueEx.call_args.args[4]

    assert set_windows_startup(False, winreg_module=fake_reg) is True
    fake_reg.DeleteValue.assert_called_with(key_ctx, RUN_VALUE_NAME)


def test_controller_starts_quietly_in_tray_when_minimized(tmp_path, monkeypatch) -> None:
    _app()
    cm = ConfigManager(tmp_path / "config.json")

    fake_orb = MagicMock()
    fake_chat = MagicMock()
    fake_tray = MagicMock()
    fake_voice = MagicMock()
    fake_proactive = MagicMock()
    fake_mobile = MagicMock()

    monkeypatch.setattr(ctrl_mod, "RedOrbWidget", lambda *a, **kw: fake_orb)
    monkeypatch.setattr(ctrl_mod, "ChatPanel", lambda *a, **kw: fake_chat)
    monkeypatch.setattr(ctrl_mod, "AnkaSystemTray", lambda *a, **kw: fake_tray)
    monkeypatch.setattr(ctrl_mod, "VoicePipeline", lambda *a, **kw: fake_voice)
    monkeypatch.setattr(ctrl_mod, "ProactiveAgent", lambda *a, **kw: fake_proactive)
    monkeypatch.setattr(ctrl_mod, "MobileServerManager", lambda *a, **kw: fake_mobile)

    c = ctrl_mod.AnkaController(cm, start_minimized=True)
    fake_orb.show.assert_not_called()
    fake_chat.show.assert_not_called()
    fake_tray.show.assert_called_once()
    c._voice.stop_background_listener.assert_not_called()
