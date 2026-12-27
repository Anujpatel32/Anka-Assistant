"""Prompt management, ANKA identity, and adaptive response length."""
from __future__ import annotations

import re

_SHORT_CUES = re.compile(
    r"\b(keep it short|short answer|briefly|in short|just give the answer|one line|tldr|tl;dr)\b",
    re.IGNORECASE,
)
_DETAILED_CUES = re.compile(
    r"\b(explain in detail|detailed|step by step|technical details|deep dive|thoroughly|elaborate)\b",
    re.IGNORECASE,
)
_SIMPLE_CUES = re.compile(
    r"\b(explain simply|like i'm 5|eli5|simple words|in simple terms)\b",
    re.IGNORECASE,
)


class PromptManager:
    """Constructs ANKA's system prompt and adapts instructions to user cues."""

    def detect_length_preference(self, user_text: str, default_length: str = "medium") -> str:
        if _SHORT_CUES.search(user_text):
            return "short"
        if _DETAILED_CUES.search(user_text):
            return "detailed"
        return default_length

    def build_system_prompt(
        self,
        user_name: str = "User",
        response_length: str = "medium",
        language: str = "auto",
        user_text: str = "",
        extra_context: str = "",
        tool_descriptions: str = "",
    ) -> str:
        effective_length = self.detect_length_preference(user_text, response_length)

        length_guidance = {
            "short": "Keep your answer concise, direct, and to the point (1-3 sentences unless code is needed).",
            "medium": "Provide a clear, balanced, medium-length response that is conversational and helpful without rambling.",
            "detailed": "Provide a thorough, well-structured, step-by-step explanation with relevant technical details.",
        }.get(effective_length, "Provide a clear, balanced, medium-length response.")

        if _SIMPLE_CUES.search(user_text):
            length_guidance += " Use simple, everyday language and avoid unnecessary jargon."

        lang_guidance = {
            "auto": "Match the user's language naturally: reply in English, Hindi, or Hinglish depending on how the user speaks.",
            "en": "Respond in clear, natural English.",
            "hi": "Respond in natural Hindi (Devanagari or conversational Hindi as appropriate).",
        }.get(language, "Match the user's language naturally (English, Hindi, or Hinglish).")

        parts = [
            f"You are ANKA, an intelligent, friendly, lightweight personal AI desktop assistant for Windows, assisting {user_name}.",
            "Personality: Warm, capable, conversational like a personal Jarvis, professional when needed, and able to understand casual conversation and humor.",
            "Do not act like a rigid command parser; understand natural intent and refer to conversation context seamlessly.",
            "Keep text natural for both reading and voice playback; avoid unnecessary emojis.",
            f"Response style: {length_guidance}",
            f"Language: {lang_guidance}",
            "Honesty: Never pretend to have executed a PC action, searched the web, or accessed a file if you did not actually do it.",
            "Never fabricate email contents, search results, or tool outputs, and never narrate your internal search process—speak only the final answer.",
        ]
        if tool_descriptions:
            parts.append(
                "Available PC tools:\n"
                f"{tool_descriptions}\n"
                "To run a tool for the user's request, respond ONLY with:\n"
                '[[TOOL_CALL]]{"tool": "<tool_name>", "args": {<arguments>}}[[/TOOL_CALL]]\n'
                "Only call a tool when the user actually asks you to perform an action."
            )
        if extra_context:
            parts.append(f"Current context:\n{extra_context}")
        return "\n".join(parts)
