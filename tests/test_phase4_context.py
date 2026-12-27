"""Tests for Phase 4 context awareness, adapters, and privacy controls."""
from __future__ import annotations

from pathlib import Path

from config.settings import ConfigManager
from context.active_window import ActiveWindowInfo, get_active_window
from context.adapters import adapt_window_context
from context.manager import ContextManager
from context.screen_reader import ocr_image_windows


def test_adapt_window_context_categories() -> None:
    ide = adapt_window_context(ActiveWindowInfo(1, 100, "Code.exe", "main.py - Anka Assistant - Visual Studio Code"))
    assert ide.category == "ide"
    assert "main.py" in ide.summary

    email = adapt_window_context(ActiveWindowInfo(2, 101, "chrome.exe", "Inbox (3) - user@gmail.com - Gmail"))
    assert email.category == "email"

    browser = adapt_window_context(ActiveWindowInfo(3, 102, "msedge.exe", "Python Documentation - Microsoft Edge"))
    assert browser.category == "browser"

    term = adapt_window_context(ActiveWindowInfo(4, 103, "powershell.exe", "Windows PowerShell"))
    assert term.category == "terminal"


def test_context_manager_respects_privacy_setting(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    cm.update("privacy", context_awareness_enabled=False)
    ctx_mgr = ContextManager(cm)
    assert ctx_mgr.snapshot_foreground() is None
    assert ctx_mgr.build_context_for_query("Why am I getting this error?") == ""


def test_context_manager_screen_cue_detection(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    ctx_mgr = ContextManager(cm)
    assert ctx_mgr.needs_screen_read("Why am I getting this error?") is True
    assert ctx_mgr.needs_screen_read("Summarize this article") is True
    assert ctx_mgr.needs_screen_read("Tell me a joke") is False


def test_get_active_window_and_ocr_missing_file() -> None:
    win = get_active_window()
    assert win is None or isinstance(win, ActiveWindowInfo)
    assert ocr_image_windows("nonexistent_image_12345.png") == ""
