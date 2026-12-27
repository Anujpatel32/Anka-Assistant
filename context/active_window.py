"""Active window detection using Windows user32 and psutil."""
from __future__ import annotations

import ctypes
import ctypes.wintypes
from dataclasses import dataclass

import psutil


@dataclass(frozen=True)
class ActiveWindowInfo:
    hwnd: int
    pid: int
    process_name: str
    title: str


def get_active_window() -> ActiveWindowInfo | None:
    """Return metadata for the current foreground Windows application."""
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None

    length = user32.GetWindowTextLengthW(hwnd)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()

    pid_val = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
    pid = int(pid_val.value)

    proc_name = ""
    if pid > 0:
        try:
            proc_name = psutil.Process(pid).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            proc_name = ""

    return ActiveWindowInfo(hwnd=int(hwnd), pid=pid, process_name=proc_name, title=title)
