"""Tests for Phase 6 communication & web research integrations."""
from __future__ import annotations

import httpx

from ai.tools import ToolRegistry
from integrations.facebook import draft_messenger_reply
from integrations.registry import register_phase6_tools
from integrations.web_search import read_article, search_web
from integrations.whatsapp import draft_whatsapp_message
from security.permissions import PermissionManager


class _FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=None, response=None)


def test_web_search_and_read_article_parsing(monkeypatch) -> None:
    sample_html = (
        '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fpython.org">Python.org</a>'
        '<a class="result__snippet">Official Python documentation.</a>'
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: _FakeResponse(sample_html))
    res = search_web("python docs")
    assert "Python.org" in res
    assert "https://python.org" in res

    article_html = "<html><head><script>bad()</script></head><body><h1>Hello ANKA</h1><p>Test article.</p></body></html>"
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: _FakeResponse(article_html))
    art = read_article("https://example.com/post")
    assert "Hello ANKA" in art
    assert "bad()" not in art


def test_whatsapp_and_messenger_drafts() -> None:
    wa = draft_whatsapp_message("+911234567890", "Running 10 mins late")
    assert "WhatsApp Draft" in wa and "Running 10 mins late" in wa

    fb = draft_messenger_reply("Alex", "See you at 5")
    assert "Messenger Draft" in fb and "See you at 5" in fb


def test_whatsapp_prepare_confirm_and_cancel(monkeypatch) -> None:
    from integrations.whatsapp import client as wa_client

    actions: list[tuple[str, str]] = []
    monkeypatch.setattr(wa_client, "_focus_whatsapp_window", lambda **_kw: 12345)
    monkeypatch.setattr(wa_client, "press_hotkey", lambda k: actions.append(("key", k)) or "")
    monkeypatch.setattr(wa_client, "type_text", lambda t: actions.append(("type", t)) or "")
    monkeypatch.setattr(wa_client.time, "sleep", lambda _s: None)
    monkeypatch.setattr(wa_client.ctypes.windll.user32, "ShowWindow", lambda *_a: True)
    monkeypatch.setattr(wa_client.ctypes.windll.user32, "SetForegroundWindow", lambda *_a: True)

    ok, msg = wa_client.prepare_whatsapp_message("mummy", "hi")
    assert ok is True and "Typed 'hi' for mummy" in msg
    # Verify Enter was NOT pressed after typing message, and ctrl+a+backspace cleared box
    assert actions[-1] == ("type", "hi")
    assert ("key", "ctrl+a") in actions and ("key", "backspace") in actions

    sent = wa_client.confirm_send_whatsapp()
    assert "sent" in sent.lower()
    assert actions[-1] == ("key", "enter")

    cancelled = wa_client.cancel_whatsapp_draft()
    assert "Cancelled" in cancelled


def test_phase6_tools_enforce_high_risk_confirmation() -> None:
    reg = ToolRegistry(PermissionManager(confirm_callback=lambda req: False))
    register_phase6_tools(reg)

    # Low risk draft works without prompt
    draft = reg.execute("draft_whatsapp", origin="local", recipient="Sam", message="Hi")
    assert "Sam" in draft

    # High risk sends are blocked when confirmation returns False
    for tool_name, kwargs in (
        ("send_email", {"to": "a@b.com", "subject": "Hi", "body": "Test"}),
        ("send_whatsapp", {"recipient": "+911234567890", "message": "Test"}),
        ("send_messenger", {"recipient": "Alex", "message": "Test"}),
    ):
        try:
            reg.execute(tool_name, **kwargs)
            assert False, f"Expected PermissionError for {tool_name}"
        except PermissionError:
            pass
