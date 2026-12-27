"""Tests for Phase 3 Windows PC & browser automation."""
from __future__ import annotations

from pathlib import Path

from ai.tools import ToolRegistry
from automation.file_manager import create_folder, delete_path, list_directory, move_path, search_files
from automation.intent_router import route_direct_command
from automation.registry import register_phase3_tools
from automation.shell import classify_powershell_risk, run_powershell
from automation.windows_control import list_windows
from security.permissions import PermissionManager, RiskLevel


def test_file_manager_operations(tmp_path: Path) -> None:
    sub = tmp_path / "docs"
    create_folder(str(sub))
    assert sub.is_dir()

    f1 = sub / "notes.txt"
    f1.write_text("hello", encoding="utf-8")

    entries = list_directory(str(sub))
    assert any("notes.txt" in e for e in entries)

    found = search_files("notes", root=str(tmp_path))
    assert len(found) == 1

    moved = tmp_path / "moved_notes.txt"
    move_path(str(f1), str(moved))
    assert moved.exists() and not f1.exists()

    delete_path(str(moved))
    assert not moved.exists()


def test_powershell_risk_classification_and_exec() -> None:
    assert classify_powershell_risk("Get-Date") == RiskLevel.MEDIUM
    assert classify_powershell_risk("Remove-Item C:\\temp\\x.txt -Force") == RiskLevel.HIGH

    out = run_powershell("Write-Output 'anka-ok'")
    assert "anka-ok" in out


def test_list_windows_returns_list() -> None:
    wins = list_windows()
    assert isinstance(wins, list)


def test_phase3_tool_registry_enforces_permissions(tmp_path: Path) -> None:
    pm = PermissionManager(confirm_callback=lambda req: False)
    reg = ToolRegistry(pm)
    register_phase3_tools(reg)

    # Low risk works without prompt
    f = tmp_path / "a.txt"
    f.write_text("hi", encoding="utf-8")
    entries = reg.execute("list_directory", target=str(tmp_path), origin="local", path=str(tmp_path))
    assert any("a.txt" in e for e in entries)

    # High risk is blocked when confirmation returns False
    try:
        reg.execute("delete_path", target=str(f), path=str(f))
        assert False, "Expected PermissionError"
    except PermissionError:
        assert f.exists()

    # YouTube & browser tab & UI click tools are registered
    for name in ("youtube_action", "browser_tab_action", "click_ui_element", "manage_window"):
        assert reg.get(name) is not None


def test_direct_intent_router() -> None:
    r1 = route_direct_command("close Facebook tab")
    assert r1 is not None and r1.tool_name == "browser_tab_action"
    assert r1.args["action"] == "close_tab" and r1.args["window_title"] == "Facebook"

    r2 = route_direct_command("close Task Manager")
    assert r2 is not None and r2.tool_name == "manage_window"
    assert r2.args["action"] == "close" and r2.args["title_query"] == "Task Manager"

    r3 = route_direct_command("minimize")
    assert r3 is not None and r3.tool_name == "manage_window" and r3.args["action"] == "minimize"

    r4 = route_direct_command("scroll down")
    assert r4 is not None and r4.tool_name == "mouse_scroll" and r4.args["clicks"] < 0

    r5 = route_direct_command("click Subscribe")
    assert r5 is not None and r5.tool_name == "click_ui_element" and r5.args["text_query"] == "Subscribe"

    r6 = route_direct_command("change tab to Nvidia")
    assert r6 is not None and r6.tool_name == "browser_tab_action"
    assert r6.args["action"] == "switch_to_tab" and r6.args["tab_query"] == "Nvidia"

    r7 = route_direct_command("click on Nvidia tab")
    assert r7 is not None and r7.tool_name == "browser_tab_action"
    assert r7.args["action"] == "switch_to_tab" and r7.args["tab_query"] == "Nvidia"

    assert route_direct_command("explain quantum physics") is None
