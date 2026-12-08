"""Compile seed_tasks/ into Harbor schema_version 1.4 separate-verifier task bundles."""

from __future__ import annotations

import importlib.resources
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import tomli_w

from sound_design_bench.engines import get_engine
from sound_design_bench.metrics.audio_io import load_stereo_wav, peak_normalize, write_wav_pcm24
from sound_design_bench.tasks.schema import NetworkProfile, SeedTaskSpec, load_seed_spec

DEFAULT_AGENT_IMAGE = "sdb-puredata-agent:0.2.0"
DEFAULT_VERIFIER_IMAGE = "sdb-puredata-verifier:0.2.0"
DEFAULT_ALLOWLIST_HOSTS = ["openrouter.ai", "api.openai.com", "api.anthropic.com"]


def _asset_text(filename: str) -> str:
    return (
        importlib.resources.files("sound_design_bench.assets")
        .joinpath(filename)
        .read_text(encoding="utf-8")
    )


def _render_target_wav(spec: SeedTaskSpec, seed_task_dir: Path, out_wav: Path) -> None:
    """Materialize the ground-truth 24-bit 48 kHz stereo target.wav for a seed task."""
    expected_samples = round(spec.duration_sec * spec.sample_rate)

    if spec.target_source == "oracle":
        engine = get_engine(spec.engine)
        oracle_pd = seed_task_dir / "oracle.pd"
        if not oracle_pd.exists():
            raise FileNotFoundError(f"Missing oracle.pd for Tier 1 task '{spec.id}'")
        with tempfile.TemporaryDirectory(prefix=f"sdb_build_{spec.id}_") as tmp:
            sub_dir = Path(tmp)
            shutil.copy2(oracle_pd, sub_dir / "submission.pd")
            src_subpatches = seed_task_dir / "subpatches"
            if src_subpatches.is_dir():
                shutil.copytree(src_subpatches, sub_dir / "subpatches")
            raw_wav = sub_dir / "raw.wav"
            res = engine.render(
                submission_dir=sub_dir,
                output_wav=raw_wav,
                duration_sec=spec.duration_sec,
                sample_rate=spec.sample_rate,
                budget=spec.budget,
                subtype="FLOAT",
            )
            if not res.success:
                raise RuntimeError(f"Failed rendering oracle for {spec.id}: {res.error}\n{res.stderr}")
            audio, sr = load_stereo_wav(raw_wav, target_sr=spec.sample_rate)
            write_wav_pcm24(out_wav, audio, sample_rate=sr)
        return

    if spec.target_source == "generator":
        gen_script = seed_task_dir / "generate_target.py"
        if not gen_script.exists():
            raise FileNotFoundError(f"Missing generate_target.py for Tier 2 task '{spec.id}'")
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [
                sys.executable,
                str(gen_script.resolve()),
                "--output",
                str(out_wav.resolve()),
                "--duration",
                str(spec.duration_sec),
                "--sample-rate",
                str(spec.sample_rate),
            ],
            cwd=seed_task_dir.resolve(),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Generator failed for {spec.id} (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
            )
        # Re-read and enforce exact 24-bit 48 kHz stereo PCM format
        audio, sr = load_stereo_wav(out_wav, target_sr=spec.sample_rate)
        if audio.shape[0] != expected_samples:
            raise RuntimeError(
                f"Generator for {spec.id} produced {audio.shape[0]} samples, expected {expected_samples}"
            )
        write_wav_pcm24(out_wav, peak_normalize(audio, peak_dbfs=-1.5), sample_rate=sr)
        return

    if spec.target_source == "file":
        src = seed_task_dir / "target.flac"
        if not src.exists():
            src = seed_task_dir / "target.wav"
        if not src.exists():
            raise FileNotFoundError(
                f"Missing target.flac or target.wav for file-sourced task '{spec.id}'"
            )
        audio, sr = load_stereo_wav(src, target_sr=spec.sample_rate)
        if not np.all(np.isfinite(audio)):
            raise RuntimeError(f"Source audio for {spec.id} contains NaN or Inf values")
        peak = float(np.max(np.abs(audio)))
        if peak < 0.05:
            raise RuntimeError(f"Source audio for {spec.id} is nearly silent (peak={peak:.6f})")
        diff = abs(audio.shape[0] - expected_samples)
        if diff == 1:
            if audio.shape[0] > expected_samples:
                audio = audio[:expected_samples]
            else:
                audio = np.pad(audio, ((0, 1), (0, 0)))
        elif diff > 1:
            raise RuntimeError(
                f"Source audio for {spec.id} has {audio.shape[0]} samples, "
                f"expected {expected_samples} ({spec.duration_sec:.2f}s @ {spec.sample_rate} Hz)"
            )
        write_wav_pcm24(out_wav, audio, sample_rate=sr)
        return

    raise ValueError(f"Unknown target_source: {spec.target_source}")


