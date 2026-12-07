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
        SEED_DIR / "t1_01_subtractive_pluck",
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

    cfg = tomllib.loads((task_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg["schema_version"] == "1.4"
    assert "/workspace/submission.pd" in cfg["artifacts"]
    assert cfg["verifier"]["environment_mode"] == "separate"
    assert cfg["verifier"]["environment"]["network_mode"] == "no-network"
    assert cfg["environment"]["network_mode"] == "public"

    meta = json.loads((task_out / "tests" / "task_meta.json").read_text(encoding="utf-8"))
    assert meta["task_id"] == "t1_01_subtractive_pluck"
    assert meta["sample_rate"] == 48_000
    assert meta["duration_sec"] == 2.0


def test_build_task_portable_and_strict_offline_network_profiles(tmp_path: Path) -> None:
    portable_out = build_task(
        SEED_DIR / "t2_01_ocean_waves",
        tmp_path / "portable",
        network_profile=NetworkProfile.PORTABLE,
    )
    cfg_p = tomllib.loads((portable_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg_p["environment"]["network_mode"] == "public"
    assert cfg_p["verifier"]["environment"]["network_mode"] == "public"

    strict_out = build_task(
        SEED_DIR / "t2_01_ocean_waves",
        tmp_path / "strict",
        network_profile=NetworkProfile.STRICT_OFFLINE,
    )
    cfg_s = tomllib.loads((strict_out / "task.toml").read_text(encoding="utf-8"))
    assert cfg_s["environment"]["network_mode"] == "no-network"
    assert cfg_s["verifier"]["environment"]["network_mode"] == "no-network"


def test_report_collects_org_prefixed_harbor_trials(tmp_path: Path) -> None:
    from sound_design_bench.metrics.report import collect_harbor_job_entries

    tasks_dir = tmp_path / "tasks"
    build_task(SEED_DIR / "t1_01_subtractive_pluck", tasks_dir)

    trial_dir = tmp_path / "jobs" / "demo" / "t1_01_subtractive_pluck__abc123"
    verifier_dir = trial_dir / "verifier"
    verifier_dir.mkdir(parents=True)
    (trial_dir / "result.json").write_text(
        json.dumps(
            {
                "task_name": "sound-design-bench/t1-01-subtractive-pluck",
                "agent_info": {"name": "terminus-2", "model_info": {"name": "openai/gpt-6.2-sol"}},
            }
        ),
        encoding="utf-8",
    )
    (verifier_dir / "reward.json").write_text(json.dumps({"reward": 0.85}), encoding="utf-8")

    entries = collect_harbor_job_entries(tmp_path / "jobs" / "demo", tasks_dir)
    assert len(entries) == 1
    assert entries[0].task_id == "t1_01_subtractive_pluck"
    assert entries[0].rewards["reward"] == 0.85
