"""Tests for GitHub Actions CI workflow configuration."""
from __future__ import annotations

from pathlib import Path


def test_github_actions_ci_workflow() -> None:
    ci_file = Path(".github/workflows/ci.yml")
    assert ci_file.exists()
    content = ci_file.read_text(encoding="utf-8")
    assert "windows-latest" in content
    assert '"3.11"' in content or "3.11" in content
    assert "timeout-minutes: 15" in content
    assert "pytest" in content
