"""Interruptible voice conversation pipeline with wake word and speaker verification."""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Callable

import numpy as np

from config.settings import ConfigManager
from voice.speaker import SpeakerVerifier
from voice.stt import SpeechRecognizer
from voice.tts import TTSEngine

logger = logging.getLogger("anka.voice.pipeline")


def match_wake_word(text: str, wake_word: str = "hey anka") -> tuple[bool, str]:
    """Check whether text contains the wake word and return (matched, remainder)."""
    cleaned = text.strip()
    if not cleaned:
        return False, ""

    ww = re.escape(wake_word.strip().lower())
    # Allow common phonetic variants for "anka" (anca/onka)
    variants = [ww, r"hey\s+an[ck]a", r"ok\s+an[ck]a", r"\ban[ck]a\b", r"हे\s+अंका"]
    pattern = re.compile(r"(?:^|\b)(?:" + "|".join(variants) + r")[\s,.:!?-]*", re.IGNORECASE)
    m = pattern.search(cleaned)
    if not m:
        return False, ""
    remainder = (cleaned[: m.start()] + " " + cleaned[m.end() :]).strip()
    return True, remainder


class VoicePipeline:
    """Manages push-to-talk, wake word, continuous listening, speaker verification, and barge-in."""

    def __init__(self, config_manager: ConfigManager) -> None:
        self._cm = config_manager
        cfg = self._cm.config.voice
        self.tts = TTSEngine(rate=cfg.speech_rate, volume=cfg.speech_volume)
        self.stt = SpeechRecognizer(
            device_index=cfg.mic_device_index,
            silence_seconds=cfg.vad_silence_seconds,
        )
        self.speaker = SpeakerVerifier()
        self._paused = False
        self._barge_stop = threading.Event()
        self._listen_cancel = threading.Event()
        self._bg_stop = threading.Event()
        self._bg_thread: threading.Thread | None = None
        self._manual_listening = False
        self._on_barge_in: Callable[[], None] | None = None

    def set_barge_in_callback(self, callback: Callable[[], None]) -> None:
        self._on_barge_in = callback

    def apply_config(self) -> None:
        cfg = self._cm.config.voice
        self.tts.configure(rate=cfg.speech_rate, volume=cfg.speech_volume)
        self.stt.device_index = cfg.mic_device_index
        self.stt.silence_seconds = cfg.vad_silence_seconds

    @property
    def is_paused(self) -> bool:
        return self._paused

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.interrupt()

    def listen_once(self) -> str | None:
        """Capture one utterance and enforce speaker verification if enabled."""
        if self._paused or not self._cm.config.voice.enabled:
            return None
        self._listen_cancel.clear()
        self._manual_listening = True
        try:
            text, audio, sr = self.stt.listen_with_audio(
                language=self._cm.config.voice.language,
                cancel_event=self._listen_cancel,
            )
        finally:
            self._manual_listening = False
        if not text:
            return None

        if self._cm.config.voice.speaker_verification_enabled and self.speaker.is_enrolled():
            if audio is None:
                return None
            ok, score = self.speaker.verify(audio, sr)
            logger.info("Speaker verification: match=%s score=%.3f", ok, score)
            if not ok:
                return None
        return text

    def enroll_voice_sample(self, duration_seconds: float = 3.0) -> tuple[np.ndarray, int] | None:
        """Record a short voice sample for speaker enrollment."""
        import sounddevice as sd

        sr = self.stt._get_sample_rate()
        n_samples = int(sr * duration_seconds)
        try:
            recording = sd.rec(
                n_samples,
                samplerate=sr,
                channels=1,
                dtype="float32",
                device=self.stt.device_index,
            )
            sd.wait()
            return recording.flatten(), sr
        except Exception as exc:
            logger.error("Voice enrollment recording failed: %s", exc)
            return None

    def start_background_listener(
        self,
        on_command: Callable[[str], None],
        on_wake_detected: Callable[[], None] | None = None,
        is_busy: Callable[[], bool] | None = None,
    ) -> None:
        """Run background wake-word or continuous listening loop."""
        self.stop_background_listener()
        self._bg_stop = threading.Event()

        def _loop() -> None:
            while not self._bg_stop.is_set():
                cfg = self._cm.config.voice
                if (
                    self._paused
                    or not cfg.enabled
                    or cfg.listening_mode == "push_to_talk"
                    or self._manual_listening
                    or self.tts.is_speaking
                    or (is_busy is not None and is_busy())
                ):
                    time.sleep(0.25)
                    continue

                text = self.listen_once()
                if self._bg_stop.is_set() or not text:
                    continue

                if cfg.listening_mode == "continuous":
                    on_command(text)
                elif cfg.listening_mode == "wake_word":
                    matched, remainder = match_wake_word(text, cfg.wake_word)
                    if matched:
                        if remainder:
                            on_command(remainder)
                        else:
                            if on_wake_detected:
                                on_wake_detected()
                            follow_up = self.listen_once()
                            if follow_up:
                                on_command(follow_up)

        self._bg_thread = threading.Thread(target=_loop, name="ANKA-BgListen", daemon=True)
        self._bg_thread.start()

    def stop_background_listener(self) -> None:
        self._bg_stop.set()
        self._listen_cancel.set()

    def speak(self, text: str) -> None:
        if not self._cm.config.voice.enabled or not text.strip():
            return
        self._listen_cancel.set()
        self.tts.speak(text)
        if self._cm.config.voice.barge_in_enabled:
            self._start_barge_in_monitor()

    def interrupt(self) -> None:
        """Immediately stop TTS playback and any active barge-in monitor."""
        self._barge_stop.set()
        self._listen_cancel.set()
        self.tts.stop()

    def _start_barge_in_monitor(self) -> None:
        self._barge_stop.set()
        self._barge_stop = threading.Event()
        threshold = self._cm.config.voice.barge_in_threshold

        def _watch() -> None:
            # Wait briefly for SAPI5 playback to actually begin before calibrating echo floor
            deadline = time.monotonic() + 1.0
            while not self.tts.is_speaking and not self._barge_stop.is_set() and time.monotonic() < deadline:
                time.sleep(0.03)
            if self._barge_stop.is_set():
                return

            def _triggered() -> None:
                if self.tts.is_speaking:
                    logger.info("Barge-in detected: interrupting speech.")
                    self.tts.stop()
                    if self._on_barge_in:
                        self._on_barge_in()

            self.stt.monitor_barge_in(
                stop_monitoring=self._barge_stop,
                on_speech_detected=_triggered,
                threshold=threshold,
            )

        threading.Thread(target=_watch, name="ANKA-BargeIn", daemon=True).start()

    def shutdown(self) -> None:
        self.stop_background_listener()
        self._barge_stop.set()
        self._listen_cancel.set()
        self.tts.shutdown()
