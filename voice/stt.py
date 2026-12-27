"""Lightweight microphone capture, adaptive VAD, and speech-to-text."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import numpy as np

from voice.audio_processing import reduce_noise

logger = logging.getLogger("anka.voice.stt")


class SpeechRecognizer:
    """Captures speech using sounddevice + adaptive energy VAD and transcribes it."""

    BLOCK_MS = 100

    def __init__(
        self,
        device_index: int | None = None,
        silence_seconds: float = 1.2,
        energy_threshold: float = 0.006,
    ) -> None:
        self.device_index = device_index
        self.silence_seconds = silence_seconds
        self.energy_threshold = energy_threshold

    def _get_sample_rate(self) -> int:
        import sounddevice as sd

        try:
            info = sd.query_devices(self.device_index, kind="input")
            sr = int(info.get("default_samplerate", 16000))
            return sr if sr > 0 else 16000
        except Exception:
            return 16000

    def listen_with_audio(
        self,
        language: str = "auto",
        max_seconds: float = 15.0,
        cancel_event: threading.Event | None = None,
        apply_noise_reduction: bool = True,
    ) -> tuple[str | None, np.ndarray | None, int]:
        """Record a single utterance, optionally denoise it, and return (text, audio, sr)."""
        import sounddevice as sd

        sample_rate = self._get_sample_rate()
        block_size = int(sample_rate * self.BLOCK_MS / 1000)
        frames: list[np.ndarray] = []
        ambient_rms: list[float] = []
        speech_started = False
        last_speech_time = time.monotonic()
        start_time = time.monotonic()
        threshold = self.energy_threshold

        try:
            with sd.InputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_size,
                device=self.device_index,
            ) as stream:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        return None, None, sample_rate
                    elapsed = time.monotonic() - start_time
                    if elapsed > max_seconds:
                        break
                    data, _ = stream.read(block_size)
                    rms = float(np.sqrt(np.mean(np.square(data))))

                    # Calibrate ambient floor during first 0.3s
                    if elapsed < 0.3 and not speech_started:
                        ambient_rms.append(rms)
                        frames.append(data.copy())
                        if len(ambient_rms) >= 3:
                            avg_noise = sum(ambient_rms) / len(ambient_rms)
                            threshold = max(self.energy_threshold, min(0.03, avg_noise * 2.5))
                        continue

                    if rms >= threshold:
                        speech_started = True
                        last_speech_time = time.monotonic()
                        frames.append(data.copy())
                    elif speech_started:
                        frames.append(data.copy())
                        if time.monotonic() - last_speech_time >= self.silence_seconds:
                            break
                    elif elapsed > 6.0 and not speech_started:
                        logger.info("No speech detected (threshold=%.4f)", threshold)
                        return None, None, sample_rate
        except Exception as exc:
            logger.error("Microphone capture failed (sr=%s, dev=%s): %s", sample_rate, self.device_index, exc)
            return None, None, sample_rate

        if not speech_started or not frames:
            return None, None, sample_rate

        audio_np = np.concatenate(frames, axis=0).flatten().astype(np.float32)
        audio_np -= float(np.mean(audio_np))
        pcm16 = np.clip(audio_np * 32767.0, -32768, 32767).astype(np.int16)
        text = self._transcribe(pcm16.tobytes(), sample_rate=sample_rate, language=language)
        if apply_noise_reduction and text is None:
            denoised = reduce_noise(audio_np, sample_rate)
            pcm_dn = np.clip(denoised * 32767.0, -32768, 32767).astype(np.int16)
            text = self._transcribe(pcm_dn.tobytes(), sample_rate=sample_rate, language=language)
        return text, audio_np, sample_rate

    def listen_once(
        self,
        language: str = "auto",
        max_seconds: float = 15.0,
        cancel_event: threading.Event | None = None,
    ) -> str | None:
        """Record a single utterance until silence and return transcribed text."""
        text, _, _ = self.listen_with_audio(
            language=language,
            max_seconds=max_seconds,
            cancel_event=cancel_event,
        )
        return text

    def _transcribe(self, pcm_bytes: bytes, sample_rate: int, language: str = "auto") -> str | None:
        import speech_recognition as sr

        recognizer = sr.Recognizer()
        audio_data = sr.AudioData(pcm_bytes, sample_rate, 2)
        lang_code = {
            "auto": "en-IN",
            "en": "en-US",
            "hi": "hi-IN",
        }.get(language, "en-IN")

        try:
            text = recognizer.recognize_google(audio_data, language=lang_code)
            return text.strip() if text else None
        except sr.UnknownValueError:
            logger.info("Speech could not be understood.")
            return None
        except sr.RequestError as exc:
            logger.warning("Speech recognition request failed: %s", exc)
            return None

    def monitor_barge_in(
        self,
        stop_monitoring: threading.Event,
        on_speech_detected: Callable[[], None],
        threshold: float = 0.025,
    ) -> None:
        """Watch microphone energy while ANKA speaks to trigger intentional barge-in."""
        import sounddevice as sd

        sample_rate = self._get_sample_rate()
        block_size = int(sample_rate * 0.08)
        consecutive_hits = 0
        echo_samples: list[float] = []
        active_threshold = threshold
        start_time = time.monotonic()
        try:
            with sd.InputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_size,
                device=self.device_index,
            ) as stream:
                while not stop_monitoring.is_set():
                    data, _ = stream.read(block_size)
                    rms = float(np.sqrt(np.mean(np.square(data))))
                    elapsed = time.monotonic() - start_time
                    # Calibrate speaker-echo baseline during first 0.4s of playback
                    if elapsed < 0.4:
                        echo_samples.append(rms)
                        if len(echo_samples) >= 3:
                            avg_echo = sum(echo_samples) / len(echo_samples)
                            active_threshold = max(threshold, min(0.055, avg_echo * 1.5))
                            logger.debug("Barge-in echo baseline=%.4f threshold=%.4f", avg_echo, active_threshold)
                        continue

                    if rms >= active_threshold:
                        consecutive_hits += 1
                        if consecutive_hits >= 3:
                            logger.info("Barge-in triggered (rms=%.4f >= %.4f)", rms, active_threshold)
                            on_speech_detected()
                            return
                    else:
                        consecutive_hits = 0
        except Exception as exc:
            logger.debug("Barge-in monitor stopped: %s", exc)