def _build_task_toml(
    spec: SeedTaskSpec,
    *,
    network_profile: NetworkProfile,
    allowed_hosts: list[str] | None = None,
) -> str:
    env_cfg: dict[str, Any] = {
        "build_timeout_sec": 300.0,
        "os": "linux",
        "workdir": "/workspace",
        "cpus": 2,
        "memory_mb": 2048,
    }
    agent_cfg: dict[str, Any] = {
        "timeout_sec": float(spec.agent_timeout_sec),
    }

    if network_profile == NetworkProfile.STRICT_OFFLINE:
        env_cfg["network_mode"] = "no-network"
    elif network_profile == NetworkProfile.ALLOWLIST:
        env_cfg["network_mode"] = "public"
        agent_cfg["network_mode"] = "allowlist"
        agent_cfg["allowed_hosts"] = allowed_hosts or list(DEFAULT_ALLOWLIST_HOSTS)
    else:
        env_cfg["network_mode"] = "public"

    verifier_network_mode = (
        "public" if network_profile == NetworkProfile.PORTABLE else "no-network"
    )
    verifier_env_cfg: dict[str, Any] = {
        "build_timeout_sec": 300.0,
        "os": "linux",
        "workdir": "/workspace",
        "network_mode": verifier_network_mode,
        "cpus": 2,
        "memory_mb": 2048,
    }

    doc: dict[str, Any] = {
        "schema_version": "1.4",
        "artifacts": ["/workspace/submission.pd", "/workspace/subpatches"],
        "task": {
            "name": f"sound-design-bench/{spec.harbor_slug}",
            "authors": [{"name": "Sound Design Bench"}],
            "description": spec.description,
            "keywords": sorted(set(["audio", "sound-design", spec.engine, spec.tier, *spec.tags])),
        },
        "metadata": {
            "category": "sound-design",
            "difficulty": spec.difficulty,
            "tier": spec.tier,
            "engine": spec.engine,
            "duration_sec": float(spec.duration_sec),
            "sample_rate": int(spec.sample_rate),
            "tags": sorted(set(["audio", "sound-design", spec.engine, spec.tier, *spec.tags])),
        },
        "agent": agent_cfg,
        "environment": env_cfg,
        "verifier": {
            "timeout_sec": float(spec.verifier_timeout_sec),
            "environment_mode": "separate",
            "environment": verifier_env_cfg,
        },
    }
    return tomli_w.dumps(doc)


