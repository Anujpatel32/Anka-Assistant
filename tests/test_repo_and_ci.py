"""Repository metadata and license tests."""
from __future__ import annotations

from pathlib import Path


def test_mit_license_and_readme_reference() -> None:
    lic = Path("LICENSE")
    assert lic.exists()
    lic_text = lic.read_text(encoding="utf-8")
    assert "MIT License" in lic_text
    assert "Copyright (c) 2026 Anuj Patel" in lic_text

    readme = Path("README.md").read_text(encoding="utf-8")
    assert "MIT License" in readme
