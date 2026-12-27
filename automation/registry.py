"""Registers Phase 3 Windows PC & browser automation tools in ToolRegistry."""
from __future__ import annotations

from ai.tools import ToolDefinition, ToolRegistry
from automation import browser, file_manager, shell, windows_control
from security.permissions import RiskLevel


def register_phase3_tools(registry: ToolRegistry) -> None:
    tools = [
        ToolDefinition("open_app", "Open a Windows application (e.g. notepad, calculator, vscode, chrome)", RiskLevel.LOW, windows_control.open_application, windows_control.open_app_risk),
        ToolDefinition("close_app", "Close a running application by process name", RiskLevel.MEDIUM, windows_control.close_application),
        ToolDefinition("launch_dev_env", "Open a project folder in VS Code or terminal", RiskLevel.LOW, windows_control.launch_dev_environment),
        ToolDefinition("list_windows", "List currently open visible window titles", RiskLevel.LOW, windows_control.list_windows),
        ToolDefinition(
            "manage_window",
            "Focus, minimize, maximize, restore, or CLOSE a window by partial title (e.g. title_query='YouTube', action='close'; leave title_query empty for active window)",
            RiskLevel.LOW,
            windows_control.manage_window,
            risk_evaluator=lambda kw: RiskLevel.HIGH if str(kw.get("action", "")).strip().lower() == "close" else RiskLevel.LOW,
        ),
        ToolDefinition("click_ui_element", "Click a button, link, or video title ALREADY VISIBLE in the current tab/window (use for 'open this video', 'play this', 'click ...'; stays in current tab)", RiskLevel.LOW, windows_control.click_ui_element),
        ToolDefinition("control_volume", "Mute, unmute, increase, or decrease system volume", RiskLevel.LOW, windows_control.control_volume, allow_remote=True),
        ToolDefinition("type_text", "Type text into the currently focused window", RiskLevel.MEDIUM, windows_control.type_text),
        ToolDefinition("press_hotkey", "Press a keyboard shortcut such as ctrl+c or alt+tab", RiskLevel.MEDIUM, windows_control.press_hotkey),
        ToolDefinition("mouse_click", "Click the mouse at optional (x, y) coordinates", RiskLevel.MEDIUM, windows_control.mouse_click),
        ToolDefinition("mouse_scroll", "Scroll the mouse wheel up or down", RiskLevel.LOW, windows_control.mouse_scroll),
        ToolDefinition("take_screenshot", "Capture a screenshot of the primary screen", RiskLevel.LOW, windows_control.take_screenshot),
        ToolDefinition("list_directory", "List files and folders in a directory (e.g. downloads, desktop, or full path)", RiskLevel.LOW, file_manager.list_directory),
        ToolDefinition("open_file", "Open a file or folder with its default Windows application", RiskLevel.LOW, file_manager.open_file, file_manager.open_file_risk),
        ToolDefinition("create_folder", "Create a new folder", RiskLevel.MEDIUM, file_manager.create_folder),
        ToolDefinition("move_path", "Move or rename a file or folder", RiskLevel.MEDIUM, file_manager.move_path),
        ToolDefinition("delete_path", "Permanently delete a file or folder", RiskLevel.HIGH, file_manager.delete_path),
        ToolDefinition("search_files", "Search for files on the PC by name, file_type (e.g. pdf), and date_filter (today, yesterday, last_7_days, YYYY-MM-DD)", RiskLevel.LOW, file_manager.search_files),
        ToolDefinition("find_files", "Find files from a natural description like 'the PDF I downloaded yesterday'", RiskLevel.LOW, file_manager.find_files_natural, allow_remote=False),
        ToolDefinition("open_url", "Open a website URL in a new browser tab (only when asked to open a site or in a new tab)", RiskLevel.LOW, browser.open_url),
        ToolDefinition("youtube_action", "Navigate to YouTube home/subscriptions/history/search in a new tab (only when NOT clicking a video already on screen)", RiskLevel.LOW, browser.youtube_action),
        ToolDefinition(
            "browser_tab_action",
            "Control browser tabs: new_tab, close_tab, close_all_tabs, reopen_tab, next_tab, prev_tab, refresh, back, forward",
            RiskLevel.LOW,
            browser.browser_tab_action,
            risk_evaluator=lambda kw: RiskLevel.HIGH if str(kw.get("action", "")).strip().lower() in ("close_all_tabs", "close_all") else RiskLevel.LOW,
        ),
        ToolDefinition("read_webpage", "Navigate to a URL using Playwright and extract page text", RiskLevel.LOW, browser.automate_browser_read_page),
        ToolDefinition("list_chrome_profiles", "List available Google Chrome profiles with names, emails, and photo status", RiskLevel.LOW, browser.list_chrome_profiles),
        ToolDefinition("open_chrome_profile", "Open Chrome using a specific profile by name, email, or photo (profile_query)", RiskLevel.LOW, browser.open_chrome_profile),
        ToolDefinition("download_file", "Download a file from a direct URL into Downloads (url, filename)", RiskLevel.MEDIUM, browser.download_file),
        ToolDefinition("run_powershell", "Run a PowerShell command on Windows", RiskLevel.HIGH, shell.run_powershell),
    ]
    for tool in tools:
        registry.register(tool)
