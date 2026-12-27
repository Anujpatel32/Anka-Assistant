"""SQLite-backed local personal memory and knowledge base for ANKA."""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from config.settings import DATA_DIR

MEMORY_DB_PATH = DATA_DIR / "anka_memory.db"

MEMORY_CATEGORIES = (
    "personal_profile",
    "preferences",
    "projects",
    "goals",
    "important_conversations",
    "recurring_tasks",
    "frequent_apps",
    "technical_knowledge",
    "user_approved_facts",
)


@dataclass(frozen=True)
class MemoryItem:
    id: int
    category: str
    key: str
    content: str
    source: str
    created_at: str
    updated_at: str


class MemoryStore:
    """Thread-safe local SQLite store for user memories."""

    def __init__(self, db_path: Path = MEMORY_DB_PATH) -> None:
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
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_category ON memories(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_key ON memories(key)")
            conn.commit()

    def save_memory(
        self,
        category: str,
        key: str,
        content: str,
        source: str = "user",
    ) -> MemoryItem:
        cat = category if category in MEMORY_CATEGORIES else "user_approved_facts"
        now = datetime.now().isoformat(timespec="seconds")
        clean_key = key.strip()[:120] or "fact"
        clean_content = content.strip()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM memories WHERE category = ? AND lower(key) = lower(?)",
                (cat, clean_key),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE memories SET content = ?, source = ?, updated_at = ? WHERE id = ?",
                    (clean_content, source, now, existing["id"]),
                )
                mem_id = int(existing["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO memories (category, key, content, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (cat, clean_key, clean_content, source, now, now),
                )
                mem_id = int(cur.lastrowid)
            conn.commit()
            return self.get_memory(mem_id)  # type: ignore[return-value]

    def get_memory(self, memory_id: int) -> MemoryItem | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
            return self._row_to_item(row) if row else None

    def update_memory(self, memory_id: int, content: str, category: str | None = None) -> bool:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            if category and category in MEMORY_CATEGORIES:
                cur = conn.execute(
                    "UPDATE memories SET content = ?, category = ?, updated_at = ? WHERE id = ?",
                    (content.strip(), category, now, memory_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                    (content.strip(), now, memory_id),
                )
            conn.commit()
            return cur.rowcount > 0

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            conn.commit()
            return cur.rowcount > 0

    def search_memory(self, query: str, category: str | None = None, limit: int = 15) -> list[MemoryItem]:
        q = f"%{query.strip()}%"
        with self._lock, self._connect() as conn:
            if category and category in MEMORY_CATEGORIES:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE category = ? AND (key LIKE ? OR content LIKE ?) "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (category, q, q, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE key LIKE ? OR content LIKE ? ORDER BY updated_at DESC LIMIT ?",
                    (q, q, limit),
                ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def list_memories(self, category: str | None = None, limit: int = 100) -> list[MemoryItem]:
        with self._lock, self._connect() as conn:
            if category and category in MEMORY_CATEGORIES:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE category = ? ORDER BY updated_at DESC LIMIT ?",
                    (category, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def clear_memories(self) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories")
            conn.commit()
            return int(cur.rowcount)

    def export_memory(self, output_path: Path) -> Path:
        items = self.list_memories(limit=10000)
        payload = [
            {
                "id": m.id,
                "category": m.category,
                "key": m.key,
                "content": m.content,
                "source": m.source,
                "created_at": m.created_at,
                "updated_at": m.updated_at,
            }
            for m in items
        ]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return output_path

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            id=int(row["id"]),
            category=str(row["category"]),
            key=str(row["key"]),
            content=str(row["content"]),
            source=str(row["source"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )
