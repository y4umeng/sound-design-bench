"""Perturbation-ladder metric calibration suite across all benchmark tasks."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import butter, resample_poly, sosfilt

from sound_design_bench.engines import get_engine
from sound_design_bench.metrics.audio_io import TARGET_SAMPLE_RATE, load_stereo_wav, write_wav_pcm24
from sound_design_bench.metrics.composite import CompositeScore, combine_dsp_metrics
from sound_design_bench.metrics.dsp import compute_dsp_metrics


@dataclass
class TaskCalibrationRow:
    """Calibration results across perturbation tiers for a single task."""

    task_id: str
    tier: str
    oracle_score: float
    slight_perturb_score: float
    moderate_perturb_score: float
    heavy_perturb_score: float
    distractor_mean_score: float
    white_noise_score: float
    silence_score: float
    oracle_submetrics: dict[str, float]
    monotonic_ok: bool
    notes: list[str]


def _pitch_shift_resample(audio: np.ndarray, ratio: float) -> np.ndarray:
    """Simple deterministic pitch+time stretch/crop perturbation."""
    n = audio.shape[0]
    up = 1000
    down = max(1, int(round(1000 * ratio)))
    out = np.zeros_like(audio)
    for ch in range(2):
        shifted = resample_poly(audio[:, ch], up, down)
        m = min(n, shifted.shape[0])
        out[:m, ch] = shifted[:m]
    return out


def _lowpass_filter(audio: np.ndarray, cutoff_hz: float, sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    sos = butter(4, min(cutoff_hz, sr * 0.45), btype="lowpass", fs=sr, output="sos")
    return np.stack([sosfilt(sos, audio[:, 0]), sosfilt(sos, audio[:, 1])], axis=1)


def _score_arrays(target: np.ndarray, candidate: np.ndarray, sr: int) -> CompositeScore:
    return combine_dsp_metrics(compute_dsp_metrics(target, candidate, sample_rate=sr))


def run_calibration(
    tasks_dir: Path,
    seed_dir: Path,
    *,
    report_out: Path | None = None,
    json_out: Path | None = None,
) -> tuple[list[TaskCalibrationRow], bool]:
    """Run full perturbation ladder calibration across all tasks in tasks_dir."""
    from sound_design_bench.metrics.report import ComparisonEntry, generate_html_report
    from sound_design_bench.tasks.schema import load_seed_spec

    task_dirs = sorted([p for p in tasks_dir.iterdir() if p.is_dir() and (p / "task.toml").exists()])
    if not task_dirs:
        raise FileNotFoundError(f"No compiled tasks found in {tasks_dir}")

    engine = get_engine("puredata")
    rng = np.random.default_rng(42)

    # First load all targets and render all oracles
    targets: dict[str, tuple[np.ndarray, int, Path]] = {}
    oracles: dict[str, tuple[np.ndarray, Path]] = {}
    specs: dict[str, str] = {}

    tmp_ctx = tempfile.TemporaryDirectory(prefix="sdb_calibrate_")
    tmp_dir = Path(tmp_ctx.name)

    try:
        for tdir in task_dirs:
            tid = tdir.name
            ref_wav = tdir / "tests" / "reference" / "target.wav"
            target_audio, sr = load_stereo_wav(ref_wav)
            targets[tid] = (target_audio, sr, ref_wav)

            seed_task_dir = seed_dir / tid
            spec = load_seed_spec(seed_task_dir / "spec.toml")
            specs[tid] = spec.tier

            # Render oracle.pd in clean temp subdir
            sub_dir = tmp_dir / f"sub_{tid}"
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "submission.pd").write_text(
                (seed_task_dir / "oracle.pd").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            oracle_wav = tmp_dir / f"oracle_{tid}.wav"
            res = engine.render(
                submission_dir=sub_dir,
                output_wav=oracle_wav,
                duration_sec=spec.duration_sec,
                sample_rate=sr,
            )
            if not res.success:
                raise RuntimeError(f"Oracle failed to render for {tid}: {res.error}")
            oracle_audio, _ = load_stereo_wav(oracle_wav, target_sr=sr)
            oracles[tid] = (oracle_audio, oracle_wav)

        rows: list[TaskCalibrationRow] = []
        report_entries: list[ComparisonEntry] = []
        all_ok = True

        task_ids = list(targets.keys())
        for tid in task_ids:
            target_audio, sr, ref_wav = targets[tid]
            oracle_audio, oracle_wav = oracles[tid]
            tier = specs[tid]

            oracle_sc = _score_arrays(target_audio, oracle_audio, sr)

            # Controlled perturbations applied to target (so calibration measures metric sensitivity cleanly)
            slight = _lowpass_filter(_pitch_shift_resample(target_audio, 1.03), 7500.0, sr)
            moderate = _lowpass_filter(_pitch_shift_resample(target_audio, 1.18), 2400.0, sr) * 0.65
            heavy = _lowpass_filter(_pitch_shift_resample(target_audio, 1.55), 800.0, sr) * 0.25

            slight_sc = _score_arrays(target_audio, slight, sr)
            moderate_sc = _score_arrays(target_audio, moderate, sr)
            heavy_sc = _score_arrays(target_audio, heavy, sr)

            # Cross-task distractors (other tasks' oracles scored against this target)
            distractor_scores = []
            for other_id in task_ids:
                if other_id == tid:
                    continue
                other_audio, _ = oracles[other_id]
                distractor_scores.append(_score_arrays(target_audio, other_audio, sr).reward)
            distractor_mean = float(np.mean(distractor_scores)) if distractor_scores else 0.0

            noise = rng.normal(0.0, 0.15, size=target_audio.shape)
            noise_sc = _score_arrays(target_audio, noise, sr)
            silence_sc = _score_arrays(target_audio, np.zeros_like(target_audio), sr)

            notes: list[str] = []
            ok = True

            if tier == "tier-1" and oracle_sc.reward < 0.95:
                ok = False
                notes.append(f"Tier-1 oracle {oracle_sc.reward:.3f} < 0.95")
            if tier == "tier-2" and oracle_sc.reward < 0.60:
                ok = False
                notes.append(f"Tier-2 reference oracle {oracle_sc.reward:.3f} < 0.60")
            if not (slight_sc.reward > moderate_sc.reward > heavy_sc.reward):
                ok = False
                notes.append(
                    f"Perturbation ladder non-monotonic: {slight_sc.reward:.3f} -> {moderate_sc.reward:.3f} -> {heavy_sc.reward:.3f}"
                )
            if oracle_sc.reward <= distractor_mean + 0.15:
                ok = False
                notes.append(
                    f"Oracle ({oracle_sc.reward:.3f}) not cleanly above distractor mean ({distractor_mean:.3f})"
                )
            if distractor_mean >= 0.45:
                ok = False
                notes.append(f"Distractor mean too high ({distractor_mean:.3f} >= 0.45)")
            if noise_sc.reward >= 0.25:
                ok = False
                notes.append(f"White noise baseline too high ({noise_sc.reward:.3f} >= 0.25)")
            if silence_sc.reward != 0.0:
                ok = False
                notes.append(f"Silence score non-zero ({silence_sc.reward})")

            if not ok:
                all_ok = False

            rows.append(
                TaskCalibrationRow(
                    task_id=tid,
                    tier=tier,
                    oracle_score=oracle_sc.reward,
                    slight_perturb_score=slight_sc.reward,
                    moderate_perturb_score=moderate_sc.reward,
                    heavy_perturb_score=heavy_sc.reward,
                    distractor_mean_score=distractor_mean,
                    white_noise_score=noise_sc.reward,
                    silence_score=silence_sc.reward,
                    oracle_submetrics=oracle_sc.to_harbor_reward_dict(),
                    monotonic_ok=ok,
                    notes=notes,
                )
            )

            # Save PCM24 oracle copy for report generation
            oracle_pcm = tmp_dir / f"report_oracle_{tid}.wav"
            write_wav_pcm24(oracle_pcm, oracle_audio, sr)
            report_entries.append(
                ComparisonEntry(
                    task_id=tid,
                    subtitle=f"{tier} | Oracle vs Target",
                    target_wav=ref_wav,
                    rendered_wav=oracle_pcm,
                    rewards=oracle_sc.to_harbor_reward_dict(),
                )
            )

        if report_out is not None:
            generate_html_report(
                entries=report_entries,
                output_html=report_out,
                title="Sound Design Bench — Oracle Calibration & Listening Report",
            )

        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(
                json.dumps([r.__dict__ for r in rows], indent=2) + "\n",
                encoding="utf-8",
            )

        return rows, all_ok
    finally:
        tmp_ctx.cleanup()
