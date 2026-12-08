"""Perturbation-ladder metric calibration suite across all benchmark tasks."""

from __future__ import annotations

import json
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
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
    oracle_score: float | None
    slight_perturb_score: float
    moderate_perturb_score: float
    heavy_perturb_score: float
    distractor_mean_score: float
    white_noise_score: float
    silence_score: float
    oracle_submetrics: dict[str, float] | None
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


def _select_distractor_ids(
    tid: str,
    task_ids: list[str],
    tiers: dict[str, str],
    max_distractors: int,
    seed: int,
) -> list[str]:
    """Pick all other tasks or a deterministic tier-stratified subset of distractors."""
    others = [o for o in task_ids if o != tid]
    if max_distractors <= 0 or len(others) <= max_distractors:
        return others

    rng = np.random.default_rng(seed)
    t1_others = [o for o in others if tiers.get(o) == "tier-1"]
    t2_others = [o for o in others if tiers.get(o) != "tier-1"]

    picked: list[str] = []
    if t1_others and t2_others:
        half = max_distractors // 2
        n1 = min(len(t1_others), half)
        n2 = min(len(t2_others), max_distractors - n1)
        picked.extend(rng.choice(t1_others, size=n1, replace=False).tolist())
        picked.extend(rng.choice(t2_others, size=n2, replace=False).tolist())
        remaining = [o for o in others if o not in set(picked)]
        if len(picked) < max_distractors and remaining:
            extra = min(len(remaining), max_distractors - len(picked))
            picked.extend(rng.choice(remaining, size=extra, replace=False).tolist())
    else:
        picked = rng.choice(others, size=max_distractors, replace=False).tolist()
    return sorted(picked)


