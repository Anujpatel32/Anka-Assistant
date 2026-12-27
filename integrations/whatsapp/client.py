"""WhatsApp Desktop/Web integration with prepare-then-confirm sending."""
from __future__ import annotations

import ctypes
import time
import urllib.parse
import webbrowser

from automation.windows_control import _find_hwnd, open_application, press_hotkey, type_text


def open_whatsapp(**_kwargs) -> str:
    return open_application("whatsapp")


def draft_whatsapp_message(recipient: str, message: str) -> str:
    """Prepare a WhatsApp message draft for user review without sending."""
    return f"WhatsApp Draft\nTo: {recipient}\nMessage: {message}"


def _focus_whatsapp_window(wait_seconds: float = 5.0) -> int:
    hwnd = _find_hwnd("WhatsApp")
    if not hwnd:
        open_application("whatsapp")
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            time.sleep(0.35)
            hwnd = _find_hwnd("WhatsApp")
            if hwnd:
                time.sleep(0.8)  # allow UI to finish rendering
                break
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 9)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(0.35)
    return hwnd


def prepare_whatsapp_message(recipient: str, message: str) -> tuple[bool, str]:
    """Open contact chat and type message WITHOUT pressing Enter."""
    cleaned_target = recipient.strip()
    cleaned_msg = message.strip()
    digits = "".join(ch for ch in cleaned_target if ch.isdigit())
    if len(digits) >= 8:
        encoded_msg = urllib.parse.quote(cleaned_msg)
        webbrowser.open(f"https://web.whatsapp.com/send?phone={digits}&text={encoded_msg}")
        return True, f"Opened WhatsApp chat for {cleaned_target} with '{cleaned_msg}' typed."

    hwnd = _focus_whatsapp_window()
    if not hwnd:
        webbrowser.open("https://web.whatsapp.com")
        return False, f"Opened WhatsApp Web. Please select '{cleaned_target}' to send: {cleaned_msg}"

    press_hotkey("ctrl+f")
    time.sleep(0.3)
    press_hotkey("ctrl+a")
    press_hotkey("backspace")
    type_text(cleaned_target)
    time.sleep(1.0)
    press_hotkey("down")
    time.sleep(0.25)
    press_hotkey("enter")
    time.sleep(0.45)
    # Clear any leftover text in the message box before typing
    press_hotkey("ctrl+a")
    press_hotkey("backspace")
    type_text(cleaned_msg)
    return True, f"Typed '{cleaned_msg}' for {cleaned_target}."


def confirm_send_whatsapp() -> str:
    """Press Enter in the focused WhatsApp chat to send the prepared message."""
    hwnd = _focus_whatsapp_window(wait_seconds=1.5)
    if not hwnd:
        return "WhatsApp window not found to send."
    press_hotkey("enter")
    return "Message sent on WhatsApp."


def cancel_whatsapp_draft() -> str:
    """Clear the typed draft in WhatsApp without sending."""
    hwnd = _focus_whatsapp_window(wait_seconds=1.0)
    if hwnd:
        press_hotkey("ctrl+a")
        press_hotkey("backspace")
    return "Cancelled WhatsApp message."


def send_whatsapp_message(recipient: str, message: str) -> str:
    """Prepare and send an approved WhatsApp message."""
    ok, msg = prepare_whatsapp_message(recipient, message)
    if not ok:
        return msg
    time.sleep(0.2)
    return confirm_send_whatsapp()
