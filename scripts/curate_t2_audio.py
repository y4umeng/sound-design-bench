#!/usr/bin/env python3
"""Curate the 25 Tier 2 CC0 / Public Domain real-world seed tasks.

Downloads raw audio clips declared in ``seed_tasks/t2_sources.json``, verifies
strict CC0-1.0 / Public Domain licensing (including programmatic verification
against upstream ``ESC-50/LICENSE`` for any ESC-50 entry), deterministically
preprocesses each clip to 48 kHz 24-bit stereo ``target.flac``, writes blind
``spec.toml`` files (with NO ``oracle.pd``), cleans out obsolete v1 Tier 2 seed
directories, and generates ``ATTRIBUTION.md``.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import urllib.request
from math import gcd
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfilt

from sound_design_bench.tasks.schema import load_seed_spec

ALLOWED_LICENSES = {"CC0-1.0", "Public Domain"}
TARGET_SAMPLE_RATE = 48_000
TARGET_PEAK_DBFS = -1.5
HIGHPASS_HZ = 18.0
ESC50_LICENSE_URL = "https://raw.githubusercontent.com/karolpiczak/ESC-50/master/LICENSE"


def _fetch_bytes(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "sound-design-bench/0.2.0 (CC0 curation script)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _verify_esc50_cc0(entries: list[dict[str, Any]]) -> None:
    """Programmatically assert every karolpiczak/ESC-50 clip is tagged [CC0]."""
    esc_entries = [e for e in entries if e["source"]["repository"] == "karolpiczak/ESC-50"]
    if not esc_entries:
        return
    lic_text = _fetch_bytes(ESC50_LICENSE_URL).decode("utf-8", errors="replace")
    cc0_stems: set[str] = set()
    for line in lic_text.splitlines():
        m = re.match(r"^- \[([^\]]+)\]: .*\[CC0\]\s*$", line.strip())
        if m:
            cc0_stems.add(m.group(1).rsplit(".", 1)[0])
    for entry in esc_entries:
        orig_name = Path(entry["source"]["original_file"]).name
        stem = orig_name.rsplit("-", 1)[0]
        if stem not in cc0_stems:
            raise ValueError(
                f"ESC-50 clip {orig_name!r} (task {entry['id']}) is NOT tagged [CC0] "
                f"in upstream ESC-50 LICENSE!"
            )


def _preprocess_audio(
    raw_bytes: bytes,
    *,
    duration_sec: float,
    trim_start_sec: float,
    fade_in_ms: float,
    fade_out_ms: float,
) -> tuple[np.ndarray, dict[str, float]]:
    """Decode, highpass, resample to 48 kHz stereo, trim, fade, and normalize."""
    with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
        tmp.write(raw_bytes)
        tmp.flush()
        audio, sr = sf.read(tmp.name, dtype="float64", always_2d=True)

    orig_channels = audio.shape[1]
    if sr != TARGET_SAMPLE_RATE:
        g = gcd(TARGET_SAMPLE_RATE, sr)
        audio = resample_poly(
            audio, TARGET_SAMPLE_RATE // g, sr // g, axis=0
        ).astype(np.float64, copy=False)

    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    elif audio.shape[1] > 2:
        audio = audio[:, :2]

    # Remove DC offset and subsonic rumble (<18 Hz)
    sos = butter(2, HIGHPASS_HZ, btype="highpass", fs=TARGET_SAMPLE_RATE, output="sos")
    audio = sosfilt(sos, audio, axis=0)

    n_samples = int(round(duration_sec * TARGET_SAMPLE_RATE))
    start_idx = int(round(trim_start_sec * TARGET_SAMPLE_RATE))
    if start_idx >= len(audio):
        raise ValueError(
            f"trim_start_sec={trim_start_sec} exceeds decoded length {len(audio) / TARGET_SAMPLE_RATE:.2f}s"
        )
    seg = audio[start_idx : start_idx + n_samples]
    if len(seg) < n_samples:
        pad = np.zeros((n_samples - len(seg), 2), dtype=np.float64)
        seg = np.concatenate([seg, pad], axis=0)
    else:
        seg = seg.copy()

    # Raised-cosine boundary fades to guarantee click-free edges
    n_in = min(int(round(fade_in_ms * 1e-3 * TARGET_SAMPLE_RATE)), n_samples // 4)
    n_out = min(int(round(fade_out_ms * 1e-3 * TARGET_SAMPLE_RATE)), n_samples // 4)
    if n_in > 1:
        ramp_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, n_in)))
        seg[:n_in] *= ramp_in[:, None]
    if n_out > 1:
        ramp_out = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, n_out)))
        seg[-n_out:] *= ramp_out[:, None]

    if not np.all(np.isfinite(seg)):
        raise ValueError("Preprocessed audio contains NaN or Inf values")

    peak = float(np.max(np.abs(seg)))
    if peak < 1e-4:
        raise ValueError(f"Preprocessed audio is nearly silent (peak={peak:.2e})")

    target_lin = 10.0 ** (TARGET_PEAK_DBFS / 20.0)
    seg = seg * (target_lin / peak)

    mono = seg.mean(axis=1)
    rms_db = float(20.0 * np.log10(np.sqrt(np.mean(mono**2)) + 1e-12))
    peak_db = float(20.0 * np.log10(float(np.max(np.abs(seg))) + 1e-12))
    side_rms = float(np.sqrt(np.mean((seg[:, 0] - seg[:, 1]) ** 2)))
    mid_rms = float(np.sqrt(np.mean((seg[:, 0] + seg[:, 1]) ** 2)) + 1e-12)
    return seg, {
        "orig_sr": float(sr),
        "orig_channels": float(orig_channels),
        "peak_db": peak_db,
        "rms_db": rms_db,
        "side_ratio": side_rms / mid_rms,
    }


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _format_spec_toml(entry: dict[str, Any]) -> str:
    src = entry["source"]
    tags = ", ".join(_toml_str(t) for t in entry["tags"])
    lines = [
        f"id = {_toml_str(entry['id'])}",
        f"title = {_toml_str(entry['title'])}",
        f"description = {_toml_str(entry['description'])}",
        'tier = "tier-2"',
        f"difficulty = {_toml_str(entry['difficulty'])}",
        'engine = "puredata"',
        f"duration_sec = {float(entry['duration_sec']):.2f}",
        f"sample_rate = {TARGET_SAMPLE_RATE}",
        'target_source = "file"',
        "blind_instruction = true",
        f"tags = [{tags}]",
        "hints = []",
        "",
        "[source]",
        f"repository = {_toml_str(src['repository'])}",
        f"original_file = {_toml_str(src['original_file'])}",
        f"url = {_toml_str(src['url'])}",
        f"license = {_toml_str(src['license'])}",
        f"author = {_toml_str(src.get('author', ''))}",
        f"trim_start_sec = {float(entry.get('trim_start_sec', 0.0)):.2f}",
        f"notes = {_toml_str(src.get('notes', ''))}",
        "",
    ]
    return "\n".join(lines)


def _write_attribution_md(entries: list[dict[str, Any]], out_path: Path) -> None:
    lines = [
        "# Tier 2 Audio Attribution & License Provenance",
        "",
        "All 25 Tier 2 benchmark target sounds in `sound-design-bench` v2 are derived from",
        "free-use **CC0 1.0 Universal (Public Domain)** real-world recordings with **no**",
        "Pure Data ground-truth patches. Although CC0 requires no attribution, we document",
        "exact upstream provenance for transparency and reproducibility.",
        "",
        "All clips are reproducibly fetched and normalized to 48 kHz 24-bit stereo",
        "(`-1.5 dBFS` peak, 18 Hz high-pass, smooth raised-cosine boundary fades) via",
        "`scripts/curate_t2_audio.py` from `seed_tasks/t2_sources.json`.",
        "",
        "| Task ID | Title | Duration | License | Author / Pack | Upstream Source |",
        "| --- | --- | ---: | --- | --- | --- |",
    ]
    for e in entries:
        src = e["source"]
        repo = src["repository"]
        orig = src["original_file"]
        url = src["url"]
        author = src.get("author") or repo
        lines.append(
            f"| `{e['id']}` | {e['title']} | {float(e['duration_sec']):.1f}s "
            f"| `{src['license']}` | {author} | [{repo}]({url}) (`{orig}`) |"
        )
    lines.extend(
        [
            "",
            "## Upstream Repositories",
            "",
            "- **Versilian Community Sample Library (VCSL)** (`sgossner/VCSL`) — CC0 1.0 Universal",
            "- **Stargate Sample Pack** (`stargatedaw/stargate-sample-pack`) — CC0 1.0 Universal",
            "- **Wyzowl SFX Kit** (`wyzowl/sfx-kit`) — CC0 1.0 Universal",
            "- **ESC-50 (CC0-tagged subset only)** (`karolpiczak/ESC-50`) — each selected clip is",
            "  programmatically verified to carry `[CC0]` in the upstream `ESC-50/LICENSE` file.",
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("seed_tasks/t2_sources.json"),
        help="Path to Tier 2 source manifest JSON",
    )
    parser.add_argument(
        "--seed-dir",
        type=Path,
        default=Path("seed_tasks"),
        help="Seed tasks root directory",
    )
    parser.add_argument(
        "--attribution-out",
        type=Path,
        default=Path("ATTRIBUTION.md"),
        help="Output path for generated ATTRIBUTION.md",
    )
    args = parser.parse_args()

    entries: list[dict[str, Any]] = json.loads(args.manifest.read_text(encoding="utf-8"))
    if len(entries) != 25:
        raise ValueError(f"Expected 25 Tier 2 entries in {args.manifest}, got {len(entries)}")

    # Strict license enforcement before downloading anything
    for e in entries:
        lic = e["source"]["license"]
        if lic not in ALLOWED_LICENSES:
            raise ValueError(
                f"Task {e['id']} has disallowed license {lic!r}; allowed={sorted(ALLOWED_LICENSES)}"
            )
    _verify_esc50_cc0(entries)

    # Remove stale Tier 2 directories not in the manifest (e.g. old v1 tasks)
    manifest_ids = {e["id"] for e in entries}
    for existing in sorted(args.seed_dir.glob("t2_*")):
        if existing.is_dir() and existing.name not in manifest_ids:
            print(f"Removing obsolete Tier 2 seed task: {existing}")
            shutil.rmtree(existing)

    print(f"Curating {len(entries)} Tier 2 CC0 real-world seed tasks...")
    stereo_count = 0
    for e in entries:
        tid = e["id"]
        src = e["source"]
        raw = _fetch_bytes(src["url"])
        seg, stats = _preprocess_audio(
            raw,
            duration_sec=float(e["duration_sec"]),
            trim_start_sec=float(e.get("trim_start_sec", 0.0)),
            fade_in_ms=float(e.get("fade_in_ms", 5.0)),
            fade_out_ms=float(e.get("fade_out_ms", 35.0)),
        )
        if stats["side_ratio"] > 0.05:
            stereo_count += 1

        task_dir = args.seed_dir / tid
        if task_dir.exists():
            shutil.rmtree(task_dir)
        task_dir.mkdir(parents=True, exist_ok=True)

        flac_path = task_dir / "target.flac"
        sf.write(str(flac_path), seg, TARGET_SAMPLE_RATE, subtype="PCM_24")

        spec_path = task_dir / "spec.toml"
        spec_path.write_text(_format_spec_toml(e), encoding="utf-8")

        # Round-trip schema validation
        spec = load_seed_spec(spec_path)
        assert spec.tier == "tier-2"
        assert spec.target_source == "file"
        assert spec.source is not None
        assert not (task_dir / "oracle.pd").exists()

        print(
            f"  OK {tid:28s} dur={spec.duration_sec:4.1f}s "
            f"orig={int(stats['orig_sr']):5d}Hz/{int(stats['orig_channels'])}ch "
            f"peak={stats['peak_db']:5.1f}dB rms={stats['rms_db']:5.1f}dB "
            f"side={stats['side_ratio']:.2f} flac={flac_path.stat().st_size // 1024:4d}KB"
        )

    _write_attribution_md(entries, args.attribution_out)
    print(
        f"Curated all {len(entries)} Tier 2 CC0 seed tasks "
        f"({stereo_count} true stereo) and wrote {args.attribution_out}."
    )


if __name__ == "__main__":
    main()
