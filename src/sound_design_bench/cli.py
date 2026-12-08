"""CLI entrypoints for Sound Design Bench (sdb-*)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from sound_design_bench.engines import get_engine
from sound_design_bench.engines.base import PatchBudget
from sound_design_bench.metrics.audio_io import TARGET_SAMPLE_RATE
from sound_design_bench.metrics.calibrate import run_calibration
from sound_design_bench.metrics.composite import score_submission
from sound_design_bench.metrics.judge import judge_audio_pair
from sound_design_bench.metrics.report import collect_harbor_job_entries, generate_html_report
from sound_design_bench.tasks.builder import (
    DEFAULT_AGENT_IMAGE,
    DEFAULT_VERIFIER_IMAGE,
    build_all_tasks,
)
from sound_design_bench.tasks.schema import NetworkProfile

console = Console()


# ---------------------------------------------------------------------------
# sdb-render
# ---------------------------------------------------------------------------
def _render_cmd(
    submission_dir: Annotated[Path, typer.Argument(help="Directory containing submission.pd")],
    output: Annotated[Path, typer.Option("--output", "-o", help="Destination WAV path")] = Path("preview.wav"),
    duration: Annotated[float, typer.Option("--duration", "-d", help="Render duration in seconds")] = 2.0,
    sample_rate: Annotated[int, typer.Option("--sample-rate", "-r", help="Sample rate in Hz")] = TARGET_SAMPLE_RATE,
    engine: Annotated[str, typer.Option("--engine", "-e", help="Synthesis engine name")] = "puredata",
    timeout: Annotated[float, typer.Option("--timeout", help="Subprocess timeout in seconds")] = 30.0,
    validate_only: Annotated[bool, typer.Option("--validate-only", help="Run static AST audit without rendering")] = False,
    json_out: Annotated[bool, typer.Option("--json", help="Emit machine-readable JSON output")] = False,
) -> None:
    """Validate and render a submission patch offline in an isolated sandbox."""
    adapter = get_engine(engine)
    validation = adapter.validate_submission(submission_dir)

    if validate_only or not validation.valid:
        if json_out:
            print(validation.model_dump_json(indent=2))
        else:
            if validation.valid:
                console.print(f"[green]VALID[/green] ({validation.stats})")
            else:
                console.print("[red]VALIDATION FAILED[/red]")
                for err in validation.errors:
                    console.print(f"  - {err}")
            for warn in validation.warnings:
                console.print(f"[yellow]WARNING:[/yellow] {warn}")
        raise typer.Exit(0 if validation.valid else 1)

    res = adapter.render(
        submission_dir=submission_dir,
        output_wav=output,
        duration_sec=duration,
        sample_rate=sample_rate,
        timeout_sec=timeout,
    )
    if json_out:
        payload = {
            "validation": validation.model_dump(),
            "render": res.model_dump(mode="json"),
        }
        print(json.dumps(payload, indent=2))
    else:
        if res.success:
            console.print(
                f"[green]Rendered[/green] {res.output_wav} "
                f"({duration:.2f}s @ {sample_rate} Hz in {res.elapsed_sec:.2f}s; "
                f"objects={validation.stats.get('object_count')}, bytes={validation.stats.get('bytes')})"
            )
            for warn in validation.warnings:
                console.print(f"[yellow]WARNING:[/yellow] {warn}")
        else:
            console.print(f"[red]RENDER FAILED:[/red] {res.error}")
            if res.stderr.strip():
                console.print(res.stderr.strip())
    raise typer.Exit(0 if res.success else 1)


def render_main() -> None:
    typer.run(_render_cmd)


# ---------------------------------------------------------------------------
# sdb-verify
# ---------------------------------------------------------------------------
def _verify_cmd(
    submission_dir: Annotated[Path, typer.Option("--submission-dir", help="Agent submission directory")] = Path("/workspace"),
    reference: Annotated[Path, typer.Option("--reference", help="Ground-truth target.wav path")] = Path("/tests/reference/target.wav"),
    output_dir: Annotated[Path, typer.Option("--output-dir", help="Verifier log output directory")] = Path("/logs/verifier"),
    task_meta: Annotated[Path | None, typer.Option("--task-meta", help="Optional task_meta.json path")] = None,
    engine: Annotated[str, typer.Option("--engine", help="Engine override if task_meta omitted")] = "puredata",
    duration: Annotated[float | None, typer.Option("--duration", help="Optional duration override")] = None,
    sample_rate: Annotated[int, typer.Option("--sample-rate", help="Sample rate in Hz")] = TARGET_SAMPLE_RATE,
    timeout: Annotated[float, typer.Option("--timeout", help="Render timeout in seconds")] = 30.0,
) -> None:
    """Clean-room verify a submission and write Harbor-compliant reward.json."""
    budget = PatchBudget()
    eff_engine = engine
    eff_duration = duration
    eff_sr = sample_rate

    if task_meta is not None and task_meta.exists():
        meta = json.loads(task_meta.read_text(encoding="utf-8"))
        eff_engine = meta.get("engine", eff_engine)
        if eff_duration is None and "duration_sec" in meta:
            eff_duration = float(meta["duration_sec"])
        eff_sr = int(meta.get("sample_rate", eff_sr))
        if "budget" in meta:
            budget = PatchBudget.model_validate(meta["budget"])

    score = score_submission(
        submission_dir=submission_dir,
        reference_wav=reference,
        output_dir=output_dir,
        engine_name=eff_engine,
        duration_sec=eff_duration,
        sample_rate=eff_sr,
        budget=budget,
        timeout_sec=timeout,
    )
    print(json.dumps(score.to_harbor_reward_dict(), indent=2))
    # Exit 0 whenever reward.json was cleanly written so Harbor records the numeric reward
    raise typer.Exit(0)


def verify_main() -> None:
    typer.run(_verify_cmd)


# ---------------------------------------------------------------------------
# sdb-build-tasks
# ---------------------------------------------------------------------------
def _build_tasks_cmd(
    seed_dir: Annotated[Path, typer.Option("--seed-dir", help="Directory containing seed_tasks/")] = Path("seed_tasks"),
    out_dir: Annotated[Path, typer.Option("--out-dir", help="Output directory for Harbor tasks/")] = Path("tasks"),
    agent_image: Annotated[str, typer.Option("--agent-image", help="Agent Docker base image")] = DEFAULT_AGENT_IMAGE,
    verifier_image: Annotated[str, typer.Option("--verifier-image", help="Verifier Docker base image")] = DEFAULT_VERIFIER_IMAGE,
    network_profile: Annotated[
        NetworkProfile,
        typer.Option("--network-profile", help="Harbor network policy profile"),
    ] = NetworkProfile.PORTABLE,
    clean: Annotated[bool, typer.Option("--clean", help="Remove stale task folders not in seed_dir")] = False,
) -> None:
    """Compile seed_tasks/ into Harbor schema_version 1.4 task bundles."""
    built = build_all_tasks(
        seed_dir=seed_dir,
        out_dir=out_dir,
        agent_image=agent_image,
        verifier_image=verifier_image,
        network_profile=network_profile,
        clean=clean,
    )
    for task_path in built:
        console.print(f"[green]Built[/green] {task_path}")
    console.print(f"[bold]Compiled {len(built)} Harbor tasks into {out_dir}[/bold]")


def build_tasks_main() -> None:
    typer.run(_build_tasks_cmd)


# ---------------------------------------------------------------------------
# sdb-calibrate
# ---------------------------------------------------------------------------
def _calibrate_cmd(
    tasks_dir: Annotated[Path, typer.Option("--tasks-dir", help="Compiled tasks directory")] = Path("tasks"),
    seed_dir: Annotated[Path, typer.Option("--seed-dir", help="Seed tasks directory")] = Path("seed_tasks"),
    report_out: Annotated[Path | None, typer.Option("--report-out", help="Optional HTML listening report output")] = None,
    json_out: Annotated[Path | None, typer.Option("--json-out", help="Optional JSON summary output")] = None,
    max_distractors: Annotated[int, typer.Option("--max-distractors", help="Stratified distractors per task (0 = all)")] = 12,
    workers: Annotated[int, typer.Option("--workers", help="Parallel calibration worker processes")] = 4,
) -> None:
    """Run perturbation-ladder calibration checks across all benchmark tasks."""
    rows, all_ok = run_calibration(
        tasks_dir=tasks_dir,
        seed_dir=seed_dir,
        report_out=report_out,
        json_out=json_out,
        max_distractors=max_distractors,
        workers=workers,
    )

    table = Table(title="Sound Design Bench — Metric Calibration Ladder")
    table.add_column("Task ID", style="cyan")
    table.add_column("Tier")
    table.add_column("Oracle", justify="right")
    table.add_column("Slight", justify="right")
    table.add_column("Moderate", justify="right")
    table.add_column("Heavy", justify="right")
    table.add_column("Distract", justify="right")
    table.add_column("Noise", justify="right")
    table.add_column("Silence", justify="right")
    table.add_column("Status")

    for r in rows:
        status = "[green]PASS[/green]" if r.monotonic_ok else f"[red]FAIL[/red] ({'; '.join(r.notes)})"
        oracle_str = f"{r.oracle_score:.3f}" if r.oracle_score is not None else "—"
        table.add_row(
            r.task_id,
            r.tier,
            oracle_str,
            f"{r.slight_perturb_score:.3f}",
            f"{r.moderate_perturb_score:.3f}",
            f"{r.heavy_perturb_score:.3f}",
            f"{r.distractor_mean_score:.3f}",
            f"{r.white_noise_score:.3f}",
            f"{r.silence_score:.3f}",
            status,
        )

    console.print(table)
    if report_out is not None:
        console.print(f"Saved HTML listening report to [bold]{report_out}[/bold]")
    if not all_ok:
        raise typer.Exit(1)


def calibrate_main() -> None:
    typer.run(_calibrate_cmd)


# ---------------------------------------------------------------------------
# sdb-report
# ---------------------------------------------------------------------------
def _report_cmd(
    job_dir: Annotated[Path, typer.Argument(help="Harbor job output directory (e.g. jobs/<run>)")],
    tasks_dir: Annotated[Path, typer.Option("--tasks-dir", help="Compiled tasks directory")] = Path("tasks"),
    output: Annotated[Path, typer.Option("--output", "-o", help="Output HTML file path")] = Path("reports/harbor_report.html"),
    title: Annotated[str, typer.Option("--title", help="Report title")] = "Sound Design Bench — Harbor Evaluation Report",
) -> None:
    """Generate a self-contained HTML A/B audio & spectrogram dashboard from a Harbor job."""
    entries = collect_harbor_job_entries(job_dir=job_dir, tasks_dir=tasks_dir)
    if not entries:
        console.print(f"[red]No trial verifier/reward.json entries found under {job_dir}[/red]")
        raise typer.Exit(1)
    out_path = generate_html_report(entries=entries, output_html=output, title=title)
    console.print(f"[green]Generated[/green] {out_path} ({len(entries)} trials)")


def report_main() -> None:
    typer.run(_report_cmd)


# ---------------------------------------------------------------------------
# sdb-judge
# ---------------------------------------------------------------------------
def _judge_cmd(
    target_wav: Annotated[Path, typer.Option("--target", help="Reference target WAV")],
    rendered_wav: Annotated[Path, typer.Option("--rendered", help="Rendered submission WAV")],
    model: Annotated[str, typer.Option("--model", help="Gemini audio model name")] = "gemini-2.5-flash",
) -> None:
    """Run optional host-side Audio-LLM perceptual rubric judging on a WAV pair."""
    result = judge_audio_pair(target_wav=target_wav, rendered_wav=rendered_wav, model=model)
    print(result.model_dump_json(indent=2))


def judge_main() -> None:
    typer.run(_judge_cmd)
