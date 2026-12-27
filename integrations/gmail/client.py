"""Official Gmail API + OAuth 2.0 integration with validation, refresh, and disconnect."""
from __future__ import annotations

import base64
import html
import json
import logging
import re
import shutil
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx

from config.settings import DATA_DIR

logger = logging.getLogger("anka.integrations.gmail")

GMAIL_CREDENTIALS_FILE = DATA_DIR / "gmail_credentials.json"
GMAIL_TOKEN_FILE = DATA_DIR / "gmail_token.json"
GOOGLE_CLOUD_OAUTH_CLIENTS_URL = "https://console.cloud.google.com/auth/clients"

GMAIL_READ_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
GMAIL_SEND_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
]

_URGENT_RE = re.compile(
    r"\b(urgent|asap|action required|immediate|deadline|overdue|security alert|verification|interview|invoice)\b",
    re.IGNORECASE,
)


class GmailNotConnectedError(RuntimeError):
    """Raised when Gmail OAuth has not been completed or was revoked."""


class GmailCredentialsMissingError(GmailNotConnectedError):
    """Raised when data/gmail_credentials.json is missing or invalid."""


def validate_credentials_file(path: Path = GMAIL_CREDENTIALS_FILE) -> tuple[bool, str]:
    """Validate that a Google OAuth client JSON file has Desktop/Web client structure."""
    if not path.exists():
        return False, f"Missing OAuth client file: {path}"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"Invalid JSON in {path.name}: {exc}"

    if not isinstance(raw, dict):
        return False, f"Invalid OAuth file format in {path.name}."

    section = raw.get("installed") or raw.get("web")
    if not isinstance(section, dict):
        return False, "OAuth JSON must contain an 'installed' (Desktop App) client configuration."
    if not section.get("client_id") or not section.get("client_secret"):
        return False, "OAuth JSON is missing 'client_id' or 'client_secret'."
    if "installed" not in raw:
        return True, "Valid OAuth JSON (note: Desktop App 'installed' client is recommended)."
    return True, "Valid Desktop App OAuth credentials."


def discover_and_install_credentials() -> bool:
    """Auto-discover downloaded Google OAuth client JSON in ~/Downloads and copy to data/."""
    if GMAIL_CREDENTIALS_FILE.exists():
        ok, _ = validate_credentials_file(GMAIL_CREDENTIALS_FILE)
        if ok:
            return True

    downloads = Path.home() / "Downloads"
    if not downloads.exists():
        return False

    candidates = sorted(
        list(downloads.glob("client_secret*.json")) + list(downloads.glob("gmail_credentials.json")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for cand in candidates:
        ok, _ = validate_credentials_file(cand)
        if ok:
            GMAIL_CREDENTIALS_FILE.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cand, GMAIL_CREDENTIALS_FILE)
            logger.info("Installed Gmail OAuth credentials from %s", cand.name)
            return True
    return False


def is_gmail_configured() -> bool:
    """Return True if a local OAuth token exists (does not guarantee server-side validity)."""
    return GMAIL_TOKEN_FILE.exists()


def has_oauth_client_file() -> bool:
    ok, _ = validate_credentials_file(GMAIL_CREDENTIALS_FILE)
    return ok


def _import_google_libs():
    try:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
        return Credentials, InstalledAppFlow, Request, RefreshError, HttpError, build
    except ImportError as exc:
        raise RuntimeError(
            "Gmail dependencies not installed. Run: pip install google-api-python-client google-auth-oauthlib"
        ) from exc


def _load_valid_credentials(required_scopes: list[str]):
    Credentials, _Flow, Request, RefreshError, _HttpError, _build = _import_google_libs()
    if not GMAIL_TOKEN_FILE.exists():
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(GMAIL_TOKEN_FILE))
    except Exception as exc:
        logger.warning("Corrupted Gmail token file removed: %s", exc)
        GMAIL_TOKEN_FILE.unlink(missing_ok=True)
        return None

    # Check scope coverage
    granted = set(creds.scopes or [])
    if required_scopes and granted and not set(required_scopes).issubset(granted):
        return None

    if creds.valid:
        return creds

    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            GMAIL_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except RefreshError as exc:
            logger.warning("Gmail token expired/revoked (%s); removing stale token.", exc)
            GMAIL_TOKEN_FILE.unlink(missing_ok=True)
            return None
        except Exception as exc:
            logger.warning("Gmail token refresh failed: %s", exc)
            return None
    return None


