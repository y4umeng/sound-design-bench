"""Self-contained HTML A/B listening and Mel-spectrogram comparison dashboard."""

from __future__ import annotations

import base64
import html
import io
import json
from dataclasses import dataclass
from pathlib import Path

import librosa
import librosa.display
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from sound_design_bench.metrics.audio_io import load_stereo_wav, wav_to_pcm16_data_uri


@dataclass
class ComparisonEntry:
    """Single task pair (target vs rendered audio + scores) for HTML reporting."""

    task_id: str
    subtitle: str
    target_wav: Path
    rendered_wav: Path | None
    rewards: dict[str, float | int]


def _render_mel_comparison_png(target_wav: Path, rendered_wav: Path | None) -> str:
    """Render side-by-side Log-Mel spectrograms as a base64-encoded PNG data URI."""
    t_audio, sr = load_stereo_wav(target_wav)
    t_mono = 0.5 * (t_audio[:, 0] + t_audio[:, 1])

    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.0), dpi=110, sharey=True)
    fig.patch.set_facecolor("#0f172a")

    def _plot(ax: plt.Axes, y: np.ndarray, title: str) -> None:
        ax.set_facecolor("#0f172a")
        m = librosa.feature.melspectrogram(
            y=y.astype(np.float32), sr=sr, n_fft=2048, hop_length=512, n_mels=96, fmin=20, fmax=20000
        )
        m_db = librosa.power_to_db(m, ref=np.max, top_db=80)
        librosa.display.specshow(
            m_db, sr=sr, hop_length=512, x_axis="time", y_axis="mel", fmin=20, fmax=20000, ax=ax, cmap="magma"
        )
        ax.set_title(title, color="#f8fafc", fontsize=10, pad=6)
        ax.tick_params(colors="#cbd5e1", labelsize=8)
        ax.xaxis.label.set_color("#cbd5e1")
        ax.yaxis.label.set_color("#cbd5e1")

    _plot(axes[0], t_mono, "Target Audio (Mel)")
    if rendered_wav is not None and rendered_wav.exists():
        r_audio, _ = load_stereo_wav(rendered_wav, target_sr=sr)
        r_mono = 0.5 * (r_audio[:, 0] + r_audio[:, 1])
        _plot(axes[1], r_mono, "Rendered Submission (Mel)")
    else:
        axes[1].set_facecolor("#1e293b")
        axes[1].text(
            0.5, 0.5, "No rendered audio", color="#94a3b8", ha="center", va="center", transform=axes[1].transAxes
        )
        axes[1].set_title("Rendered Submission (Missing)", color="#f8fafc", fontsize=10)

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def generate_html_report(
    entries: list[ComparisonEntry],
    output_html: Path,
    *,
    title: str = "Sound Design Bench — Listening & Metric Report",
) -> Path:
    """Write a self-contained single-file HTML report with embedded audio & spectrograms."""
    rewards_vals = [float(e.rewards.get("reward", 0.0)) for e in entries]
    mean_reward = float(np.mean(rewards_vals)) if rewards_vals else 0.0

    cards_html: list[str] = []
    metric_keys = [
        ("mrstft_sim", "MR-STFT"),
        ("mel_sim", "Log-Mel"),
        ("env_sim", "Envelope"),
        ("spectral_traj_sim", "Spec/Pitch"),
        ("loudness_sim", "Loudness"),
    ]

    for entry in entries:
        reward = float(entry.rewards.get("reward", 0.0))
        target_uri = wav_to_pcm16_data_uri(entry.target_wav)
        render_uri = (
            wav_to_pcm16_data_uri(entry.rendered_wav)
            if entry.rendered_wav is not None and entry.rendered_wav.exists()
            else None
        )
        spec_uri = _render_mel_comparison_png(entry.target_wav, entry.rendered_wav)

        bars = []
        for key, label in metric_keys:
            val = float(entry.rewards.get(key, 0.0))
            pct = max(0.0, min(100.0, val * 100.0))
            bars.append(
                f"<div class='metric-row'>"
                f"<span class='metric-label'>{label}</span>"
                f"<div class='bar-track'><div class='bar-fill' style='width:{pct:.1f}%'></div></div>"
                f"<span class='metric-val'>{val:.3f}</span>"
                f"</div>"
            )

        render_player = (
            f"<audio controls preload='none' src='{render_uri}'></audio>"
            if render_uri
            else "<span class='missing'>No rendered.wav produced</span>"
        )

        patch_objs = int(entry.rewards.get("patch_objects", 0))
        patch_bytes = int(entry.rewards.get("patch_bytes", 0))
        valid = int(entry.rewards.get("valid_patch", 0))

        cards_html.append(
            f"""
            <section class="card">
              <div class="card-head">
                <div>
                  <h2>{html.escape(entry.task_id)}</h2>
                  <p class="subtitle">{html.escape(entry.subtitle)} · valid={valid} · objects={patch_objs} · {patch_bytes} B</p>
                </div>
                <div class="score-pill">{reward:.3f}</div>
              </div>
              <div class="audio-grid">
                <div class="audio-box">
                  <div class="audio-label">Target Audio</div>
                  <audio controls preload="none" src="{target_uri}"></audio>
                </div>
                <div class="audio-box">
                  <div class="audio-label">Rendered Submission</div>
                  {render_player}
                </div>
              </div>
              <img class="spec-img" src="{spec_uri}" alt="Mel spectrogram comparison for {html.escape(entry.task_id)}" />
              <div class="metrics-grid">{"".join(bars)}</div>
            </section>
            """
        )

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #020617; color: #f8fafc; }}
  .wrap {{ max-width: 1080px; margin: 0 auto; padding: 28px 20px 60px; }}
  header {{ display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 12px; border-bottom: 1px solid #1e293b; padding-bottom: 16px; margin-bottom: 24px; }}
  h1 {{ margin: 0; font-size: 1.5rem; }}
  .summary {{ color: #94a3b8; font-size: 0.95rem; }}
  .card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 12px; padding: 18px 20px; margin-bottom: 20px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; }}
  .card-head h2 {{ margin: 0; font-size: 1.15rem; font-family: ui-monospace, monospace; }}
  .subtitle {{ margin: 4px 0 0; color: #94a3b8; font-size: 0.85rem; }}
  .score-pill {{ background: #1d4ed8; color: #fff; font-weight: 700; font-size: 1.15rem; padding: 6px 14px; border-radius: 999px; font-family: ui-monospace, monospace; }}
  .audio-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-bottom: 14px; }}
  .audio-box {{ background: #1e293b; padding: 10px 12px; border-radius: 8px; }}
  .audio-label {{ font-size: 0.8rem; color: #cbd5e1; margin-bottom: 6px; font-weight: 600; }}
  audio {{ width: 100%; height: 34px; }}
  .missing {{ color: #f87171; font-size: 0.85rem; }}
  .spec-img {{ width: 100%; border-radius: 8px; border: 1px solid #1e293b; margin-bottom: 14px; }}
  .metrics-grid {{ display: grid; gap: 8px; }}
  .metric-row {{ display: grid; grid-template-columns: 95px 1fr 56px; align-items: center; gap: 10px; font-size: 0.85rem; }}
  .metric-label {{ color: #cbd5e1; }}
  .bar-track {{ height: 8px; background: #1e293b; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: linear-gradient(90deg, #38bdf8, #818cf8); border-radius: 999px; }}
  .metric-val {{ text-align: right; font-family: ui-monospace, monospace; color: #e2e8f0; }}
</style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{html.escape(title)}</h1>
      <div class="summary">Tasks: <strong>{len(entries)}</strong> · Mean Reward: <strong>{mean_reward:.4f}</strong></div>
    </header>
    {"".join(cards_html)}
  </div>
</body>
</html>
"""
    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(doc, encoding="utf-8")
    return output_html


def collect_harbor_job_entries(job_dir: Path, tasks_dir: Path) -> list[ComparisonEntry]:
    """Discover trial outputs inside a Harbor job directory and match against tasks_dir."""
    entries: list[ComparisonEntry] = []
    # Harbor saves each trial as <job_dir>/<task_name>__<hash>/verifier/reward.json
    for reward_file in sorted(job_dir.rglob("reward.json")):
        if reward_file.parent.name != "verifier":
            continue
        trial_dir = reward_file.parent.parent
        result_file = trial_dir / "result.json"
        dir_task_id = trial_dir.name.split("__")[0]
        raw_task_id = dir_task_id
        agent_label = trial_dir.name
        if result_file.exists():
            try:
                res_data = json.loads(result_file.read_text(encoding="utf-8"))
                raw_task_id = res_data.get("task_name", dir_task_id) or dir_task_id
                agent_info = res_data.get("agent_info") or {}
                model_info = agent_info.get("model_info") or {}
                agent_name = agent_info.get("name", "")
                model_name = model_info.get("name", "")
                agent_label = f"{agent_name} ({model_name})" if model_name else agent_name or trial_dir.name
            except Exception:
                pass

        slug = raw_task_id.split("/")[-1]
        candidates = [
            dir_task_id,
            slug,
            slug.replace("-", "_"),
            raw_task_id,
            raw_task_id.replace("-", "_"),
        ]
        target_wav: Path | None = None
        resolved_task_id = dir_task_id
        for cand in candidates:
            probe = tasks_dir / cand / "tests" / "reference" / "target.wav"
            if probe.exists():
                target_wav = probe
                resolved_task_id = cand
                break
        if target_wav is None:
            continue

        rewards = json.loads(reward_file.read_text(encoding="utf-8"))
        rendered_wav = reward_file.parent / "rendered.wav"
        entries.append(
            ComparisonEntry(
                task_id=resolved_task_id,
                subtitle=agent_label,
                target_wav=target_wav,
                rendered_wav=rendered_wav if rendered_wav.exists() else None,
                rewards=rewards,
            )
        )
    return entries
