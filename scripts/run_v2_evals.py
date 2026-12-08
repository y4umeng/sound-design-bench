#!/usr/bin/env python3
"""Run all 4 Sound Design Bench v2 baseline models concurrently across all 50 tasks.

Runs each model in its own Harbor subprocess (default ``--per-model-concurrency 4``,
so all 4 models run in parallel = 16 concurrent Docker containers), automatically
skipping any task that already has a valid verified ``verifier/reward.json`` under
``jobs/<job_prefix>*``, and automatically performing a retry pass for any task that
failed with an exception.

Once all 4 models finish, runs ``scripts/export_results.py`` and writes a status
summary to ``reports/v2_eval_status.json``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HARBOR_BIN = "/home/antigravity/.local/bin/harbor"
ROOT = Path(__file__).resolve().parent.parent

MODELS: list[dict[str, str]] = [
    {
        "slug": "gpt-6.2-sol-low",
        "job_prefix": "v2_gpt62_sol_low",
        "config": "harbor_configs/v2_gpt62_sol_low.yaml",
    },
    {
        "slug": "gpt-6-luna-max",
        "job_prefix": "v2_gpt6_luna_max",
        "config": "harbor_configs/v2_gpt6_luna_max.yaml",
    },
    {
        "slug": "gemini-4-hydrogen-low",
        "job_prefix": "v2_gemini4_hydrogen_low",
        "config": "harbor_configs/v2_gemini4_hydrogen_low.yaml",
    },
    {
        "slug": "claude-haiku-5.5-low",
        "job_prefix": "v2_claude_haiku55_low",
        "config": "harbor_configs/v2_claude_haiku55_low.yaml",
    },
]


def _all_task_ids(tasks_dir: Path) -> list[str]:
    return sorted(p.name for p in tasks_dir.iterdir() if p.is_dir() and (p / "task.toml").exists())


def _completed_task_ids(jobs_dir: Path, job_prefix: str, valid_ids: set[str]) -> set[str]:
    done: set[str] = set()
    for jdir in sorted(jobs_dir.glob(f"{job_prefix}*")):
        if not jdir.is_dir():
            continue
        for tdir in jdir.iterdir():
            if not tdir.is_dir() or "__" not in tdir.name:
                continue
            tid = tdir.name.rsplit("__", 1)[0]
            if tid not in valid_ids:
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
            if "reward" in rew and not res.get("exception_info"):
                done.add(tid)
    return done


def _run_model(
    model: dict[str, str],
    *,
    all_ids: list[str],
    jobs_dir: Path,
    logs_dir: Path,
    per_model_concurrency: int,
    max_passes: int,
) -> dict[str, Any]:
    slug = model["slug"]
    prefix = model["job_prefix"]
    cfg = model["config"]
    valid_set = set(all_ids)
    log_path = logs_dir / f"{slug}.log"
    t_start = time.time()

    env = os.environ.copy()
    env["PATH"] = f"/home/antigravity/.local/bin:{env.get('PATH', '')}"
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"

    with log_path.open("a", encoding="utf-8") as logf:
        for pass_idx in range(1, max_passes + 1):
            done = _completed_task_ids(jobs_dir, prefix, valid_set)
            remaining = [tid for tid in all_ids if tid not in done]
            logf.write(
                f"\n=== [{time.strftime('%Y-%m-%d %H:%M:%S')}] {slug} pass {pass_idx}/{max_passes}: "
                f"{len(done)}/{len(all_ids)} done, {len(remaining)} remaining ===\n"
            )
            logf.flush()
            if not remaining:
                break

            job_name = f"{prefix}_p{pass_idx}_{int(time.time())}"
            cmd = [
                HARBOR_BIN,
                "run",
                "-c",
                cfg,
                "-p",
                "tasks/",
                "--job-name",
                job_name,
                "-n",
                str(per_model_concurrency),
            ]
            for tid in remaining:
                cmd.extend(["--include-task-name", tid])

            logf.write(f"Launching Harbor job {job_name} ({len(remaining)} tasks, n={per_model_concurrency})\n")
            logf.flush()
            proc = subprocess.run(
                cmd,
                cwd=str(ROOT),
                env=env,
                stdout=logf,
                stderr=subprocess.STDOUT,
                check=False,
            )
            logf.write(
                f"=== [{time.strftime('%Y-%m-%d %H:%M:%S')}] {slug} pass {pass_idx} exited {proc.returncode} ===\n"
            )
            logf.flush()

        final_done = _completed_task_ids(jobs_dir, prefix, valid_set)
        elapsed = time.time() - t_start
        summary = {
            "slug": slug,
            "completed": len(final_done),
            "total": len(all_ids),
            "missing": [tid for tid in all_ids if tid not in final_done],
            "elapsed_sec": round(elapsed, 1),
        }
        logf.write(f"FINAL {slug}: {json.dumps(summary)}\n")
        logf.flush()
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-model-concurrency", type=int, default=4)
    parser.add_argument("--max-passes", type=int, default=2)
    args = parser.parse_args()

    jobs_dir = ROOT / "jobs"
    tasks_dir = ROOT / "tasks"
    logs_dir = ROOT / "reports" / "v2_eval_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    status_path = ROOT / "reports" / "v2_eval_status.json"

    all_ids = _all_task_ids(tasks_dir)
    print(
        f"Starting v2 full evaluation across {len(MODELS)} models x {len(all_ids)} tasks "
        f"(per-model concurrency={args.per_model_concurrency})...",
        flush=True,
    )
    status_path.write_text(
        json.dumps({"state": "running", "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=2)
        + "\n",
        encoding="utf-8",
    )

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=len(MODELS)) as ex:
        futs = [
            ex.submit(
                _run_model,
                m,
                all_ids=all_ids,
                jobs_dir=jobs_dir,
                logs_dir=logs_dir,
                per_model_concurrency=args.per_model_concurrency,
                max_passes=args.max_passes,
            )
            for m in MODELS
        ]
        for f in futs:
            r = f.result()
            results.append(r)
            print(f"Finished {r['slug']}: {r['completed']}/{r['total']} in {r['elapsed_sec']}s", flush=True)

    # Export results into results/ & leaderboard.json
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_results.py")],
        cwd=str(ROOT),
        check=False,
    )

    status_path.write_text(
        json.dumps(
            {
                "state": "completed",
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "models": results,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print("ALL 4 MODELS COMPLETE AND EXPORTED!", flush=True)


if __name__ == "__main__":
    main()
