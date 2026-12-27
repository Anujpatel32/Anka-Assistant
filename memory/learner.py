"""Preference learning, memory context injection, and memory tools."""
from __future__ import annotations

import re

from config.settings import ConfigManager
from memory.store import MEMORY_CATEGORIES, MemoryItem, MemoryStore

_SENSITIVE_HINTS = re.compile(
    r"\b(password|pin|bank|card|aadhaar|pan|ssn|secret|address|phone|salary|medical|health)\b",
    re.IGNORECASE,
)


class MemoryManager:
    """Coordinates personal memory retrieval, safe learning, and prompt context."""

    def __init__(self, config_manager: ConfigManager, store: MemoryStore | None = None) -> None:
        self._cm = config_manager
        self.store = store or MemoryStore()

    def is_learning_enabled(self) -> bool:
        return bool(self._cm.config.privacy.memory_learning_enabled)

    def is_potentially_sensitive(self, text: str) -> bool:
        return bool(_SENSITIVE_HINTS.search(text))

    def save_fact(
        self,
        content: str,
        category: str = "user_approved_facts",
        key: str = "",
        source: str = "user",
    ) -> MemoryItem:
        if not self.is_learning_enabled():
            raise PermissionError("Memory learning is currently disabled in Settings.")
        cat = category if category in MEMORY_CATEGORIES else "user_approved_facts"
        derived_key = key.strip() or content.strip()[:48]
        return self.store.save_memory(category=cat, key=derived_key, content=content, source=source)

    def search(self, query: str, limit: int = 8) -> list[MemoryItem]:
        return self.store.search_memory(query=query, limit=limit)

    def build_memory_context(self, user_text: str, max_items: int = 6) -> str:
        """Retrieve relevant stored facts & preferences for the current query."""
        tokens = [t for t in re.findall(r"[A-Za-z0-9_]{3,}", user_text)][:4]
        matched: dict[int, MemoryItem] = {}
        for tok in tokens:
            for item in self.store.search_memory(tok, limit=3):
                matched[item.id] = item
        # Also include top profile/preferences
        for cat in ("personal_profile", "preferences", "projects"):
            for item in self.store.list_memories(category=cat, limit=2):
                matched[item.id] = item

        if not matched:
            return ""
        lines = [f"- [{m.category}] {m.key}: {m.content}" for m in list(matched.values())[:max_items]]
        return "Known user memory (local SQLite):\n" + "\n".join(lines)
