"""Context awareness package (Phase 4)."""
from context.active_window import ActiveWindowInfo, get_active_window
from context.adapters import AppContext, adapt_window_context
from context.manager import ContextManager
from context.screen_reader import capture_and_read_screen, extract_window_uia_text, ocr_image_windows

__all__ = [
    "ActiveWindowInfo",
    "AppContext",
    "ContextManager",
    "adapt_window_context",
    "capture_and_read_screen",
    "extract_window_uia_text",
    "get_active_window",
    "ocr_image_windows",
]
