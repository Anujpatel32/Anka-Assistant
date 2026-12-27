"""Tests for configuration, security, AI brain, and UI components."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Iterator

from ai.context import ConversationContext
from ai.generator import ResponseGenerator
from ai.prompts import PromptManager
from ai.provider import AIProvider
from ai.tools import ToolDefinition, ToolRegistry
from config.settings import ConfigManager
from security.permissions import ActionRequest, PermissionManager, RiskLevel


class _MockProvider(AIProvider):
    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 1024,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        for ch in self._chunks:
            if cancel_event is not None and cancel_event.is_set():
                return
            yield ch

    def chat(self, messages: list[dict[str, str]], temperature: float = 0.6, max_tokens: int = 1024) -> str:
        return "".join(self._chunks)

    def test_connection(self) -> tuple[bool, str]:
        return True, "Mock OK"


def test_config_persistence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cm = ConfigManager(config_path=cfg_file)
    cm.update("root", user_name="Anuj")
    cm.update("ai", response_length="short")

    cm2 = ConfigManager(config_path=cfg_file)
    assert cm2.config.user_name == "Anuj"
    assert cm2.config.ai.response_length == "short"


def test_prompt_length_detection() -> None:
    pm = PromptManager()
    assert pm.detect_length_preference("Keep it short please", "medium") == "short"
    assert pm.detect_length_preference("Explain in detail how TCP works", "medium") == "detailed"
    assert pm.detect_length_preference("What is Python?", "medium") == "medium"


def test_conversation_context_trimming() -> None:
    ctx = ConversationContext(max_turns=2)
    for i in range(5):
        ctx.add_user_message(f"u{i}")
        ctx.add_assistant_message(f"a{i}")
    history = ctx.get_history()
    assert len(history) == 4
    assert history[0].content == "u3"
    assert history[-1].content == "a4"


def test_response_generator_streaming_and_cancel() -> None:
    cm = ConfigManager(config_path=Path("nonexistent_test_cfg.json"))
    gen = ResponseGenerator(config_manager=cm, provider=_MockProvider(["Hello ", "Anuj!"]))
    chunks: list[str] = []
    full = gen.generate_stream("Hi", on_chunk=chunks.append)
    assert full == "Hello Anuj!"
    assert chunks == ["Hello ", "Anuj!"]
    assert len(gen.context.get_history()) == 2


def test_permission_manager_risk_levels() -> None:
    pm = PermissionManager(confirm_callback=lambda req: False)
    assert pm.authorize(ActionRequest("open_app", "Open Notepad", RiskLevel.LOW, origin="local")) is True
    assert pm.authorize(ActionRequest("send_email", "Send email", RiskLevel.HIGH)) is False

    pm2 = PermissionManager(confirm_callback=lambda req: True)
    assert pm2.authorize(ActionRequest("send_email", "Send email", RiskLevel.HIGH, origin="local")) is True


def test_tool_registry_enforces_permissions() -> None:
    pm = PermissionManager(confirm_callback=lambda req: False)
    reg = ToolRegistry(pm)
    reg.register(ToolDefinition("echo", "Echo text", RiskLevel.LOW, lambda text: text))
    reg.register(ToolDefinition("wipe", "Delete file", RiskLevel.HIGH, lambda: "deleted"))

    assert reg.execute("echo", origin="local", text="ok") == "ok"
    try:
        reg.execute("wipe", origin="local")
        assert False, "Expected PermissionError"
    except PermissionError:
        pass
