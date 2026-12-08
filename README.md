# Sound Design Bench

A reproducible, [Harbor](https://docs.harborframework.com)-compatible benchmark evaluating AI coding agents on **audio sound design and synthesis reverse engineering**.

Given a 48 kHz stereo target audio clip (`target.wav`, 2.2–4.0 s) with **blind instructions** (no spoiler title, synthesis description, or hints), the agent must build a valid **Pure Data (`pd-vanilla`)** patch (`/workspace/submission.pd`) that recreates the target sound from scratch using local DSP analysis tools and iterative offline rendering (`sdb-render`). Verification runs inside a **separate, air-gapped Harbor 1.4 verifier sandbox** (`environment_mode = "separate"`, `network_mode = "no-network"`) with static AST anti-cheat auditing, clean-room Pure Data batch rendering, and a calibrated 5-metric DSP composite scorer.

## Architecture

- **Engine Abstraction (`src/sound_design_bench/engines/`):** `EngineAdapter` ABC designed for multi-engine expansion (Vital, Cardinal, Surge XT, SuperCollider), with a complete **Pure Data (`pd-vanilla`)** implementation:
  - Static `.pd` AST anti-cheat linter (bans file/OS/network/hardware I/O, externals, dynamic canvas patching via `\;`, driver tampering, path traversal, and PCM smuggling via strict `#A`-array float caps (`512`) alongside structural budgets of `128 KB`, `400` objects, `2,048` numeric literals, and `12` subpatches).
  - Synchronous sample-accurate offline batch renderer (`pd -nogui -batch -noaudio -noprefs -nostdpath` + `tabwrite~`/`soundfiler`).
- **5-Metric DSP Evaluator (`src/sound_design_bench/metrics/`):**
  - `mrstft_sim` (`0.375`): Multi-Resolution STFT (FFT `[64..2048]`, Spectral Convergence + Log-Magnitude L1 across Left, Right, Mid, and Side channels)
  - `mel_sim` (`0.250`): 128-band Log-Mel spectrogram L1 similarity (20 Hz–20 kHz)
  - `env_sim` (`0.1875`): 10 ms hop RMS amplitude envelope correlation + log-RMS similarity
  - `spectral_traj_sim` (`0.125`): Spectral centroid, spectral flatness, and tonality-weighted F0 pitch trajectory
  - `loudness_sim` (`0.0625`): Integrated loudness (ITU-R BS.1770 LUFS / RMS dBFS fallback)
- **50-Task Two-Tier Benchmark Suite (v2, `seed_tasks/` → compiled `tasks/`):**
  - **Tier 1 — 25 In-Engine Pure Data Synthesis Tasks (`t1_01_*`–`t1_25_*`):** Deterministic, multi-layer `pd-vanilla` patches spanning FM/PM synthesis, polyphonic analog/wavefolding/hard-sync, Karplus-Strong & modal/waveguide physical modeling, drum & acid grooves, formant choirs, rotary organs, Shepard-Risset illusions, shimmer reverbs, barberpole phasers, and sci-fi/clockwork sound design (`oracle.pd` ground truth achieves `≈ 1.000`).
  - **Tier 2 — 25 Free-Use Real-World Audio Recordings (`t2_01_*`–`t2_25_*`):** Genuine **CC0 1.0 Universal / Public Domain** recordings (no Pure Data ground truth, no `oracle.pd` or `solution/` directory) spanning acoustic instruments, orchestral percussion & idiophones, bowed metal & physical foley, nature & bioacoustics, and machines/guitar/cinematic SFX. Full per-clip provenance is documented in [`ATTRIBUTION.md`](ATTRIBUTION.md) and reproducibly curated via `scripts/curate_t2_audio.py` from `seed_tasks/t2_sources.json`.

## Quick Start

### 1. Prerequisites

```bash
# Ubuntu / Debian
sudo apt-get update && sudo apt-get install -y puredata ffmpeg sox libsndfile1

# Python environment & Harbor CLI
uv sync --all-extras
uv tool install harbor
```

### 2. Build Base Docker Images

```bash
docker build -f docker/agent.Dockerfile -t sdb-puredata-agent:0.2.0 .
docker build -f docker/verifier.Dockerfile -t sdb-puredata-verifier:0.2.0 .
```

### 3. Run Harbor Evaluations

The compiled Harbor `schema_version = "1.4"` task bundles are committed under `tasks/` (using the `portable` network profile so Docker works across Linux VMs and macOS Docker Desktop while keeping verification isolated inside a separate verifier container):

```bash
# Static Harbor task lint across all 50 compiled tasks
for d in tasks/*; do harbor lint "$d"; done

# Oracle reference check on all 25 Tier 1 tasks (verifies Tier 1 ≈ 1.0; Tier 2 has no oracle)
harbor run -c harbor_configs/oracle_t1.yaml

# No-op baseline check (verifies starter template scores 0.0 across Tier 1 & Tier 2)
harbor run -p tasks/ --agent nop --n-concurrent 4

# Evaluate a model via OpenRouter (host-side terminus-2 loop)
export OPENROUTER_API_KEY="sk-or-..."
harbor run -p tasks/ --agent terminus-2 --model openrouter/openai/gpt-6.2-sol --effort low --n-concurrent 4
```

For nftables-capable Linux hosts or cloud sandboxes (Modal, Daytona, E2B) that enforce container egress policies, rebuild tasks with `--network-profile offline-verifier`, `--network-profile strict-offline`, or `--network-profile allowlist`.

### 4. Rebuild Tasks, Calibrate Metrics & Generate Listening Reports

```bash
# Regenerate Tier 1 oracles or re-curate Tier 2 CC0 clips (optional)
uv run python scripts/generate_t1_oracles.py
uv run python scripts/curate_t2_audio.py

# Recompile all 50 Harbor tasks/ cleanly from seed_tasks/
uv run sdb-build-tasks --seed-dir seed_tasks --out-dir tasks --clean

# Run 50-task perturbation-ladder calibration + generate HTML listening report
uv run sdb-calibrate --tasks-dir tasks --seed-dir seed_tasks --max-distractors 12 --workers 4 --report-out reports/v2_calibration.html

# Generate self-contained HTML A/B audio & spectrogram dashboard from any Harbor job
uv run sdb-report jobs/<job_name> --tasks-dir tasks --output reports/eval_report.html
```

### 5. Run Unit Tests & Linter

```bash
uv run pytest
uv run ruff check src tests scripts
```

## Baseline Results (v2 — 50 Tasks)

Verified via Harbor `0.28.0` separate-verifier sandboxes (`terminus-2` over OpenRouter, `results/leaderboard.json`). Full per-task audio, spectrograms, metrics, and interactive in-browser `libpd-wasm` patches are published in the [results website](#results-website).

| Model | Agent / Reasoning | Overall (50) | Tier 1 · Pd (25) | Tier 2 · CC0 (25) | Completed | Total Cost | Total Turns |
|-------|-------------------|-------------:|-----------------:|------------------:|----------:|-----------:|------------:|
| *Oracle (`oracle.pd`)* | *Reference* | *—* | *1.0000* | *— (no oracle)* | *25/25 T1* | *—* | *—* |
| **GPT-6.2 Sol** | `terminus-2` (`low`) | **0.6497** | **0.6594** | **0.6399** | 50/50 | `$5.67` | 870 |
| **GPT-6 Luna** | `terminus-2` (`max`) | 0.5572 | 0.5324 | 0.5821 | 50/50 | `$1.52` | 1,693 |
| **Claude Haiku 5.5** | `terminus-2` (`low`) | 0.4284 | 0.3972 | 0.4596 | 50/50 | `$0.87` | 1,430 |
| *No-op (starter patch)* | `nop` | *0.0000* | *0.0000* | *0.0000* | *50/50* | *—* | *—* |

> **Note on Gemini 4 Hydrogen (`low`, XML):** Completed `16/50` Tier 1 tasks (`0.5168` mean on those 16 tasks, `$7.41` API spend) before exhausting the `$25.00` OpenRouter account balance; it is omitted from the complete `50/50` leaderboard until the remaining 34 tasks are finished (resumable via `scripts/run_v2_evals.py` and `scripts/export_results.py`).

## Archived v1 Pilot Results (6 Tasks)

The initial 6-task v1 pilot runs (verified via Harbor `0.28.0` separate-verifier sandboxes, `terminus-2` over OpenRouter) are archived under [`results/v1_pilot/`](results/v1_pilot/leaderboard.json).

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

A static, Pure Data–styled results site lives in [`site/`](site/) and is deployed to GitHub Pages by [`.github/workflows/pages.yml`](.github/workflows/pages.yml) on every push to `main` that touches `results/`, `site/`, `tasks/` or the builder. The landing page features an overall + Tier 1 / Tier 2 summary leaderboard and filterable, lazy-loaded audio cards for all 50 tasks (with CC0 attribution badges on Tier 2 clips). Each model page plays target and rendered clips, compares waveforms and spectrograms, breaks down the five metrics, and runs the agent's `submission.pd` live in the browser through [libpd-wasm](https://github.com/hyrfilm/libpd-wasm).

**Adding a v2 run:** commit one folder per model + reasoning level:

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
