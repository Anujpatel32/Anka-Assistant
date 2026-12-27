"""Approved-device pairing, 2-minute one-time codes, ECDSA challenge-response, and short-lived sessions."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from config.settings import DATA_DIR
from mobile.tokens import is_tailscale_https_url

PAIRING_DB_PATH = DATA_DIR / "mobile_pairing.db"
PAIRING_CODE_TTL_SECONDS = 120.0
CHALLENGE_TTL_SECONDS = 60.0
SESSION_TTL_SECONDS = 900.0  # 15 minutes


@dataclass(frozen=True)
class PairedDevice:
    device_id: str
    device_name: str
    public_key_b64: str
    verification_code: str
    approved: bool
    created_at: str
    last_seen_at: str | None = None


def compute_key_code(public_key_der: bytes) -> str:
    """Derive a deterministic 6-digit verification number from a DER-encoded public key."""
    digest = hashlib.sha256(public_key_der).digest()
    val = int.from_bytes(digest[:4], "big") % 1_000_000
    return f"{val:06d}"


def build_qr_pairing_url(tailscale_base_url: str, one_time_code: str) -> str:
    """Build QR payload containing ONLY the Tailscale HTTPS address and one-time code."""
    cleaned = (tailscale_base_url or "").strip().rstrip("/")
    if not is_tailscale_https_url(cleaned):
        raise ValueError("Tailscale HTTPS address is required (e.g. https://pc.tailnet.ts.net).")
    return f"{cleaned}/?code={one_time_code}"


def verify_ecdsa_signature(public_key_b64: str, message: bytes, signature_b64: str) -> bool:
    """Verify an ECDSA P-256 SHA-256 signature (accepts DER or raw 64-byte r||s)."""
    try:
        pub_der = base64.b64decode(public_key_b64.strip(), validate=True)
        pub_key = serialization.load_der_public_key(pub_der)
        if not isinstance(pub_key, ec.EllipticCurvePublicKey):
            return False
        sig_bytes = base64.b64decode(signature_b64.strip(), validate=True)
        # Android Keystore outputs ASN.1 DER; accept raw r||s (64 bytes) if ever sent.
        if len(sig_bytes) == 64 and sig_bytes[0] != 0x30:
            r = int.from_bytes(sig_bytes[:32], "big")
            s = int.from_bytes(sig_bytes[32:], "big")
            sig_bytes = encode_dss_signature(r, s)
        pub_key.verify(sig_bytes, message, ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


class DevicePairingManager:
    """Manages single-device approved pairing, one-time codes, challenges, and short-lived sessions."""

    def __init__(
        self,
        db_path: Path = PAIRING_DB_PATH,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._db_path = db_path
        self._clock = clock
        self._lock = threading.RLock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

        # Ephemeral in-memory state (never persisted to disk)
        self._active_code: tuple[str, float] | None = None  # (code, expires_at)
        self._used_codes: set[str] = set()
        self._challenges: dict[str, tuple[str, float]] = {}  # nonce -> (device_id, expires_at)
        self._sessions: dict[str, tuple[str, float]] = {}  # token_hash -> (device_id, expires_at)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paired_device (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    device_id TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    public_key_b64 TEXT NOT NULL,
                    verification_code TEXT NOT NULL,
                    approved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT
                )
                """
            )
            conn.commit()

    def get_device(self) -> PairedDevice | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM paired_device WHERE slot = 1").fetchone()
        if row is None:
            return None
        return PairedDevice(
            device_id=str(row["device_id"]),
            device_name=str(row["device_name"]),
            public_key_b64=str(row["public_key_b64"]),
            verification_code=str(row["verification_code"]),
            approved=bool(row["approved"]),
            created_at=str(row["created_at"]),
            last_seen_at=str(row["last_seen_at"]) if row["last_seen_at"] else None,
        )

    def create_pairing_code(self) -> str:
        """Create a single-use 2-minute pairing code (fails if a device is already approved)."""
        with self._lock:
            existing = self.get_device()
            if existing is not None and existing.approved:
                raise RuntimeError("A phone is already paired. Remove it first before pairing another.")
            code = f"{secrets.randbelow(1_000_000):06d}-{secrets.token_hex(4)}"
            self._active_code = (code, self._clock() + PAIRING_CODE_TTL_SECONDS)
            return code

    def submit_pair_request(
        self,
        code: str,
        device_name: str,
        public_key_b64: str,
    ) -> PairedDevice:
        """Validate one-time code and public key; store device as pending PC approval."""
        with self._lock:
            existing = self.get_device()
            if existing is not None and existing.approved:
                raise PermissionError("Another phone is already paired. Remove it on the PC first.")

            clean_code = (code or "").strip()
            if not clean_code or clean_code in self._used_codes or self._active_code is None:
                raise PermissionError("Invalid or already used pairing code.")

            expected_code, expires_at = self._active_code
            if self._clock() > expires_at:
                self._active_code = None
                raise PermissionError("Pairing code has expired.")
            if not hmac.compare_digest(clean_code, expected_code):
                raise PermissionError("Invalid pairing code.")

            try:
                pub_der = base64.b64decode(public_key_b64.strip(), validate=True)
                pub_key = serialization.load_der_public_key(pub_der)
                if not isinstance(pub_key, ec.EllipticCurvePublicKey):
                    raise ValueError("Expected EC public key.")
            except Exception as exc:
                raise ValueError(f"Invalid device public key: {exc}") from exc

            # Burn the one-time code immediately so it cannot be reused
            self._active_code = None
            self._used_codes.add(clean_code)

            vcode = compute_key_code(pub_der)
            device_id = f"dev_{hashlib.sha256(pub_der).hexdigest()[:16]}"
            clean_name = (device_name or "Android Phone").strip()[:60] or "Android Phone"
            now = datetime.now().isoformat(timespec="seconds")

            with self._connect() as conn:
                conn.execute("DELETE FROM paired_device")
                conn.execute(
                    """
                    INSERT INTO paired_device (
                        slot, device_id, device_name, public_key_b64,
                        verification_code, approved, created_at, last_seen_at
                    )
                    VALUES (1, ?, ?, ?, ?, 0, ?, NULL)
                    """,
                    (device_id, clean_name, public_key_b64.strip(), vcode, now),
                )
                conn.commit()
            return self.get_device()  # type: ignore[return-value]

    def approve_device(self, device_id: str | None = None) -> PairedDevice:
        """Approve the pending phone on the PC."""
        with self._lock:
            dev = self.get_device()
            if dev is None:
                raise ValueError("No pending phone to approve.")
            if device_id and dev.device_id != device_id:
                raise ValueError("Device ID does not match pending phone.")
            with self._connect() as conn:
                conn.execute("UPDATE paired_device SET approved = 1 WHERE slot = 1")
                conn.commit()
            return self.get_device()  # type: ignore[return-value]

    def remove_device(self) -> bool:
        """Remove the paired/pending phone and immediately invalidate all sessions & challenges."""
        with self._lock:
            self._active_code = None
            self._challenges.clear()
            self._sessions.clear()
            with self._connect() as conn:
                cur = conn.execute("DELETE FROM paired_device")
                conn.commit()
                return cur.rowcount > 0

    def issue_challenge(self, device_id: str) -> str:
        """Issue a fresh 60s single-use challenge nonce for the approved device."""
        with self._lock:
            dev = self.get_device()
            if dev is None or not dev.approved or dev.device_id != device_id.strip():
                raise PermissionError("Device is not approved.")
            nonce = secrets.token_urlsafe(32)
            self._challenges[nonce] = (dev.device_id, self._clock() + CHALLENGE_TTL_SECONDS)
            return nonce

    def exchange_challenge_for_session(
        self,
        device_id: str,
        nonce: str,
        signature_b64: str,
    ) -> tuple[str, int]:
        """Verify signed challenge and issue a short-lived session token (invalidates prior sessions)."""
        with self._lock:
            dev = self.get_device()
            if dev is None or not dev.approved or dev.device_id != device_id.strip():
                raise PermissionError("Device is not approved.")

            entry = self._challenges.pop(nonce.strip(), None)
            if entry is None:
                raise PermissionError("Invalid or already used challenge.")
            chal_dev_id, expires_at = entry
            if chal_dev_id != dev.device_id or self._clock() > expires_at:
                raise PermissionError("Challenge expired.")

            signed_payload = f"{nonce.strip()}:{dev.device_id}".encode("utf-8")
            if not verify_ecdsa_signature(dev.public_key_b64, signed_payload, signature_b64):
                raise PermissionError("Invalid device signature.")

            # Single active session per approved device (prevents stale/copied sessions)
            self._sessions.clear()
            raw_session = secrets.token_urlsafe(32)
            sess_hash = hashlib.sha256(raw_session.encode("utf-8")).hexdigest()
            self._sessions[sess_hash] = (dev.device_id, self._clock() + SESSION_TTL_SECONDS)
            self._touch_last_seen()
            return raw_session, int(SESSION_TTL_SECONDS)

    def verify_session(self, session_token: str, claimed_device_id: str | None = None) -> PairedDevice | None:
        """Verify an active short-lived session token (and optional device_id binding)."""
        tok = (session_token or "").strip()
        if not tok:
            return None
        sess_hash = hashlib.sha256(tok.encode("utf-8")).hexdigest()
        with self._lock:
            entry = self._sessions.get(sess_hash)
            if entry is None:
                return None
            dev_id, expires_at = entry
            if self._clock() > expires_at:
                self._sessions.pop(sess_hash, None)
                return None
            dev = self.get_device()
            if dev is None or not dev.approved or dev.device_id != dev_id:
                self._sessions.pop(sess_hash, None)
                return None
            if not claimed_device_id or claimed_device_id.strip() != dev.device_id:
                return None
            self._touch_last_seen()
            return dev

    def _touch_last_seen(self) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute("UPDATE paired_device SET last_seen_at = ? WHERE slot = 1", (now,))
            conn.commit()
