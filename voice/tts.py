"""Lightweight, interruptible Text-to-Speech engine for Windows using SAPI5."""
from __future__ import annotations

import logging
import queue
import re
import threading
from typing import Callable

logger = logging.getLogger("anka.voice.tts")

_SVS_FLAGS_ASYNC = 1
_SVS_F_PURGE_BEFORE_SPEAK = 2

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"  # emojis, symbols, pictographs
    "\U00002600-\U000027BF"  # dingbats & misc symbols
    "\U0000FE00-\U0000FE0F"  # variation selectors
    "\U0000200D"             # zero-width joiner
    "]+",
    flags=re.UNICODE,
)
_MARKDOWN_RE = re.compile(r"[*_`~#>]+")


def sanitize_for_speech(text: str) -> str:
    """Remove emojis and markdown symbols so TTS reads clean natural prose."""
    cleaned = _EMOJI_RE.sub(" ", text)
    cleaned = _MARKDOWN_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class TTSEngine:
    """Thread-safe, interruptible TTS engine backed by Windows SAPI5."""

    def __init__(self, rate: int = 180, volume: float = 0.9) -> None:
        self._rate = rate
        self._volume = volume
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._speaking_event = threading.Event()
        self._on_start: Callable[[], None] | None = None
        self._on_done: Callable[[], None] | None = None

        self._worker = threading.Thread(target=self._run_loop, name="ANKA-TTS", daemon=True)
        self._worker.start()

    def set_callbacks(
        self,
        on_start: Callable[[], None] | None = None,
        on_done: Callable[[], None] | None = None,
    ) -> None:
        self._on_start = on_start
        self._on_done = on_done

    def configure(self, rate: int, volume: float) -> None:
        self._rate = max(90, min(300, rate))
        self._volume = max(0.0, min(1.0, volume))

    @property
    def is_speaking(self) -> bool:
        return self._speaking_event.is_set()

    def speak(self, text: str) -> None:
        cleaned = sanitize_for_speech(text)
        if not cleaned:
            return
        self._stop_event.clear()
        self._queue.put(cleaned)

    def stop(self) -> None:
        """Immediately halt current speech playback and clear pending items."""
        self._stop_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._speaking_event.clear()

    def shutdown(self) -> None:
        self.stop()
        self._queue.put(None)

    def _sapi_rate(self) -> int:
        # Map 110..260 wpm to SAPI5 Rate (-10..+10), 180 wpm -> 0
        return max(-10, min(10, int(round((self._rate - 180) / 15.0))))

    def _run_loop(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        voice = None
        try:
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            while True:
                item = self._queue.get()
                if item is None:
                    break
                if self._stop_event.is_set():
                    continue

                self._speaking_event.set()
                if self._on_start:
                    self._on_start()

                try:
                    voice.Rate = self._sapi_rate()
                    voice.Volume = max(0, min(100, int(self._volume * 100)))
                    voice.Speak(item, _SVS_FLAGS_ASYNC)
                    while not voice.WaitUntilDone(60):
                        if self._stop_event.is_set():
                            voice.Speak("", _SVS_F_PURGE_BEFORE_SPEAK)
                            break
                except Exception as exc:
                    logger.warning("TTS playback error: %s", exc)
                finally:
                    self._speaking_event.clear()
                    if self._on_done:
                        self._on_done()
        finally:
            voice = None
            pythoncom.CoUninitialize()
