"""Windows startup registry helper for optional quiet tray launch (off by default)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "ANKA_Assistant"


def build_startup_command(
    executable: str | None = None,
    main_script: Path | None = None,
    frozen: bool | None = None,
    minimized: bool = True,
) -> str:
    """Build the Windows Run command, passing --minimized for quiet tray startup."""
    exe = executable or sys.executable
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    flag = " --minimized" if minimized else ""
    if is_frozen:
        return f'"{exe}"{flag}'
    script = main_script or (Path(__file__).resolve().parent.parent / "main.py")
    return f'"{exe}" "{script}"{flag}'


def set_windows_startup(enabled: bool, winreg_module: Any = None) -> bool:
    """Enable or disable ANKA auto-start in HKCU Run registry key."""
    try:
        if winreg_module is None:
            import winreg as winreg_module  # type: ignore[no-redef]

        with winreg_module.OpenKey(
            winreg_module.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg_module.KEY_SET_VALUE,
        ) as key:
            if enabled:
                cmd = build_startup_command(minimized=True)
                winreg_module.SetValueEx(key, RUN_VALUE_NAME, 0, winreg_module.REG_SZ, cmd)
            else:
                try:
                    winreg_module.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False
