"""Safe Windows file and folder management for ANKA."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta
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


_TYPE_ALIASES: dict[str, set[str]] = {
    "pdf": {".pdf"},
    "document": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xlsx", ".xls", ".csv", ".pptx"},
    "documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xlsx", ".xls", ".csv", ".pptx"},
    "doc": {".doc", ".docx"},
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"},
    "images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"},
    "photo": {".png", ".jpg", ".jpeg", ".heic", ".webp"},
    "photos": {".png", ".jpg", ".jpeg", ".heic", ".webp"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".sql"},
}


def _normalize_extensions(file_type: str) -> set[str]:
    raw = (file_type or "").strip().lower()
    if not raw:
        return set()
    exts: set[str] = set()
    for part in raw.replace(";", ",").split(","):
        tok = part.strip().lstrip("*")
        if not tok:
            continue
        if tok in _TYPE_ALIASES:
            exts.update(_TYPE_ALIASES[tok])
        else:
            exts.add(tok if tok.startswith(".") else f".{tok}")
    return exts


def _parse_date_range(date_filter: str, now: datetime | None = None) -> tuple[float, float] | None:
    raw = (date_filter or "").strip().lower()
    if not raw:
        return None
    ref = now or datetime.now()
    today_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    if raw in ("today",):
        return (today_start.timestamp(), (today_start + timedelta(days=1)).timestamp())
    if raw in ("yesterday",):
        y_start = today_start - timedelta(days=1)
        return (y_start.timestamp(), today_start.timestamp())
    if raw in ("this_week", "week", "last_7_days", "last 7 days", "7d"):
        return ((ref - timedelta(days=7)).timestamp(), ref.timestamp() + 1.0)
    if raw in ("this_month", "month", "last_30_days", "last 30 days", "30d"):
        return ((ref - timedelta(days=30)).timestamp(), ref.timestamp() + 1.0)
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d")
        return (parsed.timestamp(), (parsed + timedelta(days=1)).timestamp())
    except ValueError:
        return None


def search_files(
    query: str = "",
    root: str = "home",
    max_results: int = 20,
    file_type: str = "",
    date_filter: str = "",
    now: datetime | None = None,
    **kwargs,
) -> list[str]:
    q_raw = query or kwargs.get("name") or kwargs.get("filename") or kwargs.get("pattern") or ""
    ftype = file_type or str(kwargs.get("type") or kwargs.get("ext") or "")
    dfilt = date_filter or str(kwargs.get("date") or kwargs.get("when") or "")

    base = resolve_user_path(root)
    if not base.exists():
        raise FileNotFoundError(f"Search root not found: {base}")
    q = q_raw.strip().lower()
    exts = _normalize_extensions(ftype)
    date_range = _parse_date_range(dfilt, now=now)

    matches: list[tuple[float, str]] = []
    for dirpath, dirnames, filenames in os.walk(base):
        # Skip noisy/system directories for speed
        dirnames[:] = [
            d for d in dirnames
            if d not in (".git", ".venv", "node_modules", "__pycache__", "AppData")
        ]
        for fname in filenames:
            if q and q not in fname.lower():
                continue
            p = Path(dirpath) / fname
            if exts and p.suffix.lower() not in exts:
                continue
            try:
                mtime = p.stat().st_mtime
            except OSError:
                continue
            if date_range is not None:
                start_ts, end_ts = date_range
                if not (start_ts <= mtime < end_ts):
                    continue
            matches.append((mtime, str(p)))
            if not exts and date_range is None and len(matches) >= max_results:
                return [m[1] for m in matches]

    if exts or date_range is not None:
        matches.sort(key=lambda item: item[0], reverse=True)
    return [m[1] for m in matches[:max_results]]


def find_files_natural(
    description: str,
    root: str = "",
    max_results: int = 20,
    now: datetime | None = None,
) -> list[str]:
    """Parse natural queries like 'the PDF I downloaded yesterday' into search_files filters."""
    low = (description or "").strip().lower()
    chosen_root = root or ("downloads" if "download" in low else "desktop" if "desktop" in low else "documents" if "document" in low else "home")

    chosen_date = ""
    for kw in ("yesterday", "today", "last 7 days", "this week", "last 30 days", "this month"):
        if kw in low:
            chosen_date = kw
            break

    chosen_type = ""
    for tname in ("pdf", "docx", "xlsx", "pptx", "txt", "csv", "zip", "images", "image", "photos", "photo", "videos", "video", "audio", "documents", "document"):
        if f" {tname}" in f" {low} " or low.endswith(tname):
            chosen_type = tname
            break

    stop_words = {
        "the", "a", "an", "i", "my", "me", "find", "search", "for", "file", "files",
        "downloaded", "download", "created", "modified", "from", "on", "in",
        "yesterday", "today", "last", "days", "week", "month", "this", "that",
        "desktop", "documents", "pdf", "docx", "xlsx", "pptx", "txt", "csv", "zip",
        "image", "images", "photo", "photos", "video", "videos", "audio", "document",
    }
    tokens = [w.strip(".,!?\"'") for w in low.split()]
    name_tokens = [w for w in tokens if w and w not in stop_words]
    query = " ".join(name_tokens)

    return search_files(
        query=query,
        root=chosen_root,
        max_results=max_results,
        file_type=chosen_type,
        date_filter=chosen_date,
        now=now,
    )
