"""Unit tests for the 5-metric DSP evaluator and Harbor reward.json contract."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from sound_design_bench.metrics.composite import combine_dsp_metrics, score_submission
from sound_design_bench.metrics.dsp import compute_dsp_metrics

SR = 48_000


def _synth_pluck(freq: float, dur: float = 1.5, gain: float = 0.6, stereo_detune: float = 0.0) -> np.ndarray:
    t = np.arange(int(SR * dur), dtype=np.float64) / SR
    env = np.exp(-t * 3.5) * np.minimum(1.0, t / 0.005)
    left = np.sin(2 * np.pi * (freq - stereo_detune) * t) + 0.35 * np.sin(4 * np.pi * (freq - stereo_detune) * t)
    right = np.sin(2 * np.pi * (freq + stereo_detune) * t) + 0.35 * np.sin(4 * np.pi * (freq + stereo_detune) * t)
    return gain * np.stack([left * env, right * env], axis=1)


def test_identical_audio_scores_one() -> None:
    sig = _synth_pluck(220.0, stereo_detune=0.5)
    dsp = compute_dsp_metrics(sig, sig, sample_rate=SR)
    comp = combine_dsp_metrics(dsp)
    assert comp.reward > 0.999
    assert dsp.mrstft_sim > 0.999
    assert dsp.mel_sim > 0.999
    assert dsp.env_sim > 0.999
    assert dsp.spectral_traj_sim > 0.999
    assert dsp.loudness_sim > 0.999


def test_silence_and_nan_score_zero() -> None:
    sig = _synth_pluck(220.0)
    silent = np.zeros_like(sig)
    assert combine_dsp_metrics(compute_dsp_metrics(sig, silent, sample_rate=SR)).reward == 0.0

    bad = sig.copy()
    bad[100, 0] = np.nan
    assert combine_dsp_metrics(compute_dsp_metrics(sig, bad, sample_rate=SR)).reward == 0.0


def test_micro_lag_tolerance_within_3ms() -> None:
    sig = _synth_pluck(220.0)
    shifted = np.zeros_like(sig)
    # Shift by 64 samples (1.33 ms = 1 Pd DSP block)
    shifted[64:] = sig[:-64]
    dsp = compute_dsp_metrics(sig, shifted, sample_rate=SR)
    comp = combine_dsp_metrics(dsp)
    assert abs(dsp.lag_samples - 64) <= 6
    assert comp.reward > 0.95


def test_monotonic_degradation_pitch_and_noise() -> None:
    rng = np.random.default_rng(7)
    target = _synth_pluck(220.0)
    close = _synth_pluck(224.0)  # ~0.3 semitones off
    far = _synth_pluck(330.0)  # perfect fifth off
    noise = rng.normal(0.0, 0.2, size=target.shape)

    s_close = combine_dsp_metrics(compute_dsp_metrics(target, close, sample_rate=SR)).reward
    s_far = combine_dsp_metrics(compute_dsp_metrics(target, far, sample_rate=SR)).reward
    s_noise = combine_dsp_metrics(compute_dsp_metrics(target, noise, sample_rate=SR)).reward

    assert s_close > s_far > s_noise
    assert s_noise < 0.25


def test_score_submission_writes_harbor_safe_numeric_reward_json(tmp_path: Path) -> None:
    seed_oracle = Path(__file__).resolve().parent.parent / "seed_tasks" / "t1_01_subtractive_pluck" / "oracle.pd"
    sub_dir = tmp_path / "workspace"
    sub_dir.mkdir()
    (sub_dir / "submission.pd").write_text(seed_oracle.read_text(encoding="utf-8"), encoding="utf-8")

    ref_wav = tmp_path / "target.wav"
    from sound_design_bench.engines.puredata import PureDataAdapter

    r = PureDataAdapter().render(sub_dir, ref_wav, duration_sec=2.0, sample_rate=SR, subtype="PCM_24")
    assert r.success

    out_dir = tmp_path / "verifier_logs"
    score = score_submission(sub_dir, ref_wav, out_dir, duration_sec=2.0, sample_rate=SR)
    assert score.reward > 0.98

    reward_json = json.loads((out_dir / "reward.json").read_text(encoding="utf-8"))
    assert "reward" in reward_json
    for k, v in reward_json.items():
        assert isinstance(v, (int, float)) and not isinstance(v, bool), f"Non-numeric reward key {k}: {v!r}"
        assert np.isfinite(v)
    assert (out_dir / "rendered.wav").exists()
    assert (out_dir / "verifier_details.json").exists()
