#!/usr/bin/env python3
"""Assemble the static Sound Design Bench results website.

Reads:
  * ``site/``                         – static HTML/CSS/JS front-end (Pd-styled UI)
  * ``tasks/<id>/tests/task_meta.json`` – task metadata (tier, difficulty, duration)
  * ``seed_tasks/<id>/spec.toml``       – human-readable title / description / tags
  * ``tasks/<id>/environment/target.wav`` – ground-truth clip
  * ``results/<run>/summary.json``      – one directory per model (+ reasoning level),
    with ``<task_id>/{rendered.wav,submission.pd,reward.json}``

Writes a self-contained static site (default ``_site/``) with ``data/results.json``
plus copies of every audio clip and patch, ready for GitHub Pages or any static host:

    python3 scripts/build_site.py --out _site
    python3 -m http.server -d _site 8000

Only the Python standard library is used so CI needs no extra dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Mirrors sound_design_bench.metrics.composite.DEFAULT_WEIGHTS (kept local so this
# script stays dependency-free).
METRICS = [
    {
        "key": "mrstft_sim",
        "label": "mrstft",
        "weight": 0.375,
        "description": "Multi-resolution STFT similarity (FFT 64–2048; spectral convergence + "
        "log-magnitude over L, R, mid and side).",
    },
    {
        "key": "mel_sim",
        "label": "mel",
        "weight": 0.25,
        "description": "128-band log-mel spectrogram L1 similarity (20 Hz–20 kHz).",
    },
    {
        "key": "env_sim",
        "label": "envelope",
        "weight": 0.1875,
        "description": "10 ms RMS amplitude-envelope correlation + log-RMS similarity.",
    },
    {
        "key": "spectral_traj_sim",
        "label": "spectral",
        "weight": 0.125,
        "description": "Spectral centroid, flatness and tonality-weighted F0 trajectories.",
    },
    {
        "key": "loudness_sim",
        "label": "loudness",
        "weight": 0.0625,
        "description": "Integrated loudness match (BS.1770 LUFS, ±1.5 dB free).",
    },
]

_UPPER_TOKENS = {"gpt", "llm", "ai", "o1", "o3", "o4"}


def pretty_model_name(model_id: str) -> str:
    """``openai/gpt-6.2-sol`` -> ``GPT-6.2 Sol``; ``anthropic/claude-haiku-5.5`` -> ``Claude Haiku 5.5``."""
    name = model_id.split("/")[-1]
    out: list[str] = []
    for tok in re.split(r"[-_]", name):
        if not tok:
            continue
        if tok.lower() in _UPPER_TOKENS:
            out.append(tok.upper())
        elif re.match(r"^[\d.]+[a-z]?$", tok):
            # Version numbers glue onto an upper-case vendor prefix: GPT-6.2
            if out and out[-1].isupper():
                out[-1] = f"{out[-1]}-{tok}"
            else:
                out.append(tok)
        else:
            out.append(tok[:1].upper() + tok[1:])
    return " ".join(out) or model_id


def load_tasks(root: Path) -> list[dict]:
    tasks: list[dict] = []
    for meta_path in sorted((root / "tasks").glob("*/tests/task_meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        task_id = meta["task_id"]
        spec: dict = {}
        spec_path = root / "seed_tasks" / task_id / "spec.toml"
        if spec_path.exists():
            spec = tomllib.loads(spec_path.read_text(encoding="utf-8"))
        target = root / "tasks" / task_id / "environment" / "target.wav"
        if not target.exists():
            target = root / "tasks" / task_id / "tests" / "reference" / "target.wav"
        tasks.append(
            {
                "id": task_id,
                "title": spec.get("title", task_id),
                "description": spec.get("description", ""),
                "tier": meta.get("tier", spec.get("tier", "")),
                "difficulty": meta.get("difficulty", spec.get("difficulty", "")),
                "duration_sec": float(meta.get("duration_sec", spec.get("duration_sec", 0))),
                "sample_rate": int(meta.get("sample_rate", 48000)),
                "tags": spec.get("tags", []),
                "target_source": meta.get("target_source", spec.get("target_source", "")),
                "has_oracle": bool(meta.get("has_oracle", spec.get("target_source") == "oracle")),
                "source": meta.get("source") or spec.get("source"),
                "_target_path": target,
            }
        )
    return tasks


def short_task_name(task_id: str) -> str:
    """``t1_02_fm_bell`` -> ``fm_bell``."""
    m = re.match(r"^t\d+_\d+_(.+)$", task_id)
    return m.group(1) if m else task_id


def load_runs(root: Path, tasks: list[dict]) -> list[dict]:
    task_ids = [t["id"] for t in tasks]
    t1_ids = [t["id"] for t in tasks if t["tier"] == "tier-1"]
    t2_ids = [t["id"] for t in tasks if t["tier"] == "tier-2"]
    runs: list[dict] = []
    for summary_path in sorted((root / "results").glob("*/summary.json")):
        run_dir = summary_path.parent
        slug = run_dir.name
        if slug.startswith("v1_"):
            continue
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        model_id = summary.get("model", slug)
        effort = summary.get("reasoning_effort") or summary.get("effort") or ""

        per_task: dict[str, dict] = {}
        for entry in summary.get("tasks", []):
            tid = entry.get("task_id")
            if not tid:
                continue
            task_dir = run_dir / tid
            rewards = dict(entry.get("rewards") or {})
            reward_file = task_dir / "reward.json"
            if not rewards and reward_file.exists():
                rewards = json.loads(reward_file.read_text(encoding="utf-8"))
            per_task[tid] = {
                "rewards": rewards,
                "turns": entry.get("turns"),
                "cost_usd": entry.get("cost_usd"),
                "_rendered": task_dir / "rendered.wav",
                "_patch": task_dir / "submission.pd",
            }

        def _mean_for(ids: list[str], task_map: dict[str, dict] = per_task) -> float | None:
            if not ids:
                return None
            vals = [float(task_map[t]["rewards"].get("reward", 0.0)) if t in task_map else 0.0 for t in ids]
            return sum(vals) / len(vals)

        mean = _mean_for(task_ids) or 0.0
        t1_mean = _mean_for(t1_ids)
        t2_mean = _mean_for(t2_ids)
        costs = [v["cost_usd"] for v in per_task.values() if isinstance(v.get("cost_usd"), (int, float))]
        turns = [v["turns"] for v in per_task.values() if isinstance(v.get("turns"), (int, float))]
        runs.append(
            {
                "slug": slug,
                "model": model_id,
                "display_name": summary.get("display_name") or pretty_model_name(model_id),
                "provider": summary.get("provider", ""),
                "agent": summary.get("agent", ""),
                "reasoning_effort": effort,
                "mean_reward": mean,
                "tier1_mean_reward": t1_mean,
                "tier2_mean_reward": t2_mean,
                "reported_mean_reward": summary.get("mean_reward"),
                "total_cost_usd": summary.get("total_cost_usd", sum(costs) if costs else None),
                "total_turns": sum(turns) if turns else None,
                "n_completed": sum(1 for t in task_ids if t in per_task),
                "n_t1_completed": sum(1 for t in t1_ids if t in per_task),
                "n_t2_completed": sum(1 for t in t2_ids if t in per_task),
                "_per_task": per_task,
            }
        )
    runs.sort(key=lambda r: (-r["mean_reward"], r["slug"]))
    return runs


def build(out: Path, root: Path = ROOT) -> Path:
    site_src = root / "site"
    if not site_src.is_dir():
        raise SystemExit(f"missing front-end sources: {site_src}")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(site_src, out)
    (out / ".nojekyll").write_text("", encoding="utf-8")

    tasks = load_tasks(root)
    runs = load_runs(root, tasks)

    data_tasks = []
    for t in tasks:
        rel = f"audio/targets/{t['id']}.wav"
        if t["_target_path"].exists():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(t["_target_path"], out / rel)
        else:
            rel = None
        data_tasks.append(
            {k: v for k, v in t.items() if not k.startswith("_")} | {"short": short_task_name(t["id"]), "target": rel}
        )

    data_runs = []
    for r in runs:
        results = {}
        for tid, v in r["_per_task"].items():
            audio_rel = f"runs/{r['slug']}/{tid}.wav"
            patch_rel = f"runs/{r['slug']}/{tid}.pd"
            (out / audio_rel).parent.mkdir(parents=True, exist_ok=True)
            has_audio = v["_rendered"].exists()
            has_patch = v["_patch"].exists()
            if has_audio:
                shutil.copy2(v["_rendered"], out / audio_rel)
            if has_patch:
                shutil.copy2(v["_patch"], out / patch_rel)
            subpatches_map: dict[str, str] = {}
            sub_dir = v["_patch"].parent / "subpatches"
            if sub_dir.is_dir():
                for sp in sorted(sub_dir.glob("*.pd")):
                    sp_rel = f"runs/{r['slug']}/{tid}_subpatches/{sp.name}"
                    (out / sp_rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(sp, out / sp_rel)
                    subpatches_map[f"subpatches/{sp.name}"] = sp_rel
            results[tid] = {
                "rewards": v["rewards"],
                "turns": v["turns"],
                "cost_usd": v["cost_usd"],
                "rendered": audio_rel if has_audio else None,
                "patch": patch_rel if has_patch else None,
                **({"subpatches": subpatches_map} if subpatches_map else {}),
            }
        data_runs.append({k: v for k, v in r.items() if not k.startswith("_")} | {"results": results})

    v1_archived = (root / "results" / "v1_pilot" / "leaderboard.json").exists()
    data = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": "Sound Design Bench",
        "version": "v2",
        "engine": "puredata",
        "v1_pilot_archived": v1_archived,
        "metrics": METRICS,
        "tasks": data_tasks,
        "runs": data_runs,
    }
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / "data" / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "_site", help="output directory (default: _site/)")
    args = ap.parse_args(argv)
    out = build(args.out.resolve())
    data = json.loads((out / "data" / "results.json").read_text(encoding="utf-8"))
    print(f"built {out} · {len(data['tasks'])} tasks · {len(data['runs'])} runs")
    for r in data["runs"]:
        print(f"  {r['mean_reward']:.4f}  {r['display_name']} ({r['reasoning_effort']})  [{r['slug']}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
