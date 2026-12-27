"""Launching programs must not bypass confirmation."""
import pytest

from ai.tools import ToolRegistry
from automation import file_manager, windows_control
from automation.registry import register_phase3_tools
from security.permissions import PermissionManager, RiskLevel


@pytest.mark.parametrize("name", ["a.exe", "a.bat", "a.ps1", "a.lnk", "a.js", "a.docm", "a.EXE", "noext"])
def test_runnable_files_are_high_risk(tmp_path, name):
    assert file_manager.open_file_risk({"path": str(tmp_path / name)}) == RiskLevel.HIGH


def test_documents_and_folders_are_low_risk(tmp_path):
    assert file_manager.open_file_risk({"path": str(tmp_path / "a.PDF")}) == RiskLevel.LOW
    assert file_manager.open_file_risk({"file": str(tmp_path)}) == RiskLevel.LOW


def test_denied_open_never_launches(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(file_manager.os, "startfile", launched.append, raising=False)
    target = tmp_path / "bad.exe"
    target.write_bytes(b"")
    registry = ToolRegistry(PermissionManager(confirm_callback=lambda _req: False))
    register_phase3_tools(registry)
    with pytest.raises(PermissionError):
        registry.execute("open_file", path=str(target))
    assert launched == []


def test_unknown_app_needs_confirmation():
    assert windows_control.open_app_risk({"name_or_path": r"C:\Temp\bad.exe"}) == RiskLevel.MEDIUM
    assert windows_control.open_app_risk({"app": "notepad"}) == RiskLevel.LOW


def test_dev_env_rejects_other_programs(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(windows_control.subprocess, "Popen", lambda *a, **k: launched.append(a))
    with pytest.raises(ValueError):
        windows_control.launch_dev_environment(str(tmp_path), ide="calc.exe")
    assert launched == []
