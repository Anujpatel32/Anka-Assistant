"""Privacy-conscious context awareness manager for ANKA."""
from __future__ import annotations

import os
import re

from config.settings import ConfigManager
from context.active_window import ActiveWindowInfo, get_active_window
from context.adapters import AppContext, adapt_window_context
from context.screen_reader import capture_and_read_screen

_SCREEN_CUES = re.compile(
    r"\b(this error|this screen|my screen|see my screen|on screen|on my screen|summarize this|read this|explain this|"
    r"what('?s| is) wrong|fix this|this email|this article|this page|this code|this video|this tab|"
    r"draft a reply|write a .*reply|what am i looking at)\b",
    re.IGNORECASE,
)


class ContextManager:
    """Provides on-demand active application and authorized screen context."""

    def __init__(self, config_manager: ConfigManager) -> None:
        self._cm = config_manager
        self._last_external_window: ActiveWindowInfo | None = None
        self._own_pid = os.getpid()

    def snapshot_foreground(self) -> ActiveWindowInfo | None:
        """Record the foreground window if it is not ANKA itself."""
        if not self._cm.config.privacy.context_awareness_enabled:
            return None
        info = get_active_window()
        if info is not None and info.pid != self._own_pid:
            self._last_external_window = info
        return self._last_external_window

    def needs_screen_read(self, user_text: str) -> bool:
        return bool(_SCREEN_CUES.search(user_text))

    def build_context_for_query(self, user_text: str) -> str:
        """Return context string only when context_awareness_enabled is True."""
        if not self._cm.config.privacy.context_awareness_enabled:
            return ""

        win = self.snapshot_foreground() or self._last_external_window
        if win is None:
            return ""

        adapted: AppContext = adapt_window_context(win)
        parts = [
            "Authorized active-screen context (do not claim you cannot see the screen when this is provided):",
            adapted.summary,
        ]

        if self.needs_screen_read(user_text):
            screen_text = capture_and_read_screen(win.hwnd)
            if screen_text:
                parts.append(f"Visible window text (authorized on-demand):\n{screen_text[:2500]}")
        return "\n".join(parts)
