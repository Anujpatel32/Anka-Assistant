"""Lightweight numpy-based noise reduction for microphone audio."""
from __future__ import annotations

import numpy as np


def reduce_noise(audio: np.ndarray, sample_rate: int, noise_floor_samples: int = 0) -> np.ndarray:
    """Remove DC offset and suppress steady background noise via spectral gating."""
    if audio.size == 0:
        return audio

    sig = audio.astype(np.float32, copy=True)
    # Remove DC offset
    sig -= np.mean(sig)

    # Estimate noise spectrum from leading ambient segment (default first 0.2s)
    n_noise = noise_floor_samples if noise_floor_samples > 0 else min(len(sig) // 4, int(sample_rate * 0.2))
    if n_noise < 256 or len(sig) < 512:
        return sig

    frame_len = 512
    hop = 256

    # Compute average noise magnitude spectrum
    noise_seg = sig[:n_noise]
    noise_specs = []
    for start in range(0, max(1, len(noise_seg) - frame_len + 1), hop):
        win = noise_seg[start : start + frame_len]
        if len(win) < frame_len:
            win = np.pad(win, (0, frame_len - len(win)))
        noise_specs.append(np.abs(np.fft.rfft(win * np.hanning(frame_len))))
    if not noise_specs:
        return sig
    noise_mag = np.mean(noise_specs, axis=0) * 1.35

    # Overlap-add spectral subtraction
    window = np.hanning(frame_len)
    out = np.zeros(len(sig) + frame_len, dtype=np.float32)
    norm = np.zeros(len(sig) + frame_len, dtype=np.float32)

    for start in range(0, len(sig), hop):
        chunk = sig[start : start + frame_len]
        if len(chunk) < frame_len:
            chunk = np.pad(chunk, (0, frame_len - len(chunk)))
        spec = np.fft.rfft(chunk * window)
        mag = np.abs(spec)
        phase = np.angle(spec)
        # Soft spectral floor (keep 15% to avoid musical noise artifacts)
        cleaned_mag = np.maximum(mag - noise_mag, mag * 0.15)
        cleaned_frame = np.fft.irfft(cleaned_mag * np.exp(1j * phase), n=frame_len).astype(np.float32)
        out[start : start + frame_len] += cleaned_frame * window
        norm[start : start + frame_len] += window * window

    mask = norm > 1e-6
    out[mask] /= norm[mask]
    return np.clip(out[: len(sig)], -1.0, 1.0)
