"""SQLite-backed action history & audit log (redacts keys, tokens, and message contents)."""
from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from config.settings import DATA_DIR

AUDIT_DB_PATH = DATA_DIR / "anka_audit.db"

_SECRET_PATTERNS = (
    re.compile(r"(?:nvapi-|gsk_|sk-|ghp_|AIza)[A-Za-z0-9_\-]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]+", re.IGNORECASE),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+"),
)

_MESSAGE_ACTIONS = {
    "send_email",
    "draft_email",
    "send_whatsapp",
    "draft_whatsapp",
    "send_messenger",
    "draft_messenger",
}


@dataclass(frozen=True)
class ActionHistoryEntry:
    id: int
    timestamp: str
    action_name: str
    risk: str
    origin: str
    approved: bool
    summary: str


def sanitize_audit_summary(action_name: str, target: str = "") -> str:
    """Redact API keys, tokens, and email/message body contents before storing."""
    text = (target or "").strip()
    if not text:
        return ""

    if action_name in _MESSAGE_ACTIONS:
        # Keep only recipient/subject headers if present; never store message body.
        parts = []
        for line in text.splitlines():
            for seg in line.split("|"):
                s = seg.strip()
                low = s.lower()
                if low.startswith("to:") or low.startswith("subject:"):
                    parts.append(s)
        text = " | ".join(parts) if parts else "<message content omitted>"

    for pat in _SECRET_PATTERNS:
        text = pat.sub("[REDACTED]", text)

    text = re.sub(r"\s+", " ", text).strip()
    return text[:140]


class ActionHistoryStore:
    """Thread-safe local SQLite store for ANKA action audit history."""

    def __init__(self, db_path: Path = AUDIT_DB_PATH) -> None:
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
                CREATE TABLE IF NOT EXISTS action_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    action_name TEXT NOT NULL,
                    risk TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    approved INTEGER NOT NULL,
                    summary TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.commit()

    def record(
        self,
        action_name: str,
        risk: str,
        origin: str,
        approved: bool,
        target: str = "",
    ) -> ActionHistoryEntry:
        ts = datetime.now().isoformat(timespec="seconds")
        device = "PC" if origin == "local" else "Phone"
        summary = sanitize_audit_summary(action_name, target)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO action_history (timestamp, action_name, risk, origin, approved, summary)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ts, action_name, risk, device, 1 if approved else 0, summary),
            )
            conn.commit()
            row_id = int(cur.lastrowid)
        return ActionHistoryEntry(
            id=row_id,
            timestamp=ts,
            action_name=action_name,
            risk=risk,
            origin=device,
            approved=approved,
            summary=summary,
        )

    def list_recent(self, limit: int = 50) -> list[ActionHistoryEntry]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM action_history ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [
            ActionHistoryEntry(
                id=int(r["id"]),
                timestamp=str(r["timestamp"]),
                action_name=str(r["action_name"]),
                risk=str(r["risk"]),
                origin=str(r["origin"]),
                approved=bool(r["approved"]),
                summary=str(r["summary"]),
            )
            for r in rows
        ]

    def clear(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM action_history")
            conn.commit()