def _build_instruction_md(spec: SeedTaskSpec) -> str:
    if spec.tier == "tier-1":
        tier_note = (
            "This target clip was synthesized natively in Pure Data (`pd-vanilla`), "
            "so a procedural patch can match it closely."
        )
    elif spec.target_source == "file":
        tier_note = (
            "This target clip is an external real-world audio recording (no Pure Data "
            "ground-truth patch exists). Recreate its acoustic character, spectral balance, "
            "temporal evolution, and stereo image as faithfully as possible using Pure Data "
            "(`pd-vanilla`) synthesis."
        )
    else:
        tier_note = (
            "This target clip is an external/physical DSP sound source. Recreate its acoustic "
            "character, spectral balance, temporal envelope, and stereo motion as faithfully "
            "as possible using Pure Data (`pd-vanilla`) synthesis."
        )

    heading = spec.id if spec.blind_instruction else spec.title
    hints_block = ""
    if not spec.blind_instruction and spec.hints:
        bullet_lines = "\n".join(f"- {h}" for h in spec.hints)
        hints_block = f"\n## Acoustic Analysis Hints\n\n{bullet_lines}\n"

    b = spec.budget
    return f"""# Sound Design Task: {heading}

## Objective

Reverse-engineer and recreate the target audio clip at `/workspace/target.wav` by building a **Pure Data (`pd-vanilla`)** synthesizer/DSP patch at `/workspace/submission.pd`.

- **Target file:** `/workspace/target.wav`
- **Duration:** `{spec.duration_sec:.2f}` seconds
- **Format:** `{spec.sample_rate}` Hz, stereo (2 channels)
- **Tier / Difficulty:** `{spec.tier}` / `{spec.difficulty}`
- **Background:** {tier_note}

## Submission Interface Contract

Your patch at `/workspace/submission.pd` (plus optional reusable `.pd` abstractions in `/workspace/subpatches/`) will be loaded as an abstraction `[submission]` inside a clean-room offline Pure Data harness:

1. Expose **1 control `[inlet]`** on the top-level canvas — the harness sends a single `bang` at `t = 0` immediately after DSP starts.
2. Expose **2 audio `[outlet~]` objects** on the top-level canvas — Left (outlet 0) and Right (outlet 1).
3. Do **not** use `[dac~]` or `[adc~]`. Keep peak amplitude safely under `1.0` (avoid clipping/NaN).

A valid silent stereo starter patch is already at `/workspace/submission.pd`, and a concise offline Pd-vanilla reference is at `/workspace/docs/pd_reference.md`.

## Local Analysis & Iterative Rendering Tools

You have Python (`numpy`, `scipy`, `soundfile`, `librosa`, `matplotlib`, `pyloudnorm`) and `sdb-render` pre-installed in `/workspace`:

```bash
# Validate against anti-cheat rules and render /workspace/submission.pd offline
sdb-render /workspace --output /workspace/preview.wav --duration {spec.duration_sec:.2f}
```

Use Python to analyze `/workspace/target.wav` (waveform, amplitude envelope, STFT/Mel spectrogram, fundamental pitch contour, stereo L/R & Mid/Side balance, integrated loudness) and iteratively compare `/workspace/preview.wav` against `/workspace/target.wav`.

## Evaluation & Anti-Cheat Rules

Verification runs in a **separate air-gapped container** without `/workspace/target.wav` in `/workspace`. Your `/workspace/submission.pd` is statically audited, re-rendered from scratch, and scored (0.0 to 1.0) on a composite of **Multi-Resolution STFT (L/R/Mid/Side)**, **Log-Mel spectrogram**, **amplitude envelope**, **spectral/pitch trajectory**, and **integrated loudness**.

- **Banned objects:** All file/disk/OS/network/external/hardware I/O (`readsf~`, `writesf~`, `soundfiler`, `text`, `textfile`, `qlist`, `file`, `shell`, `system`, `netsend`, `netreceive`, `declare`, `import`, `namecanvas`, `pdcontrol`, `adc~`, `dac~`, externals).
- **No dynamic patching or path references:** No `\\; pd ...` dynamic creation messages, no `/`, `..`, or `.wav` tokens.
- **Complexity caps:** ≤ `{b.max_total_bytes}` bytes total, ≤ `{b.max_objects}` objects, ≤ `{b.max_array_floats}` inline `#A` array floats, ≤ `{b.max_numeric_literals}` numeric literals, ≤ `{b.max_subpatch_files}` files in `/workspace/subpatches/`.
{hints_block}"""