def authenticate_gmail(
    scopes: list[str] | None = None,
    open_console_if_missing: bool = False,
) -> tuple[bool, str]:
    """Run official Desktop App OAuth flow and verify with an actual Gmail API profile request."""
    target_scopes = scopes or GMAIL_READ_SCOPES
    _Credentials, InstalledAppFlow, _Request, _RefreshError, _HttpError, build = _import_google_libs()

    discover_and_install_credentials()
    ok, msg = validate_credentials_file(GMAIL_CREDENTIALS_FILE)
    if not ok:
        if open_console_if_missing:
            import webbrowser

            webbrowser.open(GOOGLE_CLOUD_OAUTH_CLIENTS_URL)
        return False, (
            f"{msg} Download a Desktop App OAuth client JSON from {GOOGLE_CLOUD_OAUTH_CLIENTS_URL} "
            f"and save it as {GMAIL_CREDENTIALS_FILE}."
        )

    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(GMAIL_CREDENTIALS_FILE), target_scopes)
        creds = flow.run_local_server(port=0, open_browser=True)
        GMAIL_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        GMAIL_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

        svc = build("gmail", "v1", credentials=creds)
        profile = svc.users().getProfile(userId="me").execute()
        email_addr = profile.get("emailAddress", "connected account")
        return True, f"Connected to Gmail ({email_addr})."
    except Exception as exc:
        logger.error("Gmail OAuth authentication failed: %s", exc)
        return False, f"Gmail authorization failed: {exc}"


def disconnect_gmail() -> tuple[bool, str]:
    """Revoke Gmail OAuth token with Google and delete local token file."""
    if GMAIL_TOKEN_FILE.exists():
        try:
            raw = json.loads(GMAIL_TOKEN_FILE.read_text(encoding="utf-8"))
            tok = raw.get("refresh_token") or raw.get("token")
            if tok:
                httpx.post(
                    "https://oauth2.googleapis.com/revoke",
                    params={"token": tok},
                    headers={"content-type": "application/x-www-form-urlencoded"},
                    timeout=8.0,
                )
        except Exception as exc:
            logger.debug("Token revoke request skipped: %s", exc)
        GMAIL_TOKEN_FILE.unlink(missing_ok=True)
        return True, "Gmail disconnected and local token removed."
    return True, "Gmail was not connected."


def _get_gmail_service(required_scopes: list[str] | None = None):
    scopes = required_scopes or GMAIL_READ_SCOPES
    _Credentials, _Flow, _Request, _RefreshError, _HttpError, build = _import_google_libs()
    creds = _load_valid_credentials(scopes)
    if creds is None:
        discover_and_install_credentials()
        if not has_oauth_client_file():
            raise GmailCredentialsMissingError(
                "Your Gmail account is not connected yet. Please complete Google authorization to continue."
            )
        raise GmailNotConnectedError(
            "Your Gmail account is not connected yet. Please complete Google authorization to continue."
        )
    return build("gmail", "v1", credentials=creds)


def build_morning_query(now: datetime | None = None) -> str:
    """Build a dynamic local-timezone Gmail query for today's emails (newest, excluding spam/trash)."""
    local_now = now or datetime.now().astimezone()
    start_of_day = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    ts = int(start_of_day.timestamp())
    return f"in:inbox after:{ts} -in:spam -in:trash"


def _normalize_search_query(query: str, unread_only: bool = False, important_only: bool = False) -> str:
    q = (query or "").strip()
    low = q.lower()
    if any(k in low for k in ("morning", "today", "aaj", "subah")):
        q = build_morning_query()
    elif not q:
        q = "in:inbox -in:spam -in:trash"
    else:
        if "-in:spam" not in low and "in:spam" not in low:
            q += " -in:spam"
        if "-in:trash" not in low and "in:trash" not in low:
            q += " -in:trash"
    if unread_only and "is:unread" not in q.lower():
        q += " is:unread"
    if important_only and "is:important" not in q.lower():
        q += " is:important"
    return q.strip()


