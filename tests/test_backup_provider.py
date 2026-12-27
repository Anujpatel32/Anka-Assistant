"""Tests for Task 5 Groq backup AI provider and FallbackProvider."""
from __future__ import annotations

import logging
import threading
from typing import Iterator

from ai.provider import AIProvider, AIProviderError, FallbackProvider, GroqProvider
from core.logger import SecretRedactingFilter


class _FailingProvider(AIProvider):
    def __init__(self, msg: str = "NVIDIA rate limit reached (429).") -> None:
        self._msg = msg

    def stream_chat(self, messages, temperature=0.6, max_tokens=1024, cancel_event=None) -> Iterator[str]:
        raise AIProviderError(self._msg)
        yield ""  # pragma: no cover

    def chat(self, messages, temperature=0.6, max_tokens=1024) -> str:
        raise AIProviderError(self._msg)

    def test_connection(self) -> tuple[bool, str]:
        return False, self._msg


class _OkProvider(AIProvider):
    def __init__(self, reply: str = "Hello from Groq backup!") -> None:
        self._reply = reply

    def stream_chat(self, messages, temperature=0.6, max_tokens=1024, cancel_event=None) -> Iterator[str]:
        yield self._reply

    def chat(self, messages, temperature=0.6, max_tokens=1024) -> str:
        return self._reply

    def test_connection(self) -> tuple[bool, str]:
        return True, "Connected to Groq"


def test_fallback_provider_uses_backup_on_rate_limit() -> None:
    fb = FallbackProvider(primary=_FailingProvider(), backup=_OkProvider())
    out = fb.chat([{"role": "user", "content": "hi"}])
    assert out == "Hello from Groq backup!"
    ok, msg = fb.test_connection()
    assert ok is True and "backup ready" in msg.lower()


def test_fallback_provider_raises_when_no_backup() -> None:
    fb = FallbackProvider(primary=_FailingProvider("NVIDIA down"), backup=None)
    try:
        fb.chat([{"role": "user", "content": "hi"}])
        assert False, "Expected AIProviderError"
    except AIProviderError as exc:
        assert "NVIDIA down" in str(exc)


def test_groq_provider_defaults_and_key_redaction() -> None:
    gp = GroqProvider(api_key="gsk_test1234567890")
    assert gp.base_url == "https://api.groq.com/openai/v1"
    assert gp.model == "llama-3.3-70b-versatile"

    filt = SecretRedactingFilter()
    rec = logging.LogRecord("anka", logging.INFO, "", 0, "key=gsk_test1234567890", (), None)
    filt.filter(rec)
    assert "gsk_test1234567890" not in rec.msg
