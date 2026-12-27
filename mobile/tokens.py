"""Per-phone revocable pairing tokens and Tailscale HTTPS URL validation."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from config.settings import DATA_DIR

MOBILE_PHONES_DB_PATH = DATA_DIR / "mobile_phones.db"


@dataclass(frozen=True)
class PairedPhone:
    phone_id: str
    label: str
    created_at: str
    revoked: bool
    last_used_at: str | None = None


def hash_pairing_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def is_tailscale_https_url(url: str) -> bool:
    """Validate that a pairing URL uses HTTPS over Tailscale (no HTTP, no Cloudflare Tunnel)."""
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    if not host or "trycloudflare.com" in host or "cloudflare" in host:
        return False
    # Accept Tailscale MagicDNS (*.ts.net) or Tailscale CGNAT IPv4 (100.64.0.0/10)
    if host.endswith(".ts.net"):
        return True
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        octets = [int(p) for p in parts]
        if octets[0] == 100 and 64 <= octets[1] <= 127 and all(0 <= o <= 255 for o in octets):
            return True
    return False


def build_phone_pairing_payload(base_url: str, token: str, phone_id: str) -> str:
    """Build an HTTPS Tailscale pairing URL containing the phone's dedicated token."""
    cleaned = base_url.strip().rstrip("/")
    if not is_tailscale_https_url(cleaned):
        raise ValueError("Pairing URL must be HTTPS over Tailscale (e.g. https://<host>.ts.net).")
    return f"{cleaned}/?token={token}&phone_id={phone_id}"


class PhoneTokenStore:
    """SQLite-backed store of revocable per-phone pairing tokens (stored as SHA-256 hashes)."""

    def __init__(self, db_path: Path = MOBILE_PHONES_DB_PATH) -> None:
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
                CREATE TABLE IF NOT EXISTS paired_phones (
                    phone_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    last_used_at TEXT
                )
                """
            )
            conn.commit()

    def issue_token(self, label: str = "Android Phone") -> tuple[PairedPhone, str]:
        """Create a new paired phone with a unique revocable token (plaintext returned once)."""
        phone_id = f"phone_{secrets.token_hex(6)}"
        raw_token = secrets.token_urlsafe(32)
        tok_hash = hash_pairing_token(raw_token)
        now = datetime.now().isoformat(timespec="seconds")
        clean_label = (label or "Android Phone").strip()[:60] or "Android Phone"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO paired_phones (phone_id, label, token_hash, created_at, revoked)
                VALUES (?, ?, ?, ?, 0)
                """,
                (phone_id, clean_label, tok_hash, now),
            )
            conn.commit()
        return PairedPhone(phone_id=phone_id, label=clean_label, created_at=now, revoked=False), raw_token

    def verify_token(self, token: str) -> PairedPhone | None:
        """Verify a bearer token against active (non-revoked) paired phones."""
        cand_hash = hash_pairing_token(token)
        if not token or not token.strip():
            return None
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM paired_phones WHERE revoked = 0"
            ).fetchall()
            for r in rows:
                if hmac.compare_digest(str(r["token_hash"]), cand_hash):
                    now = datetime.now().isoformat(timespec="seconds")
                    conn.execute(
                        "UPDATE paired_phones SET last_used_at = ? WHERE phone_id = ?",
                        (now, r["phone_id"]),
                    )
                    conn.commit()
                    return PairedPhone(
                        phone_id=str(r["phone_id"]),
                        label=str(r["label"]),
                        created_at=str(r["created_at"]),
                        revoked=False,
                        last_used_at=now,
                    )
        return None

    def revoke_phone(self, phone_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE paired_phones SET revoked = 1 WHERE phone_id = ?",
                (phone_id.strip(),),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_phones(self, include_revoked: bool = True) -> list[PairedPhone]:
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM paired_phones" + ("" if include_revoked else " WHERE revoked = 0") + " ORDER BY created_at DESC"
            rows = conn.execute(sql).fetchall()
        return [
            PairedPhone(
                phone_id=str(r["phone_id"]),
                label=str(r["label"]),
                created_at=str(r["created_at"]),
                revoked=bool(r["revoked"]),
                last_used_at=str(r["last_used_at"]) if r["last_used_at"] else None,
            )
            for r in rows
        ]
