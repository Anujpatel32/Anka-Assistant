"""Tests for Phase 5 SQLite personal memory, learner, and tools."""
from __future__ import annotations

import json
from pathlib import Path

from ai.tools import ToolRegistry
from config.settings import ConfigManager
from memory.learner import MemoryManager
from memory.store import MemoryStore
from memory.tools import register_memory_tools
from security.permissions import PermissionManager


def test_memory_store_crud_and_export(tmp_path: Path) -> None:
    store = MemoryStore(db_path=tmp_path / "mem.db")
    m1 = store.save_memory("preferences", "language", "Prefers Hinglish and concise answers")
    assert m1.id > 0
    # Upsert same category + key
    m1_updated = store.save_memory("preferences", "language", "Prefers English technical details")
    assert m1_updated.id == m1.id
    assert "English" in m1_updated.content

    store.save_memory("projects", "anka", "Building ANKA personal AI assistant")
    hits = store.search_memory("ANKA")
    assert len(hits) == 1 and hits[0].key == "anka"

    assert store.update_memory(m1.id, "Prefers medium-length answers") is True
    assert store.get_memory(m1.id).content == "Prefers medium-length answers"  # type: ignore[union-attr]

    export_file = tmp_path / "export.json"
    store.export_memory(export_file)
    exported = json.loads(export_file.read_text(encoding="utf-8"))
    assert len(exported) == 2

    assert store.delete_memory(m1.id) is True
    assert len(store.list_memories()) == 1
    assert store.clear_memories() == 1
    assert store.list_memories() == []


def test_memory_manager_learning_toggle_and_context(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    store = MemoryStore(db_path=tmp_path / "mem.db")
    mm = MemoryManager(cm, store=store)

    mm.save_fact("Building ANKA desktop assistant in Python", category="projects", key="anka_project")
    ctx = mm.build_memory_context("How is my anka project going?")
    assert "anka_project" in ctx

    assert mm.is_potentially_sensitive("My bank password is 123") is True
    assert mm.is_potentially_sensitive("I like dark mode") is False

    cm.update("privacy", memory_learning_enabled=False)
    try:
        mm.save_fact("Should fail when disabled")
        assert False, "Expected PermissionError"
    except PermissionError:
        pass


def test_memory_tools_enforce_permissions(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    mm = MemoryManager(cm, store=MemoryStore(db_path=tmp_path / "mem.db"))
    reg = ToolRegistry(PermissionManager(confirm_callback=lambda req: False))
    register_memory_tools(reg, mm)

    # Search is LOW risk
    assert "No matching" in reg.execute("search_memory", origin="local", query="anything")

    # Save is MEDIUM risk -> denied when confirm_callback returns False
    try:
        reg.execute("save_memory", content="User likes Python")
        assert False, "Expected PermissionError"
    except PermissionError:
        pass
