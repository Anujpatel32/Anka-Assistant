"""Response generation orchestrating prompt, context, and AI provider."""
from __future__ import annotations

import logging
import threading
from typing import Callable

from ai.context import ConversationContext
from ai.prompts import PromptManager
from ai.provider import AIProvider, AIProviderError
from config.settings import ConfigManager

logger = logging.getLogger("anka.ai.generator")


class ResponseGenerator:
    """Generates streaming or complete responses with barge-in cancellation."""

    def __init__(
        self,
        config_manager: ConfigManager,
        provider: AIProvider,
        context: ConversationContext | None = None,
        prompt_manager: PromptManager | None = None,
    ) -> None:
        self._config_manager = config_manager
        self._provider = provider
        self.context = context or ConversationContext()
        self.prompts = prompt_manager or PromptManager()
        self._active_cancel: threading.Event | None = None
        self._lock = threading.Lock()

    def set_provider(self, provider: AIProvider) -> None:
        with self._lock:
            self._provider = provider

    def cancel_current(self) -> None:
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()

    def generate_stream(
        self,
        user_text: str,
        on_chunk: Callable[[str], None] | None = None,
        extra_context: str = "",
    ) -> str:
        """Stream a response for user_text, supporting immediate cancellation."""
        cancel_event = threading.Event()
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            self._active_cancel = cancel_event

        cfg = self._config_manager.config
        system_prompt = self.prompts.build_system_prompt(
            user_name=cfg.user_name,
            response_length=cfg.ai.response_length,
            language=cfg.voice.language,
            user_text=user_text,
            extra_context=extra_context,
        )
        self.context.add_user_message(user_text)
        messages = self.context.build_api_messages(system_prompt)

        collected: list[str] = []
        try:
            for chunk in self._provider.stream_chat(
                messages=messages,
                temperature=cfg.ai.temperature,
                max_tokens=cfg.ai.max_tokens,
                cancel_event=cancel_event,
            ):
                if cancel_event.is_set():
                    break
                collected.append(chunk)
                if on_chunk is not None:
                    on_chunk(chunk)
        except AIProviderError as exc:
            logger.error("AI generation failed: %s", exc)
            raise

        full_text = "".join(collected).strip()
        if full_text:
            self.context.add_assistant_message(full_text)
        return full_text
