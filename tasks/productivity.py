"""Productivity tools: task lists, reminders, folder organizer, and document/PDF reader."""
from __future__ import annotations

import shutil
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from automation.file_manager import resolve_user_path
from config.settings import DATA_DIR

PRODUCTIVITY_DB_PATH = DATA_DIR / "anka_productivity.db"

_FILE_CATEGORIES = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xlsx", ".xls", ".csv", ".pptx"},
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi", ".msix"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".sql"},
}


class ProductivityStore:
    """SQLite storage for personal to-dos and reminders."""

    def __init__(self, db_path: Path = PRODUCTIVITY_DB_PATH) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'normal',
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def add_todo(self, title: str, priority: str = "normal") -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO todos (title, priority, done, created_at) VALUES (?, ?, 0, ?)",
                (title.strip(), priority.strip() or "normal", now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_todos(self, include_done: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM todos" if include_done else "SELECT * FROM todos WHERE done = 0"
            rows = conn.execute(sql + " ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def complete_todo(self, todo_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE todos SET done = 1 WHERE id = ?", (todo_id,))
            conn.commit()
            return cur.rowcount > 0

    def add_reminder(self, message: str, due_at: str) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (message, due_at, notified, created_at) VALUES (?, ?, 0, ?)",
                (message.strip(), due_at.strip(), now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_reminders(self, pending_only: bool = True) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM reminders WHERE notified = 0" if pending_only else "SELECT * FROM reminders"
            rows = conn.execute(sql + " ORDER BY due_at ASC").fetchall()
            return [dict(r) for r in rows]

    def pop_due_reminders(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        now = now_iso or datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM reminders WHERE notified = 0 AND due_at <= ?",
                (now,),
            ).fetchall()
            due = [dict(r) for r in rows]
            for r in due:
                conn.execute("UPDATE reminders SET notified = 1 WHERE id = ?", (r["id"],))
            conn.commit()
            return due


def categorize_filename(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    for category, exts in _FILE_CATEGORIES.items():
        if ext in exts:
            return category
    return "Other"


def organize_folder(path: str = "downloads") -> str:
    """Categorize and move top-level files in a folder into category subfolders."""
    folder = resolve_user_path(path)
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")

    moved_counts: dict[str, int] = {}
    for item in folder.iterdir():
        if item.is_file():
            cat = categorize_filename(item.name)
            dest_dir = folder / cat
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / item.name
            if dest.exists():
                dest = dest_dir / f"{item.stem}_{int(datetime.now().timestamp())}{item.suffix}"
            shutil.move(str(item), str(dest))
            moved_counts[cat] = moved_counts.get(cat, 0) + 1

    if not moved_counts:
        return f"No loose files to organize in {folder}."
    summary = ", ".join(f"{cat}: {cnt}" for cat, cnt in sorted(moved_counts.items()))
    return f"Organized {sum(moved_counts.values())} files in {folder} ({summary})."


def read_document(path: str, max_chars: int = 5000) -> str:
    """Read text from plain-text documents or PDF files."""
    p = resolve_user_path(path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Document not found: {p}")

    if p.suffix.lower() == ".pdf":
        from PySide6.QtPdf import QPdfDocument

        doc = QPdfDocument()
        err = doc.load(str(p))
        if err != QPdfDocument.Error.None_:
            raise RuntimeError(f"Could not open PDF '{p.name}'.")
        chunks: list[str] = []
        total = 0
        for page_idx in range(doc.pageCount()):
            txt = doc.getAllText(page_idx).text().strip()
            if txt:
                chunks.append(f"--- Page {page_idx + 1} ---\n{txt}")
                total += len(txt)
                if total >= max_chars:
                    break
        doc.close()
        return "\n\n".join(chunks)[:max_chars] or "(No extractable text in PDF.)"

    return p.read_text(encoding="utf-8", errors="ignore")[:max_chars]
