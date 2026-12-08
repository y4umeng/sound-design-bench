#!/usr/bin/env python3
"""Export completed Harbor v2 job trials into results/<slug>/ and results/leaderboard.json.

Merges trials across all job directories matching each model's job prefix
(e.g. ``jobs/v2_gpt62_sol_low*``), converts verifier ``rendered.wav`` clips to
browser-playable 48 kHz stereo 16-bit PCM WAV, preserves ``submission.pd``
(and any ``subpatches/``), and computes overall + Tier 1 / Tier 2 means across
all 50 tasks in ``tasks/``.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

import soundfile as sf

MODEL_SPECS: list[dict[str, str]] = [
    {
        "slug": "gpt-6.2-sol-low",
        "job_prefix": "v2_gpt62_sol_low",
        "model": "openai/gpt-6.2-sol",
        "provider": "openrouter",
        "agent": "terminus-2",
        "parser": "json",
        "reasoning_effort": "low",
    },
    {
        "slug": "gpt-6-luna-max",
        "job_prefix": "v2_gpt6_luna_max",
        "model": "openai/gpt-6-luna",
        "provider": "openrouter",
        "agent": "terminus-2",
        "parser": "json",
        "reasoning_effort": "max",
    },
    {
        "slug": "gemini-4-hydrogen-low",
        "job_prefix": "v2_gemini4_hydrogen_low",
        "model": "google/gemini-4-hydrogen",
        "provider": "openrouter",
        "agent": "terminus-2",
        "parser": "xml",
        "reasoning_effort": "low",
    },
    {
        "slug": "claude-haiku-5.5-low",
        "job_prefix": "v2_claude_haiku55_low",
        "model": "anthropic/claude-haiku-5.5",
        "provider": "openrouter",
        "agent": "terminus-2",
        "parser": "json",
        "reasoning_effort": "low",
    },
]


def _load_task_catalog(tasks_dir: Path) -> list[dict[str, str]]:
    catalog: list[dict[str, str]] = []
    for meta_path in sorted(tasks_dir.glob("*/tests/task_meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        catalog.append(
            {
                "task_id": meta["task_id"],
                "tier": meta.get("tier", "tier-1" if meta["task_id"].startswith("t1_") else "tier-2"),
            }
        )
    return catalog


def _find_best_trials(jobs_dir: Path, job_prefix: str, valid_task_ids: set[str]) -> dict[str, Path]:
    """Collect the newest verified trial directory per task_id across all matching job dirs."""
    candidates: dict[str, list[tuple[int, float, Path]]] = {}
    for jdir in sorted(jobs_dir.glob(f"{job_prefix}*")):
        if not jdir.is_dir():
            continue
        for tdir in jdir.iterdir():
            if not tdir.is_dir() or "__" not in tdir.name:
                continue
            tid = tdir.name.rsplit("__", 1)[0]
            if tid not in valid_task_ids:
                continue
            reward_path = tdir / "verifier" / "reward.json"
            result_path = tdir / "result.json"
            if not reward_path.exists() or not result_path.exists():
                continue
            try:
                res = json.loads(result_path.read_text(encoding="utf-8"))
                rew = json.loads(reward_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if "reward" not in rew:
                continue
            has_exc = 1 if res.get("exception_info") else 0
            exc_type = (res.get("exception_info") or {}).get("exception_type")
            # Rank: clean verified (2) > AgentTimeoutError with nonzero verified reward (1) > other exc (0)
            if not has_exc:
                rank = 2
            elif exc_type == "AgentTimeoutError" and float(rew.get("reward", 0.0)) > 0.0:
                rank = 1
            else:
                rank = 0
            if rank == 0:
                continue
            candidates.setdefault(tid, []).append((rank, reward_path.stat().st_mtime, tdir))

    best: dict[str, Path] = {}
    for tid, items in candidates.items():
        items.sort(key=lambda x: (x[0], x[1]))
        best[tid] = items[-1][2]
    return best


def _write_pcm16_wav(src: Path, dst: Path) -> None:
    audio, sr = sf.read(str(src), dtype="float64", always_2d=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(dst), audio, sr, subtype="PCM_16")


def export_model(
    spec: dict[str, str],
    *,
    jobs_dir: Path,
    results_dir: Path,
    catalog: list[dict[str, str]],
    include_partial: bool = False,
) -> dict[str, Any] | None:
    slug = spec["slug"]
    valid_ids = {t["task_id"] for t in catalog}
    best_trials = _find_best_trials(jobs_dir, spec["job_prefix"], valid_ids)
    out_run_dir = results_dir / slug
    if not best_trials or (not include_partial and len(best_trials) < len(catalog)):
        if out_run_dir.exists():
            shutil.rmtree(out_run_dir)
        return None

    if out_run_dir.exists():
        shutil.rmtree(out_run_dir)
    out_run_dir.mkdir(parents=True, exist_ok=True)

    task_entries: list[dict[str, Any]] = []
    reward_by_tid: dict[str, float] = {}
    total_cost = 0.0

    for item in catalog:
        tid = item["task_id"]
        tdir = best_trials.get(tid)
        if tdir is None:
            continue

        res = json.loads((tdir / "result.json").read_text(encoding="utf-8"))
        rew = json.loads((tdir / "verifier" / "reward.json").read_text(encoding="utf-8"))
        agent_res = res.get("agent_result") or {}
        meta = agent_res.get("metadata") or {}
        turns = meta.get("n_episodes")
        cost = agent_res.get("cost_usd")
        if isinstance(cost, (int, float)):
            total_cost += float(cost)

        out_task_dir = out_run_dir / tid
        out_task_dir.mkdir(parents=True, exist_ok=True)

        # Save reward.json
        (out_task_dir / "reward.json").write_text(
            json.dumps(rew, indent=2) + "\n", encoding="utf-8"
        )

        # Save submission.pd (+ subpatches/ if non-empty)
        sub_src = tdir / "verifier" / "submission.pd"
        if not sub_src.exists():
            sub_src = tdir / "artifacts" / "workspace" / "submission.pd"
        sub_rel: str | None = None
        if sub_src.exists():
            shutil.copy2(sub_src, out_task_dir / "submission.pd")
            sub_rel = f"results/{slug}/{tid}/submission.pd"

        subpatches_src = tdir / "artifacts" / "workspace" / "subpatches"
        if subpatches_src.is_dir() and any(subpatches_src.glob("*.pd")):
            shutil.copytree(subpatches_src, out_task_dir / "subpatches", dirs_exist_ok=True)

        # Convert verifier rendered.wav -> browser-playable 48 kHz stereo PCM_16
        wav_src = tdir / "verifier" / "rendered.wav"
        wav_rel: str | None = None
        if wav_src.exists():
            _write_pcm16_wav(wav_src, out_task_dir / "rendered.wav")
            wav_rel = f"results/{slug}/{tid}/rendered.wav"

        reward_val = float(rew.get("reward", 0.0))
        reward_by_tid[tid] = reward_val
        task_entries.append(
            {
                "task_id": tid,
                "target_wav": f"tasks/{tid}/environment/target.wav",
                "rendered_wav": wav_rel,
                "submission_pd": sub_rel,
                "rewards": rew,
                "turns": turns,
                "cost_usd": round(float(cost), 6) if isinstance(cost, (int, float)) else None,
            }
        )

    all_ids = [t["task_id"] for t in catalog]
    t1_ids = [t["task_id"] for t in catalog if t["tier"] == "tier-1"]
    t2_ids = [t["task_id"] for t in catalog if t["tier"] == "tier-2"]

    mean_all = sum(reward_by_tid.get(tid, 0.0) for tid in all_ids) / max(len(all_ids), 1)
    mean_t1 = sum(reward_by_tid.get(tid, 0.0) for tid in t1_ids) / max(len(t1_ids), 1)
    mean_t2 = sum(reward_by_tid.get(tid, 0.0) for tid in t2_ids) / max(len(t2_ids), 1)

    summary = {
        "slug": slug,
        "model": spec["model"],
        "provider": spec["provider"],
        "agent": spec["agent"],
        "parser": spec["parser"],
        "reasoning_effort": spec["reasoning_effort"],
        "mean_reward": round(mean_all, 6),
        "tier1_mean_reward": round(mean_t1, 6),
        "tier2_mean_reward": round(mean_t2, 6),
        "total_cost_usd": round(total_cost, 6),
        "n_completed": len(task_entries),
        "tasks": task_entries,
    }
    (out_run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs-dir", type=Path, default=Path("jobs"))
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    parser.add_argument(
        "--include-partial",
        action="store_true",
        help="Also export models with fewer than 50/50 completed tasks.",
    )
    args = parser.parse_args()

    catalog = _load_task_catalog(args.tasks_dir)
    all_ids = [t["task_id"] for t in catalog]
    summaries: list[dict[str, Any]] = []

    for spec in MODEL_SPECS:
        summary = export_model(
            spec,
            jobs_dir=args.jobs_dir,
            results_dir=args.results_dir,
            catalog=catalog,
            include_partial=args.include_partial,
        )
        if summary is None:
            found = len(_find_best_trials(args.jobs_dir, spec["job_prefix"], set(all_ids)))
            print(f"  SKIP {spec['slug']:24s} ({found}/{len(all_ids)} completed; pass --include-partial to export)")
            continue
        summaries.append(summary)
        done_ids = {t["task_id"] for t in summary["tasks"]}
        missing = [tid for tid in all_ids if tid not in done_ids]
        print(
            f"  OK   {summary['slug']:24s} {summary['n_completed']:2d}/{len(all_ids)} "
            f"overall={summary['mean_reward']:.4f} "
            f"t1={summary['tier1_mean_reward']:.4f} "
            f"t2={summary['tier2_mean_reward']:.4f} "
            f"cost=${summary['total_cost_usd']:.2f} "
            f"missing={len(missing)}"
        )

    summaries.sort(key=lambda s: (-s["mean_reward"], s["slug"]))
    leaderboard = {
        "benchmark": "sound-design-bench-v2",
        "models": summaries,
    }
    (args.results_dir / "leaderboard.json").write_text(
        json.dumps(leaderboard, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {args.results_dir / 'leaderboard.json'} with {len(summaries)} models.")


if __name__ == "__main__":
    main()
