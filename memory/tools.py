"""Registers Phase 5 personal memory tools in ToolRegistry."""
from __future__ import annotations

from ai.tools import ToolDefinition, ToolRegistry
from memory.learner import MemoryManager
from security.permissions import RiskLevel


def register_memory_tools(registry: ToolRegistry, memory_manager: MemoryManager) -> None:
    def _save(content: str = "", category: str = "user_approved_facts", key: str = "", **kwargs) -> str:
        text = (content or kwargs.get("fact") or kwargs.get("value") or "").strip()
        if not text:
            raise ValueError("Memory content is required.")
        item = memory_manager.save_fact(content=text, category=category, key=key, source="assistant")
        return f"Saved to {item.category}: {item.content}"

    def _search(query: str = "", **kwargs) -> str:
        q = (query or kwargs.get("keyword") or kwargs.get("q") or "").strip()
        items = memory_manager.search(q)
        if not items:
            return "No matching memories found."
        return "\n".join(f"[{m.id}] ({m.category}) {m.key}: {m.content}" for m in items)

    def _update(memory_id: int | str = 0, content: str = "", category: str = "", **kwargs) -> str:
        mid = int(memory_id or kwargs.get("id") or 0)
        text = (content or kwargs.get("value") or "").strip()
        if mid <= 0 or not text:
            raise ValueError("Valid memory_id and content are required.")
        ok = memory_manager.store.update_memory(mid, text, category=category.strip() or None)
        return f"Updated memory {mid}." if ok else f"Memory {mid} not found."

    def _delete(memory_id: int | str = 0, **kwargs) -> str:
        mid = int(memory_id or kwargs.get("id") or 0)
        if mid <= 0:
            raise ValueError("Valid memory_id is required.")
        ok = memory_manager.store.delete_memory(mid)
        return f"Deleted memory {mid}." if ok else f"Memory {mid} not found."

    registry.register(
        ToolDefinition(
            "save_memory",
            "Permanently save a user preference, project detail, or important fact to local SQLite memory (category, key, content)",
            RiskLevel.MEDIUM,
            _save,
        )
    )
    registry.register(
        ToolDefinition(
            "search_memory",
            "Search stored personal memories by keyword",
            RiskLevel.LOW,
            _search,
        )
    )
    registry.register(
        ToolDefinition(
            "update_memory",
            "Correct or update a stored personal memory by its numeric ID (memory_id, content, optional category)",
            RiskLevel.MEDIUM,
            _update,
            allow_remote=False,
        )
    )
    registry.register(
        ToolDefinition(
            "delete_memory",
            "Delete a stored memory by its numeric ID",
            RiskLevel.HIGH,
            _delete,
        )
    )
