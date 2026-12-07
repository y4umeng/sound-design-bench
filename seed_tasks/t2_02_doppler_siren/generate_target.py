#!/usr/bin/env python3
"""Deterministic physical-acoustics Doppler passing siren generator for Tier 2 Task 2."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt


def generate_doppler_siren(duration_sec: float = 3.5, sample_rate: int = 48_000) -> np.ndarray:
    n = round(duration_sec * sample_rate)
    t = np.arange(n, dtype=np.float64) / sample_rate

    # Vehicle trajectory: v = 28 m/s passing closest approach d_min = 8.5 m at t0 = 1.70 s
    v = 28.0
    d_min = 8.5
    t0 = 1.70
    c = 343.0

    x = v * (t - t0)
    r = np.sqrt(x**2 + d_min**2)
    tau = r / c
    t_emit = t - tau

    # Analytic integrated phase for sinusoidal wail: f(te) = 780 + 170 * sin(2*pi*1.20*te)
    f_center = 780.0
    f_dev = 170.0
    wail_hz = 1.20
    phase = 2.0 * np.pi * (f_center * t_emit - (f_dev / (2.0 * np.pi * wail_hz)) * np.cos(2.0 * np.pi * wail_hz * t_emit))

    # Rich acoustic horn harmonics + subtle saturation
    raw = (
        1.00 * np.sin(phase)
        + 0.42 * np.sin(2.0 * phase)
        + 0.26 * np.sin(3.0 * phase)
        + 0.11 * np.sin(4.0 * phase)
        + 0.06 * np.sin(5.0 * phase)
    )
    horn = np.tanh(0.85 * raw)

    # Distance air absorption: brighter when close, warmer/damped when far
    sos_far = butter(3, 1800.0, btype="lowpass", fs=sample_rate, output="sos")
    horn_far = sosfilt(sos_far, horn)
    closeness = (d_min / r) ** 0.85  # in (0, 1], equals 1.0 at t0
    sig = closeness * horn + (1.0 - closeness) * horn_far
    sig *= closeness

    # Smooth Left -> Right constant-power stereo panning from physical azimuth
    azimuth = np.arctan2(x, d_min)  # (-pi/2, +pi/2)
    pan = np.clip(0.5 + 0.45 * np.sin(azimuth), 0.04, 0.96)
    g_l = np.cos(pan * (np.pi / 2.0))
    g_r = np.sin(pan * (np.pi / 2.0))

    left = sig * g_l
    right = sig * g_r

    # Clean 30 ms boundary fades
    fade_n = min(int(0.03 * sample_rate), n // 4)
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
    parser.add_argument("--duration", type=float, default=3.5)
    parser.add_argument("--sample-rate", type=int, default=48_000)
    args = parser.parse_args()

    audio = generate_doppler_siren(duration_sec=args.duration, sample_rate=args.sample_rate)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(args.output, np.clip(audio, -1.0, 1.0), args.sample_rate, subtype="PCM_24")


if __name__ == "__main__":
    main()
