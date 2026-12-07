#!/usr/bin/env python3
"""Deterministic SciPy physical/DSP ocean surf generator for Tier 2 Task 1."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt


def _colored_noise(rng: np.random.Generator, n: int, sr: int, exponent: float, knee_hz: float) -> np.ndarray:
    white = rng.standard_normal(n)
    spec = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    shaping = 1.0 / ((freqs + knee_hz) ** exponent)
    shaping[0] = 0.0
    out = np.fft.irfft(spec * shaping, n=n)
    out /= float(np.std(out) + 1e-12)
    return out


def generate_ocean_waves(duration_sec: float = 4.0, sample_rate: int = 48_000) -> np.ndarray:
    n = round(duration_sec * sample_rate)
    t = np.arange(n, dtype=np.float64) / sample_rate
    rng = np.random.default_rng(101)

    # Decorrelated stereo deep surf body (pink/brown noise) + brighter foam spray
    body_l = _colored_noise(rng, n, sample_rate, exponent=0.72, knee_hz=30.0)
    body_r = _colored_noise(rng, n, sample_rate, exponent=0.72, knee_hz=30.0)
    foam_l = _colored_noise(rng, n, sample_rate, exponent=0.28, knee_hz=180.0)
    foam_r = _colored_noise(rng, n, sample_rate, exponent=0.28, knee_hz=180.0)

    # Filter banks completely outside Pure Data (4th-order deep body + 3rd-order natural foam rolloff)
    sos_body = butter(4, [38.0, 520.0], btype="bandpass", fs=sample_rate, output="sos")
    sos_foam = butter(3, [420.0, 4600.0], btype="bandpass", fs=sample_rate, output="sos")
    body_l = sosfilt(sos_body, body_l)
    body_r = sosfilt(sos_body, body_r)
    foam_l = sosfilt(sos_foam, foam_l)
    foam_r = sosfilt(sos_foam, foam_r)

    # Normalize layers to consistent RMS before artistic blending
    for arr in (body_l, body_r, foam_l, foam_r):
        arr /= float(np.sqrt(np.mean(arr**2)) + 1e-12)

    # Two rolling stereo wave crests with realistic quiet wash troughs:
    # Wave 1 peaks around 1.15 s (slightly Left), Wave 2 peaks around 2.75 s (slightly Right)
    w1 = np.exp(-0.5 * ((t - 1.15) / 0.44) ** 2)
    w2 = np.exp(-0.5 * ((t - 2.75) / 0.52) ** 2)

    env_l = 0.06 + 0.80 * w1 + 0.54 * w2
    env_r = 0.06 + 0.44 * w1 + 0.88 * w2

    foam_env_l = 0.03 + 0.84 * (w1**1.9) + 0.56 * (w2**1.9)
    foam_env_r = 0.03 + 0.44 * (w1**1.9) + 0.92 * (w2**1.9)

    left = 0.68 * body_l * env_l + 0.44 * foam_l * foam_env_l
    right = 0.68 * body_r * env_r + 0.44 * foam_r * foam_env_r

    # Smooth 40 ms edge fades
    fade_n = min(int(0.04 * sample_rate), n // 4)
    ramp = np.linspace(0.0, 1.0, fade_n)
    left[:fade_n] *= ramp
    right[:fade_n] *= ramp
    left[-fade_n:] *= ramp[::-1]
    right[-fade_n:] *= ramp[::-1]

    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) + 1e-12
    stereo *= (10.0 ** (-1.5 / 20.0)) / peak
    return stereo


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration", type=float, default=4.0)
    parser.add_argument("--sample-rate", type=int, default=48_000)
    args = parser.parse_args()

    audio = generate_ocean_waves(duration_sec=args.duration, sample_rate=args.sample_rate)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(args.output, np.clip(audio, -1.0, 1.0), args.sample_rate, subtype="PCM_24")


if __name__ == "__main__":
    main()
