"""Composite scorer producing Harbor-compliant reward.json and rich diagnostics."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sound_design_bench.engines import get_engine
from sound_design_bench.engines.base import PatchBudget
from sound_design_bench.metrics.audio_io import TARGET_SAMPLE_RATE, load_stereo_wav
from sound_design_bench.metrics.dsp import DSPMetrics, compute_dsp_metrics

# Exact renormalized 5-metric DSP weights (sum == 1.0)
DEFAULT_WEIGHTS: dict[str, float] = {
    "mrstft_sim": 0.375,
    "mel_sim": 0.250,
    "env_sim": 0.1875,
    "spectral_traj_sim": 0.125,
    "loudness_sim": 0.0625,
}


class CompositeScore(BaseModel):
    """Combined benchmark reward, sub-metrics, and submission telemetry."""

    reward: float
    mrstft_sim: float
    mel_sim: float
    env_sim: float
    spectral_traj_sim: float
    loudness_sim: float
    valid_patch: int  # 1 or 0 (strict numeric for Harbor reward.json)
    patch_bytes: int = 0
    patch_objects: int = 0
    patch_array_floats: int = 0
    details: dict[str, Any] = Field(default_factory=dict)

    def to_harbor_reward_dict(self) -> dict[str, float | int]:
        """Return strictly flat finite numeric mapping required by Harbor TrialResult."""
        return {
            "reward": round(float(self.reward), 6),
            "mrstft_sim": round(float(self.mrstft_sim), 6),
            "mel_sim": round(float(self.mel_sim), 6),
            "env_sim": round(float(self.env_sim), 6),
            "spectral_traj_sim": round(float(self.spectral_traj_sim), 6),
            "loudness_sim": round(float(self.loudness_sim), 6),
            "valid_patch": int(self.valid_patch),
            "patch_bytes": int(self.patch_bytes),
            "patch_objects": int(self.patch_objects),
            "patch_array_floats": int(self.patch_array_floats),
        }


def combine_dsp_metrics(
    metrics: DSPMetrics,
    *,
    weights: dict[str, float] | None = None,
    valid_patch: int = 1,
    patch_stats: dict[str, int] | None = None,
    extra_details: dict[str, Any] | None = None,
) -> CompositeScore:
    """Compute weighted composite reward from DSPMetrics."""
    w = weights or DEFAULT_WEIGHTS
    total_w = sum(w.values())
    raw = (
        w["mrstft_sim"] * metrics.mrstft_sim
        + w["mel_sim"] * metrics.mel_sim
        + w["env_sim"] * metrics.env_sim
        + w["spectral_traj_sim"] * metrics.spectral_traj_sim
        + w["loudness_sim"] * metrics.loudness_sim
    )
    reward = float(raw / total_w) if total_w > 0 else 0.0
    stats = patch_stats or {}
    details: dict[str, Any] = {
        "dsp": metrics.model_dump(),
        "weights": w,
        "patch_stats": stats,
    }
    if extra_details:
        details.update(extra_details)

    return CompositeScore(
        reward=reward,
        mrstft_sim=metrics.mrstft_sim,
        mel_sim=metrics.mel_sim,
        env_sim=metrics.env_sim,
        spectral_traj_sim=metrics.spectral_traj_sim,
        loudness_sim=metrics.loudness_sim,
        valid_patch=valid_patch,
        patch_bytes=stats.get("bytes", 0),
        patch_objects=stats.get("object_count", 0),
        patch_array_floats=stats.get("array_floats", 0),
        details=details,
    )


def score_audio_files(
    target_wav: Path,
    rendered_wav: Path,
    *,
    sample_rate: int = TARGET_SAMPLE_RATE,
    weights: dict[str, float] | None = None,
) -> CompositeScore:
    """Score two WAV files directly on disk."""
    target, sr = load_stereo_wav(target_wav, target_sr=sample_rate)
    rendered, _ = load_stereo_wav(rendered_wav, target_sr=sample_rate)
    metrics = compute_dsp_metrics(target, rendered, sample_rate=sr)
    return combine_dsp_metrics(metrics, weights=weights)


def score_submission(
    submission_dir: Path,
    reference_wav: Path,
    output_dir: Path,
    *,
    engine_name: str = "puredata",
    duration_sec: float | None = None,
    sample_rate: int = TARGET_SAMPLE_RATE,
    budget: PatchBudget | None = None,
    timeout_sec: float = 30.0,
) -> CompositeScore:
    """Full clean-room verification pipeline: validate -> render -> score -> persist logs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    engine = get_engine(engine_name)
    budget = budget or PatchBudget()

    target_audio, sr = load_stereo_wav(reference_wav, target_sr=sample_rate)
    eff_duration = duration_sec if duration_sec is not None else (target_audio.shape[0] / sr)

    validation = engine.validate_submission(submission_dir, budget=budget)
    rendered_wav_path = output_dir / "rendered.wav"

    # Preserve submitted patch for inspection / auditing when present
    src_patch = submission_dir / engine.submission_filename
    if src_patch.exists() and src_patch.is_file() and not src_patch.is_symlink():
        shutil.copy2(src_patch, output_dir / engine.submission_filename)

    if not validation.valid:
        score = CompositeScore(
            reward=0.0,
            mrstft_sim=0.0,
            mel_sim=0.0,
            env_sim=0.0,
            spectral_traj_sim=0.0,
            loudness_sim=0.0,
            valid_patch=0,
            patch_bytes=validation.stats.get("bytes", 0),
            patch_objects=validation.stats.get("object_count", 0),
            patch_array_floats=validation.stats.get("array_floats", 0),
            details={
                "status": "validation_failed",
                "validation_errors": validation.errors,
                "validation_warnings": validation.warnings,
                "patch_stats": validation.stats,
            },
        )
        _write_verifier_outputs(output_dir, score)
        return score

    render_res = engine.render(
        submission_dir=submission_dir,
        output_wav=rendered_wav_path,
        duration_sec=eff_duration,
        sample_rate=sr,
        timeout_sec=timeout_sec,
        budget=budget,
    )

    if not render_res.success:
        score = CompositeScore(
            reward=0.0,
            mrstft_sim=0.0,
            mel_sim=0.0,
            env_sim=0.0,
            spectral_traj_sim=0.0,
            loudness_sim=0.0,
            valid_patch=0,
            patch_bytes=validation.stats.get("bytes", 0),
            patch_objects=validation.stats.get("object_count", 0),
            patch_array_floats=validation.stats.get("array_floats", 0),
            details={
                "status": "render_failed",
                "render_error": render_res.error,
                "render_stdout": render_res.stdout,
                "render_stderr": render_res.stderr,
                "elapsed_sec": render_res.elapsed_sec,
                "validation_warnings": validation.warnings,
                "patch_stats": validation.stats,
            },
        )
        _write_verifier_outputs(output_dir, score)
        return score

    rendered_audio, _ = load_stereo_wav(rendered_wav_path, target_sr=sr)
    dsp = compute_dsp_metrics(target_audio, rendered_audio, sample_rate=sr)
    score = combine_dsp_metrics(
        dsp,
        valid_patch=1,
        patch_stats=validation.stats,
        extra_details={
            "status": "ok",
            "render_elapsed_sec": render_res.elapsed_sec,
            "render_stderr": render_res.stderr,
            "validation_warnings": validation.warnings,
        },
    )
    _write_verifier_outputs(output_dir, score)
    return score


def _write_verifier_outputs(output_dir: Path, score: CompositeScore) -> None:
    reward_path = output_dir / "reward.json"
    details_path = output_dir / "verifier_details.json"
    reward_path.write_text(
        json.dumps(score.to_harbor_reward_dict(), indent=2) + "\n",
        encoding="utf-8",
    )
    details_path.write_text(
        json.dumps(
            {
                "rewards": score.to_harbor_reward_dict(),
                "details": score.details,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
