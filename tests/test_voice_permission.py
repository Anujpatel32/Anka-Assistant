"""Tests for Task 3 voice-verified permission system."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from config.settings import ConfigManager
from security.permissions import ActionRequest, PermissionManager, RiskLevel
from security.voice_permission import VoicePermissionVerifier, is_approved_phrase


def test_phrase_matching_english_hindi_hinglish() -> None:
    med = ActionRequest("organize_folder", "Organize Downloads", RiskLevel.MEDIUM, target="Downloads")
    assert is_approved_phrase("yes", med) is True
    assert is_approved_phrase("Yes!", med) is True
    assert is_approved_phrase("haan", med) is True
    assert is_approved_phrase("kar do", med) is True
    assert is_approved_phrase("theek hai", med) is True
    assert is_approved_phrase("हाँ", med) is True
    assert is_approved_phrase("ठीक है", med) is True
    # Negations, extra words, and silence must be denied
    assert is_approved_phrase("", med) is False
    assert is_approved_phrase("   ", med) is False
    assert is_approved_phrase("yes don't do it", med) is False
    assert is_approved_phrase("yes please maybe", med) is False
    assert is_approved_phrase("no cancel", med) is False
    assert is_approved_phrase("nahi", med) is False

    high_del = ActionRequest("delete_path", "Delete file", RiskLevel.HIGH, target="notes.txt")
    assert is_approved_phrase("confirm delete", high_del) is True
    assert is_approved_phrase("कन्फर्म डिलीट", high_del) is True
    assert is_approved_phrase("confirm hatao", high_del) is True
    assert is_approved_phrase("yes", high_del) is False
    assert is_approved_phrase("don't confirm delete", high_del) is False
    assert is_approved_phrase("do not confirm delete", high_del) is False
    assert is_approved_phrase("confirm delete please", high_del) is False
    assert is_approved_phrase("confirm send", high_del) is False
    assert is_approved_phrase("", high_del) is False

    high_send = ActionRequest("send_email", "Send email", RiskLevel.HIGH, target="To: a@b.com")
    assert is_approved_phrase("confirm send", high_send) is True
    assert is_approved_phrase("confirm bhejo", high_send) is True
    assert is_approved_phrase("do not confirm send", high_send) is False
    assert is_approved_phrase("confirm delete", high_send) is False

    high_run = ActionRequest("run_powershell", "Run PowerShell command", RiskLevel.HIGH, target="Get-Date")
    assert is_approved_phrase("confirm run", high_run) is True
    assert is_approved_phrase("confirm chalao", high_run) is True
    assert is_approved_phrase("don't confirm run", high_run) is False


def test_voice_permission_verifier_denials_and_ordering(tmp_path: Path) -> None:
    cm = ConfigManager(config_path=tmp_path / "cfg.json")
    events: list[str] = []

    class _FakeTTS:
        is_speaking = False

        def speak(self, text: str) -> None:
            events.append(f"speak:{text}")
            self.is_speaking = False

    class _FakeSTT:
        def __init__(self, result):
            self._result = result

        def listen_with_audio(self, **_kw):
            events.append("listen")
            if isinstance(self._result, Exception):
                raise self._result
            return self._result

    class _FakeSpeaker:
        def __init__(self, enrolled=True, match=True):
            self._enrolled = enrolled
            self._match = match

        def is_enrolled(self) -> bool:
            return self._enrolled

        def verify(self, _audio, _sr):
            return self._match, (0.91 if self._match else 0.40)

    audio = np.ones(1600, dtype=np.float32)
    req = ActionRequest("delete_path", "Delete file", RiskLevel.HIGH, target="secret.txt")

    # 1. Missing voiceprint -> denied
    vp = SimpleNamespace(tts=_FakeTTS(), stt=_FakeSTT(("confirm delete", audio, 16000)), speaker=_FakeSpeaker(enrolled=False), is_paused=False, interrupt=lambda: None)
    verifier = VoicePermissionVerifier(cm, vp, listen_timeout=2.0)  # type: ignore[arg-type]
    ok, msg = verifier.request_approval(req)
    assert ok is False and "enrolled" in msg.lower()

    # 2. Silence / timeout -> denied
    vp.speaker = _FakeSpeaker(enrolled=True, match=True)
    vp.stt = _FakeSTT((None, None, 16000))
    ok, msg = verifier.request_approval(req)
    assert ok is False and "silence" in msg.lower()

    # 3. Mic error -> denied
    vp.stt = _FakeSTT(RuntimeError("no mic"))
    ok, msg = verifier.request_approval(req)
    assert ok is False and "microphone" in msg.lower()

    # 4. Unverified / another voice -> denied
    vp.speaker = _FakeSpeaker(enrolled=True, match=False)
    vp.stt = _FakeSTT(("confirm delete", audio, 16000))
    ok, msg = verifier.request_approval(req)
    assert ok is False and "did not match" in msg.lower()

    # 5. Enrolled voice + "confirm delete" -> approved, and TTS spoke before listen
    events.clear()
    vp.speaker = _FakeSpeaker(enrolled=True, match=True)
    vp.stt = _FakeSTT(("confirm delete", audio, 16000))
    ok, _ = verifier.request_approval(req)
    assert ok is True
    assert events[0].startswith("speak:") and "secret.txt" in events[0]
    assert events[1] == "listen"


def test_one_approval_covers_one_action_only() -> None:
    calls = {"n": 0}

    def _confirm(_req: ActionRequest) -> bool:
        calls["n"] += 1
        return calls["n"] == 1

    pm = PermissionManager(confirm_callback=_confirm)
    req = ActionRequest("delete_path", "Delete file", RiskLevel.HIGH, target="a.txt", origin="local")
    assert pm.authorize(req) is True
    assert pm.authorize(req) is False
    assert calls["n"] == 2
