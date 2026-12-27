"""Windows application, window, keyboard/mouse, volume, and screenshot control."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import psutil

from security.permissions import RiskLevel

from config.settings import DATA_DIR

_APP_ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "paint": "mspaint.exe",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "edge": "msedge",
    "chrome": "chrome",
    "settings": "ms-settings:",
    "whatsapp": "whatsapp:",
}

_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002


def _resolve_windows_executable(target: str) -> str | None:
    """Resolve an executable via PATH, Windows App Paths registry, or common install folders."""
    import shutil
    import winreg

    if Path(target).exists():
        return target
    if found := shutil.which(target):
        return found

    exe_name = target if target.lower().endswith(".exe") else f"{target}.exe"
    if found_exe := shutil.which(exe_name):
        return found_exe

    # Check Windows App Paths registry (HKCU & HKLM)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in (
            rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
            rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if val and Path(val.strip('"')).exists():
                        return val.strip('"')
            except OSError:
                continue

    # Check common Windows install locations & Start Menu shortcuts
    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("LocalAppData", "")) / "Programs",
    ]
    for root in roots:
        if root.exists():
            for match in root.glob(f"*/{exe_name}"):
                return str(match)
            for match in root.glob(f"*/*/{exe_name}"):
                return str(match)
    return None


def _app_name(name_or_path: str = "", **kwargs) -> str:
    return (
        name_or_path
        or kwargs.get("app_name")
        or kwargs.get("name")
        or kwargs.get("app")
        or kwargs.get("application")
        or kwargs.get("target")
        or next((str(v) for v in kwargs.values() if isinstance(v, str) and v.strip()), "")
    ).strip()


def open_app_risk(args: dict) -> RiskLevel:
    """Only built-in aliases open without asking."""
    return RiskLevel.LOW if _app_name(**args).lower() in _APP_ALIASES else RiskLevel.MEDIUM


def open_application(name_or_path: str = "", **kwargs) -> str:
    """Launch a Windows application by friendly name, executable, or URI."""
    raw = _app_name(name_or_path, **kwargs)
    if not raw:
        raise ValueError("Application name is required.")
    target = _APP_ALIASES.get(raw.lower(), raw)
    try:
        if target.endswith(":"):
            try:
                os.startfile(target)  # noqa: S606
            except OSError:
                if raw.lower() == "whatsapp":
                    import webbrowser

                    webbrowser.open("https://web.whatsapp.com")
                    return "Opening WhatsApp Web."
                raise
        else:
            resolved = _resolve_windows_executable(target)
            if not resolved:
                raise FileNotFoundError(f"'{raw}' is not installed or could not be found on this PC.")
            subprocess.Popen([resolved])
        return f"Opening {raw}."
    except Exception as exc:
        raise RuntimeError(f"Could not open '{raw}': {exc}") from exc


def close_application(process_name: str = "", **kwargs) -> str:
    """Close running processes matching process_name."""
    raw = (process_name or kwargs.get("name") or kwargs.get("app") or "").strip()
    target = raw.lower()
    if not target.endswith(".exe"):
        target_exe = f"{target}.exe"
    else:
        target_exe = target
    closed = 0
    for proc in psutil.process_iter(["name"]):
        try:
            pname = (proc.info["name"] or "").lower()
            if pname in (target, target_exe):
                proc.terminate()
                closed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if closed == 0:
        return f"No running process matched '{process_name}'."
    return f"Closed {closed} instance(s) of {process_name}."


def launch_dev_environment(project_path: str, ide: str = "code") -> str:
    """Open a project directory in VS Code or a terminal. No other programs."""
    p = Path(project_path).expanduser().resolve()
    if not p.is_dir():
        raise FileNotFoundError(f"Project folder does not exist: {p}")
    choice = ide.strip().lower()
    if choice in ("code", "vscode", "vs code"):
        # code is a .cmd file on Windows, so cmd.exe still parses the path.
        if any(c in str(p) for c in "&|<>^%"):
            raise ValueError("Folder path contains characters that are unsafe to launch.")
        exe = shutil.which("code")
        if not exe:
            raise FileNotFoundError("VS Code was not found on PATH.")
        subprocess.Popen([exe, str(p)])
    elif choice in ("terminal", "cmd", "powershell"):
        exe = "cmd.exe" if choice == "cmd" else "powershell.exe"
        subprocess.Popen([exe], cwd=str(p), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    else:
        raise ValueError(f"Unsupported IDE: {ide!r}")
    return f"Launched {choice} in {p}."


def list_windows() -> list[str]:
    """Return titles of visible top-level Windows."""
    user32 = ctypes.windll.user32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _enum_cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value.strip():
                    titles.append(buf.value.strip())
        return True

    user32.EnumWindows(_enum_cb, 0)
    return titles


def _find_hwnd(title_query: str) -> int | None:
    user32 = ctypes.windll.user32
    q = title_query.strip().lower()
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _enum_cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if q in buf.value.lower():
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(_enum_cb, 0)
    return found[0] if found else None


def manage_window(title_query: str = "", action: str = "focus", fallback_hwnd: int = 0) -> str:
    """Focus, minimize, maximize, restore, or close a window by title or active handle."""
    hwnd = _find_hwnd(title_query) if title_query.strip() else (fallback_hwnd or ctypes.windll.user32.GetForegroundWindow())
    if not hwnd:
        return f"No visible window matched '{title_query}'."
    label = f"'{title_query}'" if title_query.strip() else "active window"
    user32 = ctypes.windll.user32
    act = action.strip().lower()
    if act in ("focus", "switch", "activate"):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return f"Focused {label}."
    if act == "minimize":
        user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        return f"Minimized {label}."
    if act == "maximize":
        user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
        return f"Maximized {label}."
    if act == "restore":
        user32.ShowWindow(hwnd, 9)
        return f"Restored {label}."
    if act == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return f"Closed {label}."
    return f"Unsupported window action '{action}'."


def control_volume(action: str, steps: int = 3) -> str:
    """Mute, unmute, or adjust system volume using Windows media virtual keys."""
    user32 = ctypes.windll.user32
    act = action.strip().lower()
    if act in ("mute", "unmute", "toggle"):
        user32.keybd_event(_VK_VOLUME_MUTE, 0, 0, 0)
        user32.keybd_event(_VK_VOLUME_MUTE, 0, _KEYEVENTF_KEYUP, 0)
        return "Toggled system mute."
    vk = _VK_VOLUME_UP if act in ("up", "increase", "louder") else _VK_VOLUME_DOWN
    for _ in range(max(1, min(20, steps))):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
    return f"Adjusted volume {act}."


def type_text(text: str) -> str:
    """Type text into the active window using pywinauto."""
    from pywinauto.keyboard import send_keys

    send_keys(text, with_spaces=True, pause=0.01)
    return f"Typed {len(text)} characters."


def press_hotkey(keys: str) -> str:
    """Send a keyboard shortcut like 'ctrl+c' or 'alt+tab'."""
    from pywinauto.keyboard import send_keys

    mapping = {"ctrl": "^", "alt": "%", "shift": "+", "win": "{LWIN}"}
    parts = [p.strip().lower() for p in keys.split("+") if p.strip()]
    seq = ""
    for i, part in enumerate(parts):
        if part in mapping and i < len(parts) - 1:
            seq += mapping[part]
        elif len(part) == 1:
            seq += part
        else:
            seq += "{" + part.upper() + "}"
    send_keys(seq)
    return f"Pressed {keys}."


def _first_external_hwnd() -> int:
    """Return the top-most visible non-ANKA window handle."""
    user32 = ctypes.windll.user32
    own_pid = os.getpid()
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _enum_cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                pid_val = ctypes.wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
                if int(pid_val.value) != own_pid:
                    found.append(int(hwnd))
                    return False
        return True

    user32.EnumWindows(_enum_cb, 0)
    return found[0] if found else 0


def _is_own_hwnd(hwnd: int) -> bool:
    if not hwnd:
        return True
    pid_val = ctypes.wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
    return int(pid_val.value) == os.getpid()


def _focus_hwnd_preserve_state(hwnd: int) -> None:
    """Bring hwnd to foreground without un-maximizing it (only restore if minimized)."""
    if not hwnd:
        return
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE only when minimized
    user32.SetForegroundWindow(hwnd)


def click_ui_element(text_query: str = "", window_title: str = "", fallback_hwnd: int = 0, **kwargs) -> str:
    """Find and click a button, link, tab, or menu item by visible text (exact or fuzzy) using Windows UIA."""
    import difflib
    import re
    from pywinauto import Desktop, mouse

    raw_q = (
        text_query
        or kwargs.get("text")
        or kwargs.get("element")
        or kwargs.get("name")
        or kwargs.get("label")
        or kwargs.get("query")
        or kwargs.get("target")
        or next((str(v) for v in kwargs.values() if isinstance(v, str) and v.strip()), "")
    )
    q = re.sub(r"[^\w\s]", " ", raw_q.strip().lower())
    q = re.sub(r"\s+", " ", q).strip()
    if not q:
        raise ValueError("text_query cannot be empty.")

    hwnd = _find_hwnd(window_title) if window_title.strip() else fallback_hwnd
    if _is_own_hwnd(hwnd):
        fg = ctypes.windll.user32.GetForegroundWindow()
        hwnd = fg if not _is_own_hwnd(fg) else _first_external_hwnd()
    if not hwnd:
        raise RuntimeError("No target external window found.")

    _focus_hwnd_preserve_state(hwnd)
    win = Desktop(backend="uia").window(handle=hwnd)

    preferred_types = {"Button", "Hyperlink", "ListItem", "MenuItem", "TabItem", "RadioButton", "CheckBox"}
    queries = [q]
    if "size" in q:
        digits = "".join(ch for ch in q if ch.isdigit())
        if digits:
            queries.append(digits)
    q_words = [w for w in q.split() if len(w) >= 2]

    def _score(name_low: str, ctype: str) -> float:
        clean_name = re.sub(r"[^\w\s]", " ", name_low)
        clean_name = re.sub(r"\s+", " ", clean_name).strip()
        if any(cand == clean_name for cand in queries):
            return 2.0 + (0.2 if ctype in preferred_types else 0.0)
        if any(cand in clean_name for cand in queries):
            return 1.2 + (0.2 if ctype in preferred_types else 0.0)
        if not q_words:
            return 0.0
        name_words = clean_name.split()
        if not name_words:
            return 0.0
        word_scores = []
        for qw in q_words:
            best_w = max(difflib.SequenceMatcher(None, qw, nw).ratio() for nw in name_words)
            word_scores.append(best_w)
        avg_word = sum(word_scores) / len(word_scores)
        seq = difflib.SequenceMatcher(None, q, clean_name).ratio()
        score = max(avg_word, seq)
        if ctype in preferred_types:
            score += 0.08
        return score

    best_score = 0.0
    best_match = None
    for ctrl in win.descendants():
        try:
            raw_name = ctrl.window_text() or getattr(ctrl.element_info, "name", "") or ""
            name = re.sub(r"\s+", " ", raw_name.strip())
            if not name or len(name) > 140:
                continue
            rect = ctrl.rectangle()
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            ctype = getattr(ctrl.element_info, "control_type", "")
            sc = _score(name.lower(), ctype)
            if sc > best_score:
                best_score = sc
                best_match = (ctrl, name, rect)
            if sc >= 2.0:
                break
        except Exception:
            continue

    if best_match is not None and best_score >= 0.62:
        ctrl, name, rect = best_match
        try:
            ctrl.click_input()
            return f"Clicked '{name}'."
        except Exception:
            try:
                ctrl.invoke()
                return f"Clicked '{name}'."
            except Exception:
                mid = rect.mid_point()
                mouse.click(button="left", coords=(mid.x, mid.y))
                return f"Clicked '{name}'."
    return f"Could not find UI element matching '{text_query}'."


def mouse_click(x: int | None = None, y: int | None = None, button: str = "left") -> str:
    """Click at (x, y) or current cursor position."""
    from pywinauto import mouse

    if x is not None and y is not None:
        mouse.click(button=button, coords=(int(x), int(y)))
        return f"Clicked {button} at ({x}, {y})."
    user32 = ctypes.windll.user32
    pt = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    mouse.click(button=button, coords=(pt.x, pt.y))
    return f"Clicked {button} at ({pt.x}, {pt.y})."


def mouse_scroll(clicks: int = -5, fallback_hwnd: int = 0) -> str:
    """Scroll mouse wheel inside the target/active window (negative = down, positive = up)."""
    user32 = ctypes.windll.user32
    hwnd = fallback_hwnd
    if _is_own_hwnd(hwnd):
        fg = user32.GetForegroundWindow()
        hwnd = fg if not _is_own_hwnd(fg) else _first_external_hwnd()

    if hwnd:
        _focus_hwnd_preserve_state(hwnd)
        rect = ctypes.wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            cx = (rect.left + rect.right) // 2
            cy = (rect.top + rect.bottom) // 2
            user32.SetCursorPos(cx, cy)

    # MOUSEEVENTF_WHEEL = 0x0800, 120 units per notch
    user32.mouse_event(0x0800, 0, 0, int(clicks) * 120, 0)
    return f"Scrolled {'up' if clicks > 0 else 'down'}."


def take_screenshot(filename: str | None = None) -> str:
    """Capture primary screen to data/screenshots/ and return the file path."""
    from PySide6.QtGui import QGuiApplication

    out_dir = DATA_DIR / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = filename or f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    out_path = out_dir / name
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        raise RuntimeError("No primary screen available for screenshot.")
    pixmap = screen.grabWindow(0)
    if not pixmap.save(str(out_path), "PNG"):
        raise RuntimeError("Failed to save screenshot.")
    return str(out_path)