def _extract_body(payload: dict[str, Any]) -> str:
    """Recursively extract plain-text (or stripped HTML) body from Gmail message payload."""
    mime = payload.get("mimeType", "")
    body_data = (payload.get("body") or {}).get("data")
    if body_data and mime == "text/plain":
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace").strip()

    parts = payload.get("parts") or []
    for part in parts:
        txt = _extract_body(part)
        if txt:
            return txt

    if body_data and mime == "text/html":
        raw_html = base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        no_style = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
        stripped = re.sub(r"<[^>]+>", " ", no_style)
        return re.sub(r"\s+", " ", html.unescape(stripped)).strip()
    return ""


def search_emails(
    query: str = "in:inbox",
    max_results: int = 10,
    unread_only: bool = False,
    important_only: bool = False,
    **kwargs,
) -> str:
    """Search Gmail, exclude spam/trash, sort newest first, and flag urgent/important items."""
    raw_q = query or kwargs.get("q") or "in:inbox"
    final_q = _normalize_search_query(raw_q, unread_only=unread_only, important_only=important_only)
    svc = _get_gmail_service(GMAIL_READ_SCOPES)
    res = svc.users().messages().list(userId="me", q=final_q, maxResults=max_results).execute()
    msgs = res.get("messages", [])
    if not msgs:
        return f"No emails found matching '{final_q}'."

    records: list[tuple[int, str]] = []
    for m in msgs:
        detail = svc.users().messages().get(
            userId="me",
            id=m["id"],
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        labels = set(detail.get("labelIds", []))
        internal_ts = int(detail.get("internalDate", 0) or 0)
        subject = headers.get("Subject", "(no subject)")
        sender = headers.get("From", "?")
        date_str = headers.get("Date", "")
        snippet = html.unescape(detail.get("snippet", ""))[:160]

        flags: list[str] = []
        if "UNREAD" in labels:
            flags.append("UNREAD")
        if "IMPORTANT" in labels or _URGENT_RE.search(f"{subject} {snippet}"):
            flags.append("IMPORTANT/URGENT")
        flag_tag = f" [{' | '.join(flags)}]" if flags else ""

        line = (
            f"[{m['id']}]{flag_tag} From: {sender} | Subject: {subject} | Date: {date_str}\n"
            f"   Preview: {snippet}"
        )
        records.append((internal_ts, line))

    # Sort newest first
    records.sort(key=lambda r: r[0], reverse=True)
    return "\n".join(line for _, line in records)


def read_email(message_id: str, **kwargs) -> str:
    mid = (message_id or kwargs.get("id") or "").strip()
    if not mid:
        raise ValueError("message_id is required.")
    svc = _get_gmail_service(GMAIL_READ_SCOPES)
    detail = svc.users().messages().get(userId="me", id=mid, format="full").execute()
    payload = detail.get("payload", {})
    headers = {h["name"]: h["value"] for h in payload.get("headers", [])}
    body = _extract_body(payload) or html.unescape(detail.get("snippet", ""))
    attachments = [p.get("filename") for p in payload.get("parts", []) if p.get("filename")]
    att_line = f"\nAttachments: {', '.join(attachments)}" if attachments else ""
    return (
        f"From: {headers.get('From', '?')}\n"
        f"Subject: {headers.get('Subject', '(no subject)')}\n"
        f"Date: {headers.get('Date', '')}\n\n"
        f"{body[:2500]}{att_line}"
    )


def draft_email(to: str, subject: str, body: str) -> str:
    svc = _get_gmail_service(GMAIL_SEND_SCOPES)
    msg = EmailMessage()
    msg["To"] = to.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    draft = svc.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return f"Created Gmail draft {draft.get('id')} to {to} (Subject: {subject})."


def send_email(to: str, subject: str, body: str) -> str:
    svc = _get_gmail_service(GMAIL_SEND_SCOPES)
    msg = EmailMessage()
    msg["To"] = to.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    sent = svc.users().messages().send(userId="me", body={"raw": raw}).execute()
    return f"Sent email {sent.get('id')} to {to} (Subject: {subject})."
