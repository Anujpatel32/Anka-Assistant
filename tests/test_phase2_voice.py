"""Tests for Phase 2 voice features: emoji sanitization, noise reduction, speaker verification, wake word."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from voice.audio_processing import reduce_noise
from voice.pipeline import match_wake_word
from voice.speaker import SpeakerVerifier
from voice.tts import sanitize_for_speech


def test_sanitize_for_speech_removes_emojis_and_markdown() -> None:
    raw = "Hello! 😊 **How** can I help you today? 🚀✨ `code`"
    cleaned = sanitize_for_speech(raw)
    assert "😊" not in cleaned
    assert "🚀" not in cleaned
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "Hello! How can I help you today? code" == cleaned


def test_reduce_noise_preserves_length_and_bounds() -> None:
    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    tone = 0.25 * np.sin(2 * np.pi * 440.0 * t) + 0.02 * np.random.default_rng(42).normal(size=sr).astype(np.float32)
    cleaned = reduce_noise(tone, sr)
    assert cleaned.shape == tone.shape
    assert np.max(np.abs(cleaned)) <= 1.0


def test_speaker_verifier_enroll_and_verify(tmp_path: Path) -> None:
    sr = 16000
    t = np.linspace(0, 0.8, int(sr * 0.8), endpoint=False, dtype=np.float32)
    user_voice = 0.4 * np.sin(2 * np.pi * 180.0 * t) + 0.2 * np.sin(2 * np.pi * 360.0 * t)
    other_voice = 0.4 * np.sin(2 * np.pi * 1400.0 * t) + 0.2 * np.sin(2 * np.pi * 2800.0 * t)

    vp_file = tmp_path / "voiceprint.json"
    sv = SpeakerVerifier(voiceprint_path=vp_file, threshold=0.75)
    assert sv.is_enrolled() is False
    assert sv.enroll_samples([(user_voice, sr), (user_voice, sr)]) is True
    assert sv.is_enrolled() is True

    ok_user, score_user = sv.verify(user_voice, sr)
    ok_other, score_other = sv.verify(other_voice, sr)
    assert ok_user is True
    assert score_user > 0.9
    assert ok_other is False
    assert score_other < score_user

    sv.clear()
    assert sv.is_enrolled() is False


def test_match_wake_word() -> None:
    matched, rem = match_wake_word("Hey ANKA what is the weather today", "hey anka")
    assert matched is True
    assert rem == "what is the weather today"

    matched2, rem2 = match_wake_word("Hey Anka", "hey anka")
    assert matched2 is True
    assert rem2 == ""

    matched3, _ = match_wake_word("Open my browser please", "hey anka")
    assert matched3 is False
