"""Safe Windows file and folder management for ANKA."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from security.permissions import RiskLevel


def resolve_user_path(raw_path: str) -> Path:
    """Resolve common folder shortcuts (downloads, desktop, documents, home) or full paths."""
    cleaned = raw_path.strip().strip('"').strip("'")
    low = cleaned.lower()
    home = Path.home()
    shortcuts = {
        "home": home,
        "downloads": home / "Downloads",
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "pictures": home / "Pictures",
        "music": home / "Music",
        "videos": home / "Videos",
    }
    if low in shortcuts:
        return shortcuts[low]
    return Path(cleaned).expanduser()


# Types that open in a viewer. Anything else may run code, so it needs confirmation.
_SAFE_OPEN_SUFFIXES = frozenset({
    ".txt", ".md", ".log", ".csv", ".json", ".pdf", ".docx", ".xlsx", ".pptx",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp",
    ".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mkv", ".avi", ".mov",
})


def open_file_risk(args: dict) -> RiskLevel:
    raw = args.get("path") or args.get("file") or args.get("name") or ""
    target = resolve_user_path(str(raw)).resolve()
    if target.is_dir() or target.suffix.lower() in _SAFE_OPEN_SUFFIXES:
        return RiskLevel.LOW
    return RiskLevel.HIGH


def list_directory(path: str = "downloads", limit: int = 40, **kwargs) -> list[str]:
    raw = path or kwargs.get("dir") or kwargs.get("folder") or "downloads"
    target = resolve_user_path(raw)
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Directory not found: {target}")
    entries = []
    for idx, item in enumerate(sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))):
        if idx >= limit:
            entries.append("... (truncated)")
            break
        prefix = "[DIR] " if item.is_dir() else "[FILE]"
        entries.append(f"{prefix} {item.name}")
    return entries


def open_file(path: str = "", **kwargs) -> str:
    raw = path or kwargs.get("file") or kwargs.get("name") or ""
    target = resolve_user_path(raw)
    if not target.exists():
        raise FileNotFoundError(f"Path not found: {target}")
    os.startfile(str(target))  # noqa: S606
    return f"Opened {target}."


def create_folder(path: str) -> str:
    target = resolve_user_path(path)
    target.mkdir(parents=True, exist_ok=True)
    return f"Folder ready: {target}"


def move_path(src: str, dst: str) -> str:
    src_p = resolve_user_path(src)
    dst_p = resolve_user_path(dst)
    if not src_p.exists():
        raise FileNotFoundError(f"Source not found: {src_p}")
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    final = shutil.move(str(src_p), str(dst_p))
    return f"Moved to {final}."


def delete_path(path: str) -> str:
    target = resolve_user_path(path)
    if not target.exists():
        raise FileNotFoundError(f"Path not found: {target}")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return f"Deleted {target}."


def search_files(query: str = "", root: str = "home", max_results: int = 20, **kwargs) -> list[str]:
    q_raw = query or kwargs.get("name") or kwargs.get("filename") or kwargs.get("pattern") or ""
    base = resolve_user_path(root)
    if not base.exists():
        raise FileNotFoundError(f"Search root not found: {base}")
    q = q_raw.strip().lower()
    matches: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        # Skip noisy/system directories for speed
        dirnames[:] = [
            d for d in dirnames
            if d not in (".git", ".venv", "node_modules", "__pycache__", "AppData")
        ]
        for fname in filenames:
            if q in fname.lower():
                matches.append(str(Path(dirpath) / fname))
                if len(matches) >= max_results:
                    return matches
    return matches
