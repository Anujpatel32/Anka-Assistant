"""Tests for Task 8: Editable memory (view, correct, delete in UI and update_memory tool)."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ai.tools import ToolRegistry
from config.settings import ConfigManager
from interface.settings_dialog import SettingsDialog
from memory.learner import MemoryManager
from memory.store import MemoryStore
from memory.tools import register_memory_tools
from security.credentials import CredentialStore
from security.permissions import PermissionManager


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def test_settings_dialog_view_edit_and_delete_memory(tmp_path, monkeypatch) -> None:
    _app()
    cm = ConfigManager(tmp_path / "config.json")
    store = MemoryStore(db_path=tmp_path / "mem.db")
    mem_mgr = MemoryManager(cm, store=store)
    item = mem_mgr.save_fact("Laptop has 4 GB RAM", category="personal_profile", key="ram")

    monkeypatch.setattr(CredentialStore, "get_nvidia_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_groq_api_key", staticmethod(lambda: None))
    monkeypatch.setattr(CredentialStore, "get_or_create_mobile_token", classmethod(lambda cls: "test-tok"))

    dlg = SettingsDialog(cm, memory_manager=mem_mgr)
    assert dlg._mem_list.count() == 1
    assert "4 GB RAM" in dlg._mem_list.item(0).text()

    dlg._mem_list.setCurrentRow(0)
    assert dlg._edit_selected_memory("Laptop has 8 GB RAM") is True
    assert store.get_memory(item.id).content == "Laptop has 8 GB RAM"
    assert "8 GB RAM" in dlg._mem_list.item(0).text()

    dlg._mem_list.setCurrentRow(0)
    dlg._delete_selected_memory()
    assert dlg._mem_list.count() == 0
    assert store.get_memory(item.id) is None
    dlg.close()


def test_update_memory_tool_requires_confirmation_and_blocks_phone(tmp_path) -> None:
    cm = ConfigManager(tmp_path / "config.json")
    store = MemoryStore(db_path=tmp_path / "mem.db")
    mem_mgr = MemoryManager(cm, store=store)
    item = mem_mgr.save_fact("Prefers tea", category="preferences", key="drink")

    pm_allow = PermissionManager(confirm_callback=lambda _r: True)
    reg = ToolRegistry(pm_allow)
    register_memory_tools(reg, mem_mgr)

    out = reg.execute("update_memory", memory_id=item.id, content="Prefers black coffee", origin="local")
    assert "Updated memory" in out
    assert store.get_memory(item.id).content == "Prefers black coffee"

    try:
        reg.execute("update_memory", memory_id=item.id, content="Hacked", origin="remote")
        assert False, "Expected PermissionError when calling update_memory from phone"
    except PermissionError:
        pass
    assert store.get_memory(item.id).content == "Prefers black coffee"