def _calibrate_single_task(args: tuple) -> tuple[TaskCalibrationRow, Path | None, str, dict[str, float]]:
    """Worker evaluating one task's oracle (if present) and perturbation ladder."""
    (
        tid,
        tier,
        ref_wav,
        oracle_wav,
        distractor_wavs,
        report_wav_dir,
        seed,
    ) = args

    target_audio, sr = load_stereo_wav(ref_wav)

    oracle_sc: CompositeScore | None = None
    oracle_audio: np.ndarray | None = None
    if oracle_wav is not None:
        oracle_audio, _ = load_stereo_wav(oracle_wav, target_sr=sr)
        oracle_sc = _score_arrays(target_audio, oracle_audio, sr)

    # Controlled perturbations applied to target (measures metric sensitivity cleanly)
    slight = _lowpass_filter(_pitch_shift_resample(target_audio, 1.03), 7500.0, sr)
    moderate = _lowpass_filter(_pitch_shift_resample(target_audio, 1.18), 2400.0, sr) * 0.65
    heavy = _lowpass_filter(_pitch_shift_resample(target_audio, 1.55), 800.0, sr) * 0.25

    slight_sc = _score_arrays(target_audio, slight, sr)
    moderate_sc = _score_arrays(target_audio, moderate, sr)
    heavy_sc = _score_arrays(target_audio, heavy, sr)

    # Cross-task distractors (other tasks' target.wav scored against this target)
    distractor_scores: list[float] = []
    for d_wav in distractor_wavs:
        other_audio, _ = load_stereo_wav(d_wav, target_sr=sr)
        distractor_scores.append(_score_arrays(target_audio, other_audio, sr).reward)
    distractor_mean = float(np.mean(distractor_scores)) if distractor_scores else 0.0

    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 0.15, size=target_audio.shape)
    noise_sc = _score_arrays(target_audio, noise, sr)
    silence_sc = _score_arrays(target_audio, np.zeros_like(target_audio), sr)

    notes: list[str] = []
    ok = True

    if oracle_sc is not None:
        if tier == "tier-1" and oracle_sc.reward < 0.95:
            ok = False
            notes.append(f"Tier-1 oracle {oracle_sc.reward:.3f} < 0.95")
        if tier == "tier-2" and oracle_sc.reward < 0.60:
            ok = False
            notes.append(f"Tier-2 reference oracle {oracle_sc.reward:.3f} < 0.60")
        if oracle_sc.reward <= distractor_mean + 0.15:
            ok = False
            notes.append(
                f"Oracle ({oracle_sc.reward:.3f}) not cleanly above distractor mean ({distractor_mean:.3f})"
            )
    else:
        self_sc = _score_arrays(target_audio, target_audio, sr)
        if self_sc.reward < 0.999:
            ok = False
            notes.append(f"Target self-score {self_sc.reward:.4f} < 0.999")

    if not (slight_sc.reward > moderate_sc.reward > heavy_sc.reward):
        ok = False
        notes.append(
            f"Perturbation ladder non-monotonic: {slight_sc.reward:.3f} -> {moderate_sc.reward:.3f} -> {heavy_sc.reward:.3f}"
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

    row = TaskCalibrationRow(
        task_id=tid,
        tier=tier,
        oracle_score=(oracle_sc.reward if oracle_sc is not None else None),
        slight_perturb_score=slight_sc.reward,
        moderate_perturb_score=moderate_sc.reward,
        heavy_perturb_score=heavy_sc.reward,
        distractor_mean_score=distractor_mean,
        white_noise_score=noise_sc.reward,
        silence_score=silence_sc.reward,
        oracle_submetrics=(oracle_sc.to_harbor_reward_dict() if oracle_sc is not None else None),
        monotonic_ok=ok,
        notes=notes,
    )

    report_wav: Path | None = None
    report_subtitle = ""
    report_rewards: dict[str, float] = {}
    if report_wav_dir is not None:
        report_wav = report_wav_dir / f"report_cmp_{tid}.wav"
        if oracle_audio is not None and oracle_sc is not None:
            write_wav_pcm24(report_wav, oracle_audio, sr)
            report_subtitle = f"{tier} | Oracle vs Target"
            report_rewards = oracle_sc.to_harbor_reward_dict()
        else:
            write_wav_pcm24(report_wav, slight, sr)
            report_subtitle = f"{tier} | Slight Perturbation vs Target (no Pd oracle)"
            report_rewards = slight_sc.to_harbor_reward_dict()

    return row, report_wav, report_subtitle, report_rewards


def run_calibration(
    tasks_dir: Path,
    seed_dir: Path,
    *,
    report_out: Path | None = None,
    json_out: Path | None = None,
    max_distractors: int = 12,
    workers: int = 4,
) -> tuple[list[TaskCalibrationRow], bool]:
    """Run full perturbation ladder calibration across all tasks in tasks_dir."""
    from sound_design_bench.metrics.report import ComparisonEntry, generate_html_report
    from sound_design_bench.tasks.schema import load_seed_spec

    task_dirs = sorted([p for p in tasks_dir.iterdir() if p.is_dir() and (p / "task.toml").exists()])
    if not task_dirs:
        raise FileNotFoundError(f"No compiled tasks found in {tasks_dir}")

    engine = get_engine("puredata")

    ref_wavs: dict[str, Path] = {}
    oracle_wavs: dict[str, Path | None] = {}
    tiers: dict[str, str] = {}

    tmp_ctx = tempfile.TemporaryDirectory(prefix="sdb_calibrate_")
    tmp_dir = Path(tmp_ctx.name)

    try:
        for tdir in task_dirs:
            tid = tdir.name
            ref_wav = tdir / "tests" / "reference" / "target.wav"
            ref_wavs[tid] = ref_wav

            seed_task_dir = seed_dir / tid
            spec = load_seed_spec(seed_task_dir / "spec.toml")
            tiers[tid] = spec.tier

            oracle_pd = seed_task_dir / "oracle.pd"
            if oracle_pd.exists():
                sub_dir = tmp_dir / f"sub_{tid}"
                sub_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(oracle_pd, sub_dir / "submission.pd")
                src_subpatches = seed_task_dir / "subpatches"
                if src_subpatches.is_dir():
                    shutil.copytree(src_subpatches, sub_dir / "subpatches")
                oracle_wav = tmp_dir / f"oracle_{tid}.wav"
                res = engine.render(
                    submission_dir=sub_dir,
                    output_wav=oracle_wav,
                    duration_sec=spec.duration_sec,
                    sample_rate=spec.sample_rate,
                    budget=spec.budget,
                )
                if not res.success:
                    raise RuntimeError(f"Oracle failed to render for {tid}: {res.error}")
                oracle_wavs[tid] = oracle_wav
            else:
                oracle_wavs[tid] = None

        task_ids = list(ref_wavs.keys())
        report_wav_dir = (tmp_dir / "report_wavs") if report_out is not None else None
        if report_wav_dir is not None:
            report_wav_dir.mkdir(parents=True, exist_ok=True)

        work_items = []
        for idx, tid in enumerate(task_ids):
            d_ids = _select_distractor_ids(
                tid=tid,
                task_ids=task_ids,
                tiers=tiers,
                max_distractors=max_distractors,
                seed=1000 + idx,
            )
            work_items.append(
                (
                    tid,
                    tiers[tid],
                    ref_wavs[tid],
                    oracle_wavs[tid],
                    [ref_wavs[o] for o in d_ids],
                    report_wav_dir,
                    42 + idx,
                )
            )

        if workers > 1 and len(work_items) > 1:
            with ProcessPoolExecutor(max_workers=min(workers, len(work_items))) as ex:
                results = list(ex.map(_calibrate_single_task, work_items))
        else:
            results = [_calibrate_single_task(item) for item in work_items]

        rows: list[TaskCalibrationRow] = []
        report_entries: list[ComparisonEntry] = []
        all_ok = True

        for row, r_wav, r_subtitle, r_rewards in results:
            if not row.monotonic_ok:
                all_ok = False
            rows.append(row)
            if r_wav is not None:
                report_entries.append(
                    ComparisonEntry(
                        task_id=row.task_id,
                        subtitle=r_subtitle,
                        target_wav=ref_wavs[row.task_id],
                        rendered_wav=r_wav,
                        rewards=r_rewards,
                    )
                )

        if report_out is not None:
            generate_html_report(
                entries=report_entries,
                output_html=report_out,
                title="Sound Design Bench v2 — Calibration & Listening Report",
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