def build_task(
    seed_task_dir: Path,
    out_dir: Path,
    *,
    agent_image: str = DEFAULT_AGENT_IMAGE,
    verifier_image: str = DEFAULT_VERIFIER_IMAGE,
    network_profile: NetworkProfile = NetworkProfile.PORTABLE,
    allowed_hosts: list[str] | None = None,
) -> Path:
    """Compile a single seed_tasks/<id> directory into a Harbor 1.4 task bundle."""
    spec = load_seed_spec(seed_task_dir / "spec.toml")
    task_out = out_dir / spec.id

    if task_out.exists():
        shutil.rmtree(task_out)

    env_dir = task_out / "environment"
    tests_dir = task_out / "tests"
    ref_dir = tests_dir / "reference"
    for d in (env_dir, tests_dir, ref_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Materialize ground-truth target.wav once, then copy to both environment/ and tests/reference/
    ref_wav = ref_dir / "target.wav"
    _render_target_wav(spec, seed_task_dir, ref_wav)
    shutil.copy2(ref_wav, env_dir / "target.wav")

    # 2. Populate environment/ (agent container build context)
    (env_dir / "submission.pd").write_text(_asset_text("pd_starter_template.pd"), encoding="utf-8")
    (env_dir / "pd_reference.md").write_text(_asset_text("pd_reference.md"), encoding="utf-8")
    (env_dir / "Dockerfile").write_text(
        f"FROM {agent_image}\n"
        "WORKDIR /workspace\n"
        "COPY target.wav /workspace/target.wav\n"
        "COPY submission.pd /workspace/submission.pd\n"
        "COPY pd_reference.md /workspace/docs/pd_reference.md\n"
        "RUN mkdir -p /workspace/subpatches\n",
        encoding="utf-8",
    )

    # 3. Populate solution/ when oracle.pd exists (required for Tier 1; omitted for oracle-less Tier 2)
    oracle_pd = seed_task_dir / "oracle.pd"
    has_oracle = oracle_pd.exists()
    if spec.target_source == "oracle" and not has_oracle:
        raise FileNotFoundError(f"Missing oracle.pd in {seed_task_dir}")

    if has_oracle:
        sol_dir = task_out / "solution"
        sol_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(oracle_pd, sol_dir / "oracle.pd")
        src_subpatches = seed_task_dir / "subpatches"
        copy_subpatches_cmd = ""
        if src_subpatches.is_dir():
            shutil.copytree(src_subpatches, sol_dir / "subpatches")
            copy_subpatches_cmd = 'cp -r "${SCRIPT_DIR}/subpatches/." /workspace/subpatches/\n'

        solve_sh = sol_dir / "solve.sh"
        solve_sh.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'cp "${SCRIPT_DIR}/oracle.pd" /workspace/submission.pd\n'
            f"{copy_subpatches_cmd}",
            encoding="utf-8",
        )
        solve_sh.chmod(0o755)

    # 4. Populate tests/ (dedicated Harbor 1.4 separate verifier container build context)
    task_meta: dict[str, Any] = {
        "task_id": spec.id,
        "engine": spec.engine,
        "tier": spec.tier,
        "difficulty": spec.difficulty,
        "duration_sec": spec.duration_sec,
        "sample_rate": spec.sample_rate,
        "target_source": spec.target_source,
        "has_oracle": has_oracle,
        "budget": spec.budget.model_dump(),
    }
    if spec.source is not None:
        task_meta["source"] = spec.source.model_dump()
    (tests_dir / "task_meta.json").write_text(
        json.dumps(task_meta, indent=2) + "\n", encoding="utf-8"
    )
    test_sh = tests_dir / "test.sh"
    test_sh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "mkdir -p /logs/verifier\n"
        "/opt/sdb-verifier/bin/sdb-verify \\\n"
        "  --submission-dir /workspace \\\n"
        "  --reference /tests/reference/target.wav \\\n"
        "  --output-dir /logs/verifier \\\n"
        "  --task-meta /tests/task_meta.json\n",
        encoding="utf-8",
    )
    test_sh.chmod(0o755)

    (tests_dir / "Dockerfile").write_text(
        f"FROM {verifier_image}\n"
        "WORKDIR /workspace\n"
        "COPY . /tests/\n"
        "RUN chmod +x /tests/test.sh\n",
        encoding="utf-8",
    )

    # 5. Write instruction.md and task.toml
    (task_out / "instruction.md").write_text(_build_instruction_md(spec), encoding="utf-8")
    (task_out / "task.toml").write_text(
        _build_task_toml(
            spec,
            network_profile=network_profile,
            allowed_hosts=allowed_hosts,
        ),
        encoding="utf-8",
    )

    return task_out


def build_all_tasks(
    seed_dir: Path,
    out_dir: Path,
    *,
    agent_image: str = DEFAULT_AGENT_IMAGE,
    verifier_image: str = DEFAULT_VERIFIER_IMAGE,
    network_profile: NetworkProfile = NetworkProfile.PORTABLE,
    allowed_hosts: list[str] | None = None,
    clean: bool = False,
) -> list[Path]:
    """Compile every seed task directory containing spec.toml under seed_dir."""
    seed_dirs = sorted([p for p in seed_dir.iterdir() if p.is_dir() and (p / "spec.toml").exists()])
    if not seed_dirs:
        raise FileNotFoundError(f"No seed tasks with spec.toml found under {seed_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)
    if clean:
        valid_names = {p.name for p in seed_dirs}
        for existing in list(out_dir.iterdir()):
            if existing.is_dir() and existing.name not in valid_names:
                shutil.rmtree(existing)

    built: list[Path] = []
    for sdir in seed_dirs:
        built.append(
            build_task(
                sdir,
                out_dir,
                agent_image=agent_image,
                verifier_image=verifier_image,
                network_profile=network_profile,
                allowed_hosts=allowed_hosts,
            )
        )
    return built
