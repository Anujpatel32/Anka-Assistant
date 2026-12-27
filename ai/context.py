"""Conversation history and context retention."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Message:
    role: str  # "user" | "assistant" | "system"
    content: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


class ConversationContext:
    """Maintains bounded, thread-safe conversation history."""

    def __init__(self, max_turns: int = 16) -> None:
        self._max_messages = max_turns * 2
        self._messages: list[Message] = []
        self._lock = threading.RLock()

    def add_user_message(self, content: str) -> None:
        with self._lock:
            self._messages.append(Message(role="user", content=content))
            self._trim()

    def add_assistant_message(self, content: str) -> None:
        with self._lock:
            self._messages.append(Message(role="assistant", content=content))
            self._trim()

    def _trim(self) -> None:
        if len(self._messages) > self._max_messages:
            self._messages = self._messages[-self._max_messages :]

    def build_api_messages(self, system_prompt: str) -> list[dict[str, str]]:
        with self._lock:
            msgs = [{"role": "system", "content": system_prompt}]
            for m in self._messages:
                msgs.append({"role": m.role, "content": m.content})
            return msgs

    def get_history(self) -> list[Message]:
        with self._lock:
            return list(self._messages)

    def clear(self) -> None:
        with self._lock:
            self._messages.clear()
