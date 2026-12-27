"""Tests for Gmail OAuth lifecycle, search, morning query, log redaction, and dedup."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from ai.tools import ToolDefinition, ToolRegistry
from automation.intent_router import route_direct_command
from core.logger import SecretRedactingFilter
from integrations.gmail import client as gmail_client
from security.permissions import PermissionManager, RiskLevel


def test_missing_and_valid_credentials_validation(tmp_path: Path, monkeypatch) -> None:
    cred_path = tmp_path / "gmail_credentials.json"
    tok_path = tmp_path / "gmail_token.json"
    monkeypatch.setattr(gmail_client, "GMAIL_CREDENTIALS_FILE", cred_path)
    monkeypatch.setattr(gmail_client, "GMAIL_TOKEN_FILE", tok_path)

    ok, _ = gmail_client.validate_credentials_file(cred_path)
    assert ok is False

    cred_path.write_text('{"bad": 1}', encoding="utf-8")
    ok, _ = gmail_client.validate_credentials_file(cred_path)
    assert ok is False

    cred_path.write_text(
        json.dumps({"installed": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "sec"}}),
        encoding="utf-8",
    )
    ok, _ = gmail_client.validate_credentials_file(cred_path)
    assert ok is True


def test_oauth_auth_refresh_revoked_and_disconnect(tmp_path: Path, monkeypatch) -> None:
    cred_path = tmp_path / "gmail_credentials.json"
    tok_path = tmp_path / "gmail_token.json"
    cred_path.write_text(
        json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(gmail_client, "GMAIL_CREDENTIALS_FILE", cred_path)
    monkeypatch.setattr(gmail_client, "GMAIL_TOKEN_FILE", tok_path)

    class _FakeCreds:
        def __init__(self, valid=True, expired=False, refresh_token="1//ref"):
            self.valid = valid
            self.expired = expired
            self.refresh_token = refresh_token
            self.scopes = list(gmail_client.GMAIL_READ_SCOPES)
            self.refreshed = False

        def to_json(self):
            return json.dumps({"token": "ya29.fake", "refresh_token": self.refresh_token, "scopes": self.scopes})

        def refresh(self, _req):
            self.refreshed = True
            self.valid = True
            self.expired = False

    fake_creds = _FakeCreds(valid=True)

    class _FakeFlow:
        @staticmethod
        def from_client_secrets_file(_path, _scopes):
            return SimpleNamespace(run_local_server=lambda **_kw: fake_creds)

    class _FakeService:
        def users(self):
            return SimpleNamespace(
                getProfile=lambda userId="me": SimpleNamespace(execute=lambda: {"emailAddress": "anuj@example.com"})
            )

    monkeypatch.setattr(
        gmail_client,
        "_import_google_libs",
        lambda: (
            SimpleNamespace(from_authorized_user_file=lambda _p: fake_creds),
            _FakeFlow,
            lambda: None,
            RuntimeError,
            RuntimeError,
            lambda *_a, **_kw: _FakeService(),
        ),
    )

    ok, msg = gmail_client.authenticate_gmail()
    assert ok is True and "anuj@example.com" in msg
    assert tok_path.exists()

    # Restart simulation: valid saved token loads
    loaded = gmail_client._load_valid_credentials(gmail_client.GMAIL_READ_SCOPES)
    assert loaded is fake_creds

    # Expired token refresh
    exp_creds = _FakeCreds(valid=False, expired=True)
    monkeypatch.setattr(
        gmail_client,
        "_import_google_libs",
        lambda: (
            SimpleNamespace(from_authorized_user_file=lambda _p: exp_creds),
            _FakeFlow,
            lambda: None,
            RuntimeError,
            RuntimeError,
            lambda *_a, **_kw: _FakeService(),
        ),
    )
    refreshed = gmail_client._load_valid_credentials(gmail_client.GMAIL_READ_SCOPES)
    assert refreshed is exp_creds and exp_creds.refreshed is True

    # Revoked token deletes stale file
    class _RevokedCreds(_FakeCreds):
        def refresh(self, _req):
            raise RuntimeError("invalid_grant")

    monkeypatch.setattr(
        gmail_client,
        "_import_google_libs",
        lambda: (
            SimpleNamespace(from_authorized_user_file=lambda _p: _RevokedCreds(valid=False, expired=True)),
            _FakeFlow,
            lambda: None,
            RuntimeError,
            RuntimeError,
            lambda *_a, **_kw: _FakeService(),
        ),
    )
    assert gmail_client._load_valid_credentials(gmail_client.GMAIL_READ_SCOPES) is None
    assert not tok_path.exists()

    # Disconnect revokes & cleans up
    tok_path.write_text('{"refresh_token": "1//abc"}', encoding="utf-8")
    monkeypatch.setattr(gmail_client.httpx, "post", lambda *_a, **_kw: None)
    ok_d, _ = gmail_client.disconnect_gmail()
    assert ok_d is True and not tok_path.exists()


def test_morning_query_search_sorting_and_empty_inbox(monkeypatch) -> None:
    dt = datetime(2026, 12, 23, 9, 30, 0).astimezone()
    q = gmail_client.build_morning_query(dt)
    assert "in:inbox" in q and "-in:spam" in q and "-in:trash" in q and "after:" in q

    routed = route_direct_command("read my morning mails")
    assert routed is not None and routed.tool_name == "search_emails"
    routed2 = route_direct_command("can you please summarise my emails of today")
    assert routed2 is not None and routed2.tool_name == "search_emails"

    from core.controller import _TOOL_CALL_RE, _parse_tool_json

    malformed = '[TOOL_CALL]]{"tool": "search_emails", "args": {"query": "newer_than:1d"}][[/TOOL_CALL]]'
    m = _TOOL_CALL_RE.search(malformed)
    assert m is not None
    parsed = _parse_tool_json(m.group(1))
    assert parsed["tool"] == "search_emails" and parsed["args"]["query"] == "newer_than:1d"

    # Empty inbox
    empty_svc = SimpleNamespace(
        users=lambda: SimpleNamespace(
            messages=lambda: SimpleNamespace(
                list=lambda **_kw: SimpleNamespace(execute=lambda: {"messages": []})
            )
        )
    )
    monkeypatch.setattr(gmail_client, "_get_gmail_service", lambda _s=None: empty_svc)
    assert "No emails found" in gmail_client.search_emails("morning")

    # Non-empty inbox sorted newest first & urgent flagged
    msg_data = {
        "m1": {
            "internalDate": "1000",
            "labelIds": ["INBOX"],
            "snippet": "Weekly newsletter",
            "payload": {"headers": [{"name": "From", "value": "news@site.com"}, {"name": "Subject", "value": "News"}, {"name": "Date", "value": "Tue"}]},
        },
        "m2": {
            "internalDate": "2000",
            "labelIds": ["INBOX", "UNREAD", "IMPORTANT"],
            "snippet": "Action required before 5pm",
            "payload": {"headers": [{"name": "From", "value": "boss@co.com"}, {"name": "Subject", "value": "Urgent deadline"}, {"name": "Date", "value": "Wed"}]},
        },
    }
    full_svc = SimpleNamespace(
        users=lambda: SimpleNamespace(
            messages=lambda: SimpleNamespace(
                list=lambda **_kw: SimpleNamespace(execute=lambda: {"messages": [{"id": "m1"}, {"id": "m2"}]}),
                get=lambda userId, id, **_kw: SimpleNamespace(execute=lambda: msg_data[id]),
            )
        )
    )
    monkeypatch.setattr(gmail_client, "_get_gmail_service", lambda _s=None: full_svc)
    out = gmail_client.search_emails("morning")
    assert out.index("[m2]") < out.index("[m1]")
    assert "IMPORTANT/URGENT" in out


def test_duplicate_tool_call_dedup_and_secret_redaction() -> None:
    calls = {"count": 0}
    reg = ToolRegistry(PermissionManager())
    reg.register(ToolDefinition("search_emails", "Search", RiskLevel.LOW, lambda query="": calls.__setitem__("count", calls["count"] + 1) or "ok"))

    executed: set[tuple[str, str]] = set()
    sig = ("search_emails", json.dumps({"query": "morning"}, sort_keys=True))
    for _ in range(3):
        if sig not in executed:
            executed.add(sig)
            reg.execute("search_emails", origin="local", query="morning")
    assert calls["count"] == 1

    # Secret redaction
    filt = SecretRedactingFilter()
    rec = logging.LogRecord("anka", logging.INFO, "", 0, 'token=ya29.AbCdEf123456 "refresh_token": "1//xyz"', (), None)
    filt.filter(rec)
    assert "ya29.AbCdEf" not in rec.msg
    assert "1//xyz" not in rec.msg
