"""Safe phone <-> PC file transfer bounded to one user-chosen folder."""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Callable

MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MB


def _is_link_or_reparse(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point (e.g. NTFS junction)."""
    if path.is_symlink() or os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        if attrs & reparse:
            return True
    except OSError:
        return False
    return False


class FileTransferManager:
    """Manages safe file listing, upload, and download within a single chosen folder."""

    def __init__(self, get_folder: Callable[[], str]) -> None:
        self._get_folder = get_folder

    def _validated_root(self) -> Path:
        raw = (self._get_folder() or "").strip()
        if not raw:
            raise PermissionError("File transfer is disabled until a folder is chosen on the PC.")
        candidate = Path(raw)
        if _is_link_or_reparse(candidate):
            raise PermissionError("Chosen file transfer folder cannot be a symlink or junction.")
        resolved = candidate.resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise PermissionError("Chosen file transfer folder does not exist on the PC.")
        # Check every parent component is not a symlink/reparse point? Root itself is user-chosen;
        # we only forbid the chosen folder itself from being a link.
        return resolved

    def is_enabled(self) -> bool:
        try:
            self._validated_root()
            return True
        except PermissionError:
            return False

    def _safe_target(self, filename: str) -> tuple[Path, str]:
        root = self._validated_root()
        clean = (filename or "").strip()
        if (
            not clean
            or clean in (".", "..")
            or "/" in clean
            or "\\" in clean
            or "\x00" in clean
            or ":" in clean
            or ".." in Path(clean).parts
        ):
            raise ValueError("Invalid filename: path traversal and subdirectories are not allowed.")

        target = root / clean
        if _is_link_or_reparse(target):
            raise PermissionError("Links and junctions are blocked.")
        try:
            resolved_target = target.resolve(strict=False)
        except OSError as exc:
            raise ValueError("Invalid target path.") from exc
        if not resolved_target.is_relative_to(root) or resolved_target.parent != root:
            raise PermissionError("Path leads outside the chosen folder.")
        return target, clean

    def list_files(self) -> list[dict[str, int | str]]:
        root = self._validated_root()
        items: list[dict[str, int | str]] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if _is_link_or_reparse(entry):
                continue
            try:
                resolved = entry.resolve()
                if not resolved.is_relative_to(root) or not entry.is_file():
                    continue
                size = entry.stat().st_size
            except OSError:
                continue
            items.append({"name": entry.name, "size_bytes": size})
        return items

    def save_uploaded_file(self, filename: str, data: bytes) -> dict[str, int | str]:
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB limit.")
        target, clean = self._safe_target(filename)
        if target.exists() or _is_link_or_reparse(target):
            raise FileExistsError(f"'{clean}' already exists; overwriting is not allowed.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            fd = os.open(str(target), flags, 0o600)
        except FileExistsError:
            raise
        except OSError as exc:
            raise ValueError(f"Invalid filename for filesystem: {exc}") from exc
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        except Exception:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return {"name": clean, "size_bytes": len(data)}

    def read_download_file(self, filename: str) -> tuple[str, bytes]:
        target, clean = self._safe_target(filename)
        if _is_link_or_reparse(target):
            raise PermissionError("Links and junctions are blocked.")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File '{clean}' not found.")
        resolved = target.resolve()
        root = self._validated_root()
        if not resolved.is_relative_to(root):
            raise PermissionError("Path leads outside the chosen folder.")
        size = target.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ValueError(f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB limit.")
        return clean, target.read_bytes()
