"""Windows PC control & browser automation package (Phase 3)."""
from automation.browser import automate_browser_read_page, open_url
from automation.file_manager import (
    create_folder,
    delete_path,
    list_directory,
    move_path,
    open_file,
    resolve_user_path,
    search_files,
)
from automation.registry import register_phase3_tools
from automation.shell import classify_powershell_risk, run_powershell
from automation.windows_control import (
    close_application,
    control_volume,
    launch_dev_environment,
    list_windows,
    manage_window,
    mouse_click,
    mouse_scroll,
    open_application,
    press_hotkey,
    take_screenshot,
    type_text,
)

__all__ = [
    "automate_browser_read_page",
    "classify_powershell_risk",
    "close_application",
    "control_volume",
    "create_folder",
    "delete_path",
    "launch_dev_environment",
    "list_directory",
    "list_windows",
    "manage_window",
    "mouse_click",
    "mouse_scroll",
    "move_path",
    "open_application",
    "open_file",
    "open_url",
    "press_hotkey",
    "register_phase3_tools",
    "resolve_user_path",
    "run_powershell",
    "search_files",
    "take_screenshot",
    "type_text",
]
