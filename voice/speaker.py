"""Lightweight personal voice enrollment and speaker verification."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from config.settings import DATA_DIR

logger = logging.getLogger("anka.voice.speaker")

VOICEPRINT_FILE = DATA_DIR / "voiceprint.json"


def extract_voice_embedding(audio: np.ndarray, sample_rate: int) -> np.ndarray | None:
    """Extract a lightweight L2-normalized log-spectral voice embedding."""
    if audio.size < int(sample_rate * 0.35):
        return None

    sig = audio.astype(np.float32)
    sig = sig - np.mean(sig)
    peak = float(np.max(np.abs(sig)))
    if peak < 1e-4:
        return None
    sig = sig / peak

    frame_len = 512
    hop = 256
    window = np.hanning(frame_len)
    n_bands = 24
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / sample_rate)
    # Focus on human vocal range 80 Hz - 4000 Hz
    band_edges = np.linspace(80.0, min(4000.0, sample_rate / 2.0 - 1.0), n_bands + 1)

    band_vectors: list[np.ndarray] = []
    for start in range(0, len(sig) - frame_len + 1, hop):
        frame = sig[start : start + frame_len]
        if float(np.sqrt(np.mean(frame * frame))) < 0.04:
            continue  # skip silent frames
        mag = np.abs(np.fft.rfft(frame * window))
        vec = np.zeros(n_bands, dtype=np.float32)
        for b in range(n_bands):
            mask = (freqs >= band_edges[b]) & (freqs < band_edges[b + 1])
            if np.any(mask):
                vec[b] = float(np.log1p(np.mean(mag[mask])))
        band_vectors.append(vec)

    if len(band_vectors) < 3:
        return None

    emb = np.mean(band_vectors, axis=0)
    # Mean-center and L2 normalize for cosine similarity
    emb = emb - np.mean(emb)
    norm = float(np.linalg.norm(emb))
    if norm < 1e-6:
        return None
    return emb / norm


class SpeakerVerifier:
    """Stores enrolled voiceprint locally and verifies incoming speech."""

    def __init__(self, voiceprint_path: Path = VOICEPRINT_FILE, threshold: float = 0.68) -> None:
        self._path = voiceprint_path
        self.threshold = threshold
        self._embedding: np.ndarray | None = self._load()

    def _load(self) -> np.ndarray | None:
        if not self._path.exists():
            return None
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            vec = np.array(raw["embedding"], dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            return vec / norm if norm > 1e-6 else None
        except Exception:
            return None

    def is_enrolled(self) -> bool:
        return self._embedding is not None

    def enroll_samples(self, samples: list[tuple[np.ndarray, int]]) -> bool:
        embeddings: list[np.ndarray] = []
        for audio, sr in samples:
            emb = extract_voice_embedding(audio, sr)
            if emb is not None:
                embeddings.append(emb)
        if not embeddings:
            return False

        avg = np.mean(embeddings, axis=0)
        norm = float(np.linalg.norm(avg))
        if norm < 1e-6:
            return False
        avg = avg / norm

        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"embedding": avg.tolist()}), encoding="utf-8")
        self._embedding = avg
        logger.info("Voiceprint enrolled from %d samples.", len(embeddings))
        return True

    def verify(self, audio: np.ndarray, sample_rate: int) -> tuple[bool, float]:
        """Return (is_match, similarity_score)."""
        if self._embedding is None:
            return True, 1.0
        emb = extract_voice_embedding(audio, sample_rate)
        if emb is None:
            return False, 0.0
        score = float(np.dot(self._embedding, emb))
        return score >= self.threshold, round(score, 3)

    def clear(self) -> None:
        self._embedding = None
        if self._path.exists():
            self._path.unlink(missing_ok=True)
