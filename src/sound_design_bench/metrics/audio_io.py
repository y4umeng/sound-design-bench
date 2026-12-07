"""Audio I/O utilities enforcing 48 kHz stereo float64 evaluation conventions."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

TARGET_SAMPLE_RATE = 48_000


def ensure_stereo(audio: np.ndarray) -> np.ndarray:
    """Convert 1D mono or multi-channel array into contiguous (N, 2) float64."""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.ndim == 2:
        if arr.shape[1] == 1:
            return np.repeat(arr, 2, axis=1)
        if arr.shape[1] == 2:
            return np.ascontiguousarray(arr)
        return np.ascontiguousarray(arr[:, :2])
    raise ValueError(f"Expected 1D or 2D audio array, got shape {arr.shape}")


def load_stereo_wav(path: Path, target_sr: int = TARGET_SAMPLE_RATE) -> tuple[np.ndarray, int]:
    """Load a WAV file as (N, 2) float64, resampling cleanly if sample rate differs."""
    audio, sr = sf.read(path, dtype="float64", always_2d=True)
    audio = ensure_stereo(audio)
    if sr != target_sr:
        gcd = int(np.gcd(sr, target_sr))
        up = target_sr // gcd
        down = sr // gcd
        left = resample_poly(audio[:, 0], up, down)
        right = resample_poly(audio[:, 1], up, down)
        audio = np.stack([left, right], axis=1)
        sr = target_sr
    return audio, sr


def write_wav_pcm24(path: Path, audio: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> None:
    """Write stereo audio as 24-bit PCM WAV (universal lossless target format)."""
    stereo = ensure_stereo(audio)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.clip(stereo, -1.0, 1.0), sample_rate, subtype="PCM_24")


def peak_normalize(audio: np.ndarray, peak_dbfs: float = -1.5) -> np.ndarray:
    """Normalize stereo audio so its maximum absolute peak equals peak_dbfs."""
    stereo = ensure_stereo(audio)
    peak = float(np.max(np.abs(stereo)))
    if peak < 1e-12:
        return stereo
    target_linear = 10.0 ** (peak_dbfs / 20.0)
    return stereo * (target_linear / peak)


def wav_to_pcm16_data_uri(path: Path) -> str:
    """Encode a WAV file as a base64 PCM_16 data URI for universal HTML5 audio playback."""
    audio, sr = sf.read(path, dtype="float64", always_2d=True)
    stereo = np.clip(ensure_stereo(audio), -1.0, 1.0)
    buf = io.BytesIO()
    sf.write(buf, stereo, sr, format="WAV", subtype="PCM_16")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:audio/wav;base64,{b64}"
