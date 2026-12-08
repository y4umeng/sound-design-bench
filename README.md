# Sound Design Bench

A reproducible, [Harbor](https://docs.harborframework.com)-compatible benchmark evaluating AI coding agents on **audio sound design and synthesis reverse engineering**.

Given a 48 kHz stereo target audio clip (`target.wav`, 1.5–4.0 s), the agent must build a valid **Pure Data (`pd-vanilla`)** patch (`/workspace/submission.pd`) that recreates the target sound using local DSP analysis tools and iterative offline rendering (`sdb-render`). Verification runs inside a **separate, air-gapped Harbor 1.4 verifier sandbox** (`environment_mode = "separate"`, `network_mode = "no-network"`) with static AST anti-cheat auditing, clean-room Pure Data batch rendering, and a calibrated 5-metric DSP composite scorer.

## Architecture

- **Engine Abstraction (`src/sound_design_bench/engines/`):** `EngineAdapter` ABC designed for multi-engine expansion (Vital, Cardinal, Surge XT, SuperCollider), with a complete **Pure Data (`pd-vanilla`)** v1 implementation:
  - Static `.pd` AST anti-cheat linter (bans file/OS/network/hardware I/O, externals, dynamic canvas patching via `\;`, driver tampering, path traversal, and PCM smuggling via size/object/`#A`-array/literal budgets).
  - Synchronous sample-accurate offline batch renderer (`pd -nogui -batch -noaudio -noprefs -nostdpath` + `tabwrite~`/`soundfiler`).
- **5-Metric DSP Evaluator (`src/sound_design_bench/metrics/`):**
  - `mrstft_sim` (`0.375`): Multi-Resolution STFT (FFT `[64..2048]`, Spectral Convergence + Log-Magnitude L1 across Left, Right, Mid, and Side channels)
  - `mel_sim` (`0.250`): 128-band Log-Mel spectrogram L1 similarity (20 Hz–20 kHz)
  - `env_sim` (`0.1875`): 10 ms hop RMS amplitude envelope correlation + log-RMS similarity
  - `spectral_traj_sim` (`0.125`): Spectral centroid, spectral flatness, and tonality-weighted F0 pitch trajectory
  - `loudness_sim` (`0.0625`): Integrated loudness (ITU-R BS.1770 LUFS / RMS dBFS fallback)
- **Two-Tier Seed Suite (`seed_tasks/` → compiled `tasks/`):**
  - **Tier 1 (In-Engine Pure Data):** `t1_01_subtractive_pluck` (Easy), `t1_02_fm_bell` (Easy), `t1_03_808_kick` (Medium), `t1_04_acid_bass_seq` (Hard)
  - **Tier 2 (Cross-Engine Physical/SciPy DSP + Creative Pd Reference):** `t2_01_ocean_waves` (Medium), `t2_02_doppler_siren` (Hard)

## Quick Start

### 1. Prerequisites

```bash
# Ubuntu / Debian
sudo apt-get update && sudo apt-get install -y puredata ffmpeg sox

# Python environment & Harbor CLI
uv sync --all-extras
uv tool install harbor
```

### 2. Build Base Docker Images

```bash
docker build -f docker/agent.Dockerfile -t sdb-puredata-agent:0.1.0 .
docker build -f docker/verifier.Dockerfile -t sdb-puredata-verifier:0.1.0 .
```

### 3. Run Harbor Evaluations

The compiled Harbor `schema_version = "1.4"` task bundles are committed under `tasks/` (using the `portable` network profile so Docker works across Linux VMs and macOS Docker Desktop while keeping verification isolated inside a separate verifier container):

```bash
# Static Harbor task lint across all compiled tasks
for d in tasks/*; do harbor lint "$d"; done

# Oracle reference check (verifies all tasks & Tier 1 ≈ 1.0)
harbor run -p tasks/ --agent oracle --n-concurrent 2

# No-op baseline check (verifies starter template scores 0.0)
harbor run -p tasks/ --agent nop --n-concurrent 2

# Evaluate a model via OpenRouter (host-side terminus-2 loop)
export OPENROUTER_API_KEY="sk-or-..."
harbor run -p tasks/ --agent terminus-2 --model openrouter/openai/gpt-6.2-sol --effort low --n-concurrent 2
```

For nftables-capable Linux hosts or cloud sandboxes (Modal, Daytona, E2B) that enforce container egress policies, rebuild tasks with `--network-profile offline-verifier`, `--network-profile strict-offline`, or `--network-profile allowlist`.

### 4. Rebuild Tasks, Calibrate Metrics & Generate Listening Reports

```bash
# Recompile tasks/ from seed_tasks/
uv run sdb-build-tasks --seed-dir seed_tasks --out-dir tasks

# Run perturbation-ladder calibration + generate oracle HTML listening report
uv run sdb-calibrate --tasks-dir tasks --seed-dir seed_tasks --report-out reports/calibration.html

# Generate self-contained HTML A/B audio & spectrogram dashboard from any Harbor job
uv run sdb-report jobs/<job_name> --tasks-dir tasks --output reports/eval_report.html
```

### 5. Run Unit Tests & Linter

```bash
uv run pytest
uv run ruff check src tests
```

## Baseline Results (v1 — 6 Tasks)

Verified via Harbor `0.28.0` separate-verifier sandboxes (`schema_version = "1.4"`, `terminus-2` over OpenRouter). Submitted `.pd` patches, browser-playable 48 kHz stereo 16-bit PCM `rendered.wav` files, `reward.json`, and a combined manifest are published under [`results/`](results/leaderboard.json).

| Task ID | Tier / Diff | Oracle | No-op | GPT-6.2 Sol (`low`) | GPT-6 Luna (`max`) | Gemini 4 Hydrogen (`low`, XML) | Claude Haiku 5.5 (`low`) |
|---------|-------------|-------:|------:|--------------------:|-------------------:|-------------------------------:|-------------------------:|
| `t1_01_subtractive_pluck` | T1 / Easy | 1.0000 | 0.0000 | 0.8508 | **0.8949** | 0.6214 | 0.8183 |
| `t1_02_fm_bell` | T1 / Easy | 1.0000 | 0.0000 | **0.9929** | 0.9396 | 0.8799 | 0.5639 |
| `t1_03_808_kick` | T1 / Med | 0.9999 | 0.0000 | **0.9690** | 0.9480 | 0.9394 | 0.8783 |
| `t1_04_acid_bass_seq` | T1 / Hard | 0.9998 | 0.0000 | **0.7018** | 0.4464 | 0.3022 | 0.2730 |
| `t2_01_ocean_waves` | T2 / Med | 0.6653 | 0.0000 | **0.7351** | 0.4896 | 0.4780 | 0.2024 |
| `t2_02_doppler_siren` | T2 / Hard | 0.7626 | 0.0000 | **0.8918** | 0.6802 | 0.5401 | 0.3916 |
| **Mean Reward** | — | **0.9046** | **0.0000** | **0.8569** | **0.7331** | **0.6268** | **0.5213** |
| **Total API Cost** | — | — | — | `$0.56` | `$0.12` | `$1.10` | `$0.07` |

> **Note on Gemini 4 Hydrogen:** With Harbor `terminus-2` over OpenRouter, pass `--ak parser_name=xml --ak temperature=1.0` (Gemini's native tool-call mode returns `MALFORMED_FUNCTION_CALL` under the default JSON prompt without declared tools).


## Results Website

A static, Pure Data–styled results site lives in [`site/`](site/) and is deployed to GitHub Pages by [`.github/workflows/pages.yml`](.github/workflows/pages.yml) on every push to `main` that touches `results/`, `site/`, `tasks/` or the builder. The landing page has an overview and the leaderboard. Each model page plays the target and rendered clips, compares waveforms and spectrograms, breaks down the five metrics, and runs the agent's `submission.pd` live in the browser through [libpd-wasm](https://github.com/hyrfilm/libpd-wasm). That in-browser render is sample-identical to the verifier's `rendered.wav`.

**Adding a run:** commit one folder per model + reasoning level:

```
results/<slug>/summary.json                 # model, provider, agent, reasoning_effort, mean_reward, total_cost_usd, tasks[...]
results/<slug>/<task_id>/submission.pd
results/<slug>/<task_id>/rendered.wav
results/<slug>/<task_id>/reward.json
```

Add an optional `"display_name"` to `summary.json` to override the generated pretty name.

**Local preview:**

```bash
python3 scripts/build_site.py --out _site      # stdlib only; copies site/ + audio, writes data/results.json
python3 -m http.server -d _site 8000
node --test site/tests/*.test.mjs              # Pd parser tests
```

One-time setup: in the repo settings, go to **Settings → Pages → Source** and choose **GitHub Actions**.
