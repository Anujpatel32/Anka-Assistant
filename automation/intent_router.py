"""Fast deterministic local intent router for direct desktop and browser commands."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RoutedToolCall:
    tool_name: str
    args: dict[str, Any]


_CLOSE_TAB_RE = re.compile(r"^(?:please\s+)?close\s+(?:this\s+|current\s+)?tab$", re.IGNORECASE)
_CLOSE_ALL_TABS_RE = re.compile(r"^(?:please\s+)?close\s+all\s+tabs$", re.IGNORECASE)
_CLOSE_NAMED_TAB_RE = re.compile(r"^(?:please\s+)?close\s+(?:the\s+)?(.+?)\s+tab$", re.IGNORECASE)
_CLOSE_WINDOW_RE = re.compile(r"^(?:please\s+)?close\s+(?:the\s+)?(.+)$", re.IGNORECASE)
_WINDOW_ACTION_RE = re.compile(
    r"^(?:please\s+)?(minimize|minimise|maximize|maximise|restore)(?:\s+(?:the\s+)?(.+))?$",
    re.IGNORECASE,
)
_TAB_COMMANDS = {
    "new tab": "new_tab",
    "open new tab": "new_tab",
    "reopen tab": "reopen_tab",
    "reopen closed tab": "reopen_tab",
    "next tab": "next_tab",
    "previous tab": "prev_tab",
    "prev tab": "prev_tab",
    "refresh": "refresh",
    "refresh page": "refresh",
    "reload": "refresh",
    "go back": "back",
    "go forward": "forward",
}


_SITE_SHORTCUTS = {
    "youtube": "https://www.youtube.com",
    "facebook": "https://www.facebook.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
}

_APP_SHORTCUTS = {
    "whatsapp", "notepad", "calculator", "calc", "chrome", "edge",
    "vscode", "vs code", "code", "explorer", "file explorer", "settings",
    "cmd", "powershell", "terminal", "paint",
}

_HINDI_TARGET_ALIASES = {
    "यूट्यूब": "youtube",
    "फेसबुक": "facebook",
    "जीमेल": "gmail",
    "गूगल": "google",
    "व्हाट्सएप": "whatsapp",
    "नोटपैड": "notepad",
    "क्रोम": "chrome",
    "कैलकुलेटर": "calculator",
    "सेटिंग्स": "settings",
}


def _route_open_target(raw_target: str) -> RoutedToolCall | None:
    target = _HINDI_TARGET_ALIASES.get(raw_target.strip(), raw_target.strip())
    t_low = target.lower()
    if t_low in _SITE_SHORTCUTS:
        return RoutedToolCall("open_url", {"url": _SITE_SHORTCUTS[t_low]})
    if t_low in _APP_SHORTCUTS:
        return RoutedToolCall("open_app", {"name_or_path": target})
    return None


def _route_hindi_hinglish(text: str, low: str) -> RoutedToolCall | None:
    if re.search(r"\b(saare|sabhi|all)\s+tabs?\s+(band|close)\s*(karo|kardo|kar\s+do)?\b", low):
        return RoutedToolCall("browser_tab_action", {"action": "close_all_tabs"})
    if re.search(r"\b(yeh|ye|this)?\s*tab\s+(band|close)\s*(karo|kardo|kar\s+do)\b", low):
        return RoutedToolCall("browser_tab_action", {"action": "close_tab"})

    if m := re.match(r"^(.+?)\s+tab\s+(?:par\s+jao|pe\s+jao|kholo|khol\s+do)$", low):
        return RoutedToolCall("browser_tab_action", {"action": "switch_to_tab", "tab_query": m.group(1).strip()})

    if m := re.match(r"^(.+?)\s+(?:band|close)\s*(?:karo|kardo|kar\s+do)$", text, re.IGNORECASE):
        raw = m.group(1).strip()
        target = _HINDI_TARGET_ALIASES.get(raw, raw)
        if target.lower() in ("awaaz", "awaz", "volume"):
            return RoutedToolCall("control_volume", {"action": "mute"})
        return RoutedToolCall("manage_window", {"title_query": target, "action": "close"})

    if low in ("minimize karo", "chhota karo", "window chhota karo"):
        return RoutedToolCall("manage_window", {"title_query": "", "action": "minimize"})
    if low in ("maximize karo", "bada karo", "window bada karo"):
        return RoutedToolCall("manage_window", {"title_query": "", "action": "maximize"})

    if low in ("niche scroll karo", "neeche scroll karo", "niche jao", "neeche jao", "नीचे स्क्रॉल करो"):
        return RoutedToolCall("mouse_scroll", {"clicks": -6})
    if low in ("upar scroll karo", "oopar scroll karo", "upar jao", "oopar jao", "ऊपर स्क्रॉल करो"):
        return RoutedToolCall("mouse_scroll", {"clicks": 6})

    if low in ("awaaz badhao", "awaz badhao", "volume badhao", "आवाज़ बढ़ाओ"):
        return RoutedToolCall("control_volume", {"action": "up"})
    if low in ("awaaz kam karo", "awaz kam karo", "volume kam karo", "आवाज़ कम करो"):
        return RoutedToolCall("control_volume", {"action": "down"})
    if low in ("mute karo", "awaaz band karo", "awaz band karo"):
        return RoutedToolCall("control_volume", {"action": "mute"})

    if low in ("screenshot lo", "screenshot lelo", "screenshot le lo", "स्क्रीनशॉट लो"):
        return RoutedToolCall("take_screenshot", {})

    if re.search(r"\b(subah|aaj)\s+ke\s+(e?mails?|mails)\b", low) or low in ("mere emails check karo", "aaj ke emails dikhao"):
        return RoutedToolCall("search_emails", {"query": "morning"})

    if m := re.match(r"^(.+?)\s+(?:kholo|khol\s+do|kholdo|chalu\s+karo|खोलो|खोल\s+दो)$", text, re.IGNORECASE):
        return _route_open_target(m.group(1))
    return None


def route_direct_command(user_text: str) -> RoutedToolCall | None:
    """Match unambiguous desktop/browser commands for instant local execution."""
    text = user_text.strip().rstrip(".!?")
    low = text.lower()

    if low in _TAB_COMMANDS:
        return RoutedToolCall("browser_tab_action", {"action": _TAB_COMMANDS[low]})

    if _CLOSE_ALL_TABS_RE.match(text):
        return RoutedToolCall("browser_tab_action", {"action": "close_all_tabs"})

    if _CLOSE_TAB_RE.match(text):
        return RoutedToolCall("browser_tab_action", {"action": "close_tab"})

    if m := _CLOSE_NAMED_TAB_RE.match(text):
        target = m.group(1).strip()
        return RoutedToolCall("browser_tab_action", {"action": "close_tab", "window_title": target})

    if m := re.match(
        r"^(?:please\s+)?(?:switch\s+to|focus)\s+(?:the\s+)?(.+?)(?:\s+from\s+taskbar)?$",
        text,
        re.IGNORECASE,
    ):
        return RoutedToolCall("manage_window", {"title_query": m.group(1).strip(), "action": "focus"})

    if m := re.match(
        r"^(?:please\s+)?open\s+(?:the\s+)?(.+?)\s+from\s+taskbar$",
        text,
        re.IGNORECASE,
    ):
        return RoutedToolCall("manage_window", {"title_query": m.group(1).strip(), "action": "focus"})

    if m := re.match(
        r"^(?:please\s+)?(?:change|switch|go)(?:\s+tab)?\s+to\s+(.+?)(?:\s+tab)?$",
        text,
        re.IGNORECASE,
    ):
        return RoutedToolCall("browser_tab_action", {"action": "switch_to_tab", "tab_query": m.group(1).strip()})

    if m := re.match(r"^(?:please\s+)?(?:click|open)\s+(?:on\s+)?(.+?)\s+tab$", text, re.IGNORECASE):
        return RoutedToolCall("browser_tab_action", {"action": "switch_to_tab", "tab_query": m.group(1).strip()})

    if m := _WINDOW_ACTION_RE.match(text):
        act = m.group(1).lower().replace("minimise", "minimize").replace("maximise", "maximize")
        target = (m.group(2) or "").strip()
        return RoutedToolCall("manage_window", {"title_query": target, "action": act})

    if m := _CLOSE_WINDOW_RE.match(text):
        target = m.group(1).strip()
        if target.lower() in ("window", "this window", "active window"):
            return RoutedToolCall("manage_window", {"title_query": "", "action": "close"})
        return RoutedToolCall("manage_window", {"title_query": target, "action": "close"})

    if re.search(r"\b(morning|today'?s?)\s+(e?mails?|inbox)\b", low) or re.search(
        r"\b(summari[sz]e|read|check)\s+(my\s+)?(e?mails?|inbox)(\s+of\s+today)?\b", low
    ):
        return RoutedToolCall("search_emails", {"query": "morning"})

    if low in ("scroll down", "scroll down more", "go down"):
        return RoutedToolCall("mouse_scroll", {"clicks": -6})
    if low in ("scroll up", "scroll up more", "go up"):
        return RoutedToolCall("mouse_scroll", {"clicks": 6})
    if low in ("pause", "pause video", "play video", "resume video"):
        return RoutedToolCall("press_hotkey", {"keys": "k"})
    if low in ("fullscreen", "full screen", "exit fullscreen", "exit full screen"):
        return RoutedToolCall("press_hotkey", {"keys": "f"})
    if m := re.match(r"^(?:please\s+)?click\s+(?:on\s+)?(.+)$", text, re.IGNORECASE):
        return RoutedToolCall("click_ui_element", {"text_query": m.group(1).strip()})

    if low in ("take screenshot", "take a screenshot", "screenshot"):
        return RoutedToolCall("take_screenshot", {})

    if m := re.match(r"^(?:please\s+)?open\s+(?:the\s+)?(.+)$", text, re.IGNORECASE):
        routed = _route_open_target(m.group(1))
        if routed is not None:
            return routed

    return _route_hindi_hinglish(text, low)

    if low in ("mute", "unmute", "mute volume", "unmute volume"):
        return RoutedToolCall("control_volume", {"action": "mute"})
    if low in ("volume up", "increase volume", "louder"):
        return RoutedToolCall("control_volume", {"action": "up"})
    if low in ("volume down", "decrease volume", "quieter"):
        return RoutedToolCall("control_volume", {"action": "down"})

    return None
