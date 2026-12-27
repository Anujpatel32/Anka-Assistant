"""Provider-independent AI interface, NVIDIA NIM, Groq backup, and fallback wrapper."""
from __future__ import annotations

import json
import logging
import threading
from abc import ABC, abstractmethod
from typing import Iterator

import httpx

logger = logging.getLogger("anka.ai.provider")


class AIProviderError(Exception):
    """Raised when an AI provider request fails."""


class AIProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        """Yield response text chunks as they arrive."""

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
    ) -> str:
        """Return the complete response text."""

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Verify API connectivity and credentials."""


class OpenAICompatibleProvider(AIProvider):
    """Shared OpenAI-compatible SSE streaming client (NVIDIA NIM, Groq, etc.)."""

    provider_label: str = "AI"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = httpx.Timeout(connect=10.0, read=timeout, write=15.0, pool=10.0)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        if not self.api_key:
            raise AIProviderError(f"{self.provider_label} API key is not configured. Please add it in Settings.")

        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                    if resp.status_code == 401:
                        raise AIProviderError(f"Invalid {self.provider_label} API key (401 Unauthorized).")
                    if resp.status_code == 429:
                        raise AIProviderError(f"{self.provider_label} rate limit reached (429).")
                    if resp.status_code >= 400:
                        body = resp.read().decode("utf-8", errors="ignore")
                        raise AIProviderError(f"{self.provider_label} error ({resp.status_code}): {body[:200]}")

                    for line in resp.iter_lines():
                        if cancel_event is not None and cancel_event.is_set():
                            logger.info("AI stream cancelled due to interruption.")
                            return
                        if not line:
                            continue
                        if line.startswith("data: "):
                            data_str = line[6:].strip()
                            if data_str == "[DONE]":
                                return
                            try:
                                chunk = json.loads(data_str)
                                delta = chunk["choices"][0].get("delta", {})
                                content = delta.get("content")
                                if content:
                                    yield content
                            except (json.JSONDecodeError, KeyError, IndexError):
                                continue
        except httpx.TimeoutException as exc:
            raise AIProviderError(f"Connection to {self.provider_label} timed out.") from exc
        except httpx.RequestError as exc:
            raise AIProviderError(f"Network error contacting {self.provider_label}: {exc}") from exc

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
    ) -> str:
        return "".join(self.stream_chat(messages, temperature=temperature, max_tokens=max_tokens))

    def test_connection(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, f"No {self.provider_label} API key provided."
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "temperature": 0.0,
            "max_tokens": 8,
            "stream": False,
        }
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=35.0, write=10.0, pool=10.0)) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 401:
                    return False, f"Invalid {self.provider_label} API key (401 Unauthorized)."
                if resp.status_code == 404:
                    return False, f"Model '{self.model}' not found (404)."
                if resp.status_code == 429:
                    return False, f"{self.provider_label} rate limit reached (429). Please wait a moment."
                if resp.status_code >= 400:
                    return False, f"{self.provider_label} error ({resp.status_code}): {resp.text[:200]}"
                data = resp.json()
                content = data.get("choices", [{}])[0].get("message", {}).get("content") or ""
                if content.strip():
                    return True, f"Connected to {self.provider_label} ({self.model})."
                return True, f"Authenticated with {self.provider_label} ({self.model})."
        except httpx.TimeoutException:
            return False, f"Connection to {self.provider_label} timed out."
        except httpx.RequestError as exc:
            return False, f"Network error contacting {self.provider_label}: {exc}"

    def list_models(self) -> list[str]:
        """Fetch active model IDs from /v1/models."""
        if not self.api_key:
            raise AIProviderError(f"{self.provider_label} API key is required to fetch models.")
        url = f"{self.base_url}/models"
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(url, headers=headers)
                if resp.status_code == 401:
                    raise AIProviderError(f"Invalid {self.provider_label} API key (401 Unauthorized).")
                resp.raise_for_status()
                data = resp.json().get("data", [])
                return sorted(m["id"] for m in data if isinstance(m, dict) and "id" in m)
        except httpx.RequestError as exc:
            raise AIProviderError(f"Failed to fetch models: {exc}") from exc


class NvidiaProvider(OpenAICompatibleProvider):
    """NVIDIA NIM API provider."""

    provider_label = "NVIDIA API"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://integrate.api.nvidia.com/v1",
        model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
        timeout: float = 60.0,
    ) -> None:
        super().__init__(api_key=api_key, base_url=base_url, model=model, timeout=timeout)


class GroqProvider(OpenAICompatibleProvider):
    """Groq OpenAI-compatible backup AI provider."""

    provider_label = "Groq"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.groq.com/openai/v1",
        model: str = "llama-3.3-70b-versatile",
        timeout: float = 45.0,
    ) -> None:
        super().__init__(api_key=api_key, base_url=base_url, model=model, timeout=timeout)


class FallbackProvider(AIProvider):
    """Routes requests to primary provider and automatically falls back to backup on failure/rate-limit."""

    def __init__(self, primary: AIProvider, backup: AIProvider | None = None) -> None:
        self.primary = primary
        self.backup = backup

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        emitted = False
        try:
            for chunk in self.primary.stream_chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                cancel_event=cancel_event,
            ):
                emitted = True
                yield chunk
            return
        except AIProviderError as primary_err:
            if emitted or self.backup is None or (cancel_event is not None and cancel_event.is_set()):
                raise
            logger.warning("Primary AI provider failed (%s); falling back to backup provider.", primary_err)
            for chunk in self.backup.stream_chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                cancel_event=cancel_event,
            ):
                yield chunk

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
    ) -> str:
        return "".join(self.stream_chat(messages, temperature=temperature, max_tokens=max_tokens))

    def test_connection(self) -> tuple[bool, str]:
        ok, msg = self.primary.test_connection()
        if ok or self.backup is None:
            return ok, msg
        b_ok, b_msg = self.backup.test_connection()
        if b_ok:
            return True, f"Primary failed ({msg}); backup ready: {b_msg}"
        return False, f"Primary: {msg} | Backup: {b_msg}"
