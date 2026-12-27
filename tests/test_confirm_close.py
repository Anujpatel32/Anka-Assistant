"""Tests for Task 4 confirmation before closing a window or all tabs."""
from __future__ import annotations

from ai.tools import ToolRegistry
from automation import browser, windows_control
from automation.registry import register_phase3_tools
from security.permissions import ActionRequest, PermissionManager, RiskLevel


def test_close_window_requires_confirmation_while_minimize_does_not(monkeypatch) -> None:
    seen: list[ActionRequest] = []
    pm = PermissionManager(confirm_callback=lambda req: seen.append(req) or False)
    reg = ToolRegistry(pm)
    register_phase3_tools(reg)

    monkeypatch.setattr(windows_control, "manage_window", lambda **_kw: "ok")
    reg._tools["manage_window"].handler = lambda **_kw: "ok"

    # Minimize is LOW risk -> executes without confirmation
    assert reg.execute("manage_window", title_query="Chrome", action="minimize", origin="local") == "ok"
    assert seen == []

    # Close window is HIGH risk -> blocked when confirmation denies
    try:
        reg.execute("manage_window", title_query="Chrome", action="close", origin="local")
        assert False, "Expected PermissionError"
    except PermissionError:
        assert len(seen) == 1
        assert seen[0].risk == RiskLevel.HIGH


def test_close_all_tabs_requires_confirmation_while_new_tab_does_not() -> None:
    seen: list[ActionRequest] = []
    pm = PermissionManager(confirm_callback=lambda req: seen.append(req) or False)
    reg = ToolRegistry(pm)
    register_phase3_tools(reg)

    reg._tools["browser_tab_action"].handler = lambda **_kw: "tab ok"

    # new_tab is LOW risk -> executes without confirmation
    assert reg.execute("browser_tab_action", action="new_tab", origin="local") == "tab ok"
    assert seen == []

    # close_all_tabs is HIGH risk -> blocked when confirmation denies
    try:
        reg.execute("browser_tab_action", action="close_all_tabs", origin="local")
        assert False, "Expected PermissionError"
    except PermissionError:
        assert len(seen) == 1
        assert seen[0].risk == RiskLevel.HIGH
