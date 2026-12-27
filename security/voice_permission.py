"""Voice-verified permission handler for sensitive and high-risk ANKA actions."""
from __future__ import annotations

import logging
import re
import time
from typing import Callable

from config.settings import ConfigManager
from security.permissions import ActionRequest, RiskLevel
from voice.pipeline import VoicePipeline

logger = logging.getLogger("anka.security.voice_permission")

_MEDIUM_YES_WORDS = {
    "yes",
    "yeah",
    "yep",
    "confirm",
    "approve",
    "approved",
    "ok",
    "okay",
    "sure",
    "haan",
    "haa",
    "han",
    "ha",
    "हाँ",
    "हां",
    "kar do",
    "kardo",
    "कर दो",
    "thik hai",
    "theek hai",
    "ठीक है",
    "bhej do",
    "चलाओ",
}

_NEGATIVE_WORDS = {
    "no",
    "nope",
    "nah",
    "cancel",
    "stop",
    "abort",
    "deny",
    "nahi",
    "nahin",
    "नहीं",
    "mat",
    "मत",
    "rehne do",
}


def required_action_keywords(request: ActionRequest) -> tuple[str, set[str]]:
    """Return (primary_label, accepted_action_keywords) for high-risk 'confirm <action>' checks."""
    name = request.action_name.lower()
    desc = request.description.lower()
    if "delete" in name or "delete" in desc or "remove" in name:
        return "delete", {"delete", "remove", "hatao", "डिलीट"}
    if "send" in name or "send" in desc or "email" in name or "whatsapp" in name or "messenger" in name:
        return "send", {"send", "bhejo", "भेजो"}
    if "powershell" in name or "command" in desc or "run" in name or "exec" in name:
        return "run", {"run", "execute", "command", "chalao", "चलाओ"}
    if "close" in name or "close" in desc:
        return "close", {"close", "band", "बंद"}
    if "open" in name or "app" in name or "launch" in name:
        return "run", {"run", "open", "launch", "start", "chalao", "kholo"}
    return "action", {"action", name.replace("_", " ")}


def is_approved_phrase(transcript: str, request: ActionRequest) -> bool:
    """Validate whether transcript clearly approves the requested action."""
    if not transcript or not transcript.strip():
        return False
    cleaned = re.sub(r"[^\w\s]", " ", transcript.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    words = set(cleaned.split())

    # Any explicit negative/cancel word immediately denies
    if words & _NEGATIVE_WORDS or any(neg in cleaned for neg in ("karo mat", "mat karo", "rehne do")):
        return False

    if request.risk == RiskLevel.HIGH:
        has_confirm = "confirm" in words or "konfirm" in words or "कन्फर्म" in words
        if not has_confirm:
            return False
        _label, action_kws = required_action_keywords(request)
        return any(kw in cleaned for kw in action_kws)

    # MEDIUM risk: require clear affirmative in English, Hindi, or Hinglish
    if cleaned in _MEDIUM_YES_WORDS:
        return True
    if words & {"yes", "yeah", "yep", "confirm", "approve", "approved", "haan", "haa", "han", "हाँ", "हां"}:
        return True
    return any(phrase in cleaned for phrase in ("kar do", "kardo", "कर दो", "theek hai", "thik hai", "ठीक है"))


class VoicePermissionVerifier:
    """Speaks the exact action + target, waits for TTS to finish, and verifies enrolled voice."""

    def __init__(
        self,
        config_manager: ConfigManager,
        voice_pipeline: VoicePipeline,
        on_status: Callable[[str], None] | None = None,
        listen_timeout: float = 8.0,
    ) -> None:
        self._cm = config_manager
        self._voice = voice_pipeline
        self._on_status = on_status
        self._listen_timeout = listen_timeout

    def check_availability(self) -> tuple[bool, str]:
        if not self._cm.config.voice.enabled:
            return False, "Permission denied: voice is disabled in Settings."
        if not self._voice.speaker.is_enrolled():
            return False, "Permission denied: no enrolled voiceprint found. Enroll your voice in Settings -> Voice."
        if self._voice.is_paused:
            return False, "Permission denied: voice listening is paused."
        return True, "OK"

    def build_prompt(self, request: ActionRequest) -> str:
        target_part = f" on {request.target}" if request.target else ""
        action_desc = f"I am about to run {request.action_name}{target_part}. {request.description}."
        if request.risk == RiskLevel.HIGH:
            label, _ = required_action_keywords(request)
            return f"{action_desc} Say 'confirm {label}' to proceed."
        return f"{action_desc} Should I proceed? Say yes to approve."

    def request_approval(self, request: ActionRequest) -> tuple[bool, str]:
        ok, avail_msg = self.check_availability()
        if not ok:
            return False, avail_msg

        prompt = self.build_prompt(request)
        if self._on_status:
            self._on_status(f"[Permission] {prompt}")

        # Stop any active mic capture or barge-in so ANKA never hears her own speech
        self._voice.interrupt()
        self._voice.tts.speak(prompt)

        # Wait for TTS to start and finish completely before opening the microphone
        start_wait = time.monotonic()
        while not self._voice.tts.is_speaking and (time.monotonic() - start_wait) < 1.5:
            time.sleep(0.03)
        while self._voice.tts.is_speaking and (time.monotonic() - start_wait) < 20.0:
            time.sleep(0.05)
        time.sleep(0.25)  # acoustic echo settle guard

        try:
            text, audio, sr = self._voice.stt.listen_with_audio(
                language=self._cm.config.voice.language,
                max_seconds=self._listen_timeout,
            )
        except Exception as exc:
            logger.error("Voice permission mic error: %s", exc)
            return False, f"Permission denied: microphone error ({exc})."

        if not text or audio is None:
            return False, "Permission denied: no clear response heard (silence or timeout)."

        matched, score = self._voice.speaker.verify(audio, sr)
        logger.info("Voice permission speaker check: match=%s score=%.3f text=%r", matched, score, text)
        if not matched:
            return False, "Permission denied: voice did not match enrolled speaker."

        if not is_approved_phrase(text, request):
            return False, f"Permission denied: heard '{text}', which is not a valid confirmation."

        return True, "Approved by enrolled voice."
