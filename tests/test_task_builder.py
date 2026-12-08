"""Tests for Harbor schema_version 1.4 separate-verifier task compilation."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from sound_design_bench.tasks.builder import build_task
from sound_design_bench.tasks.schema import NetworkProfile

SEED_DIR = Path(__file__).resolve().parent.parent / "seed_tasks"


def test_build_task_produces_valid_harbor_14_separate_verifier_bundle(tmp_path: Path) -> None:
    task_out = build_task(
        SEED_DIR / "t1_01_fm_epiano_chord",
        tmp_path,
        network_profile=NetworkProfile.OFFLINE_VERIFIER,
    )

    assert (task_out / "task.toml").exists()
    assert (task_out / "instruction.md").exists()
    assert (task_out / "environment" / "Dockerfile").exists()
    assert (task_out / "environment" / "target.wav").exists()
    assert (task_out / "environment" / "submission.pd").exists()
    assert (task_out / "environment" / "pd_reference.md").exists()
    assert (task_out / "solution" / "solve.sh").exists()
    assert (task_out / "solution" / "oracle.pd").exists()
    assert (task_out / "tests" / "Dockerfile").exists()
    assert (task_out / "tests" / "test.sh").exists()
    assert (task_out / "tests" / "task_meta.json").exists()
    assert (task_out / "tests" / "reference" / "target.wav").exists()

    # Blind prompting: no spoiler title or hints in instruction.md
    instr = (task_out / "instruction.md").read_text(encoding="utf-8")
    assert "# Sound Design Task: t1_01_fm_epiano_chord" in instr
    assert "Rhodes" not in instr
    assert "### Hints" not in instr

    cfg = tomllib.loads((task_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg["schema_version"] == "1.4"
    assert "/workspace/submission.pd" in cfg["artifacts"]
    assert cfg["verifier"]["environment_mode"] == "separate"
    assert cfg["verifier"]["environment"]["network_mode"] == "no-network"
    assert cfg["environment"]["network_mode"] == "public"

    meta = json.loads((task_out / "tests" / "task_meta.json").read_text(encoding="utf-8"))
    assert meta["task_id"] == "t1_01_fm_epiano_chord"
    assert meta["sample_rate"] == 48_000
    assert meta["duration_sec"] == 3.5
    assert meta["target_source"] == "oracle"
    assert meta["has_oracle"] is True


def test_build_task_tier2_flac_omits_solution_and_preserves_provenance(tmp_path: Path) -> None:
    import soundfile as sf

    portable_out = build_task(
        SEED_DIR / "t2_01_steinway_piano",
        tmp_path / "portable",
        network_profile=NetworkProfile.PORTABLE,
    )
    # Oracle-less Tier 2 must NOT ship a solution/ directory
    assert not (portable_out / "solution").exists()
    assert (portable_out / "environment" / "target.wav").exists()
    assert (portable_out / "tests" / "reference" / "target.wav").exists()

    # Verify compiled PCM_24 WAV matches exact expected frame count and 48 kHz stereo
    info = sf.info(str(portable_out / "environment" / "target.wav"))
    assert info.samplerate == 48_000
    assert info.channels == 2
    assert info.subtype == "PCM_24"
    assert info.frames == int(round(3.5 * 48_000))

    # Blind instruction must not spoil the real-world source title/description
    instr = (portable_out / "instruction.md").read_text(encoding="utf-8")
    assert "# Sound Design Task: t2_01_steinway_piano" in instr
    assert "Steinway" not in instr
    assert "real-world audio recording" in instr

    meta = json.loads((portable_out / "tests" / "task_meta.json").read_text(encoding="utf-8"))
    assert meta["target_source"] == "file"
    assert meta["has_oracle"] is False
    assert meta["source"]["license"] == "CC0-1.0"

    cfg_p = tomllib.loads((portable_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg_p["environment"]["network_mode"] == "public"
    assert cfg_p["verifier"]["environment"]["network_mode"] == "public"

    strict_out = build_task(
        SEED_DIR / "t2_01_steinway_piano",
        tmp_path / "strict",
        network_profile=NetworkProfile.STRICT_OFFLINE,
    )
    cfg_s = tomllib.loads((strict_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg_s["environment"]["network_mode"] == "no-network"
    assert cfg_s["verifier"]["environment"]["network_mode"] == "no-network"


def test_report_collects_org_prefixed_harbor_trials(tmp_path: Path) -> None:
    from sound_design_bench.metrics.report import collect_harbor_job_entries

    tasks_dir = tmp_path / "tasks"
    build_task(SEED_DIR / "t1_01_fm_epiano_chord", tasks_dir)

    trial_dir = tmp_path / "jobs" / "demo" / "t1_01_fm_epiano_chord__abc123"
    verifier_dir = trial_dir / "verifier"
    verifier_dir.mkdir(parents=True)
    (trial_dir / "result.json").write_text(
        json.dumps(
            {
                "task_name": "sound-design-bench/t1-01-fm-epiano-chord",
                "agent_info": {"name": "terminus-2", "model_info": {"name": "openai/gpt-6.2-sol"}},
            }
        ),
        encoding="utf-8",
    )
    (verifier_dir / "reward.json").write_text(json.dumps({"reward": 0.85}), encoding="utf-8")

    entries = collect_harbor_job_entries(tmp_path / "jobs" / "demo", tasks_dir)
    assert len(entries) == 1
    assert entries[0].task_id == "t1_01_fm_epiano_chord"
    assert entries[0].rewards["reward"] == 0.85
