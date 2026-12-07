"""Integration tests for the offline Pure Data synchronous batch renderer."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from sound_design_bench.engines.puredata import PureDataAdapter


def test_renderer_sample_zero_alignment_and_stereo_separation(tmp_path: Path) -> None:
    # Left channel: 440 Hz cosine starting at t=0; Right channel: 880 Hz cosine scaled by 0.5
    (tmp_path / "submission.pd").write_text(
        "#N canvas 0 0 500 320 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X msg 20 60 1 0 \\, 1 200 0;\n"
        "#X obj 20 100 vline~;\n"
        "#X obj 160 100 osc~ 440;\n"
        "#X obj 280 100 osc~ 880;\n"
        "#X obj 160 150 *~;\n"
        "#X obj 280 150 *~ 0.5;\n"
        "#X obj 280 190 *~;\n"
        "#X obj 160 240 outlet~;\n"
        "#X obj 280 240 outlet~;\n"
        "#X connect 0 0 1 0;\n"
        "#X connect 1 0 2 0;\n"
        "#X connect 3 0 5 0;\n"
        "#X connect 2 0 5 1;\n"
        "#X connect 4 0 6 0;\n"
        "#X connect 6 0 7 0;\n"
        "#X connect 2 0 7 1;\n"
        "#X connect 5 0 8 0;\n"
        "#X connect 7 0 9 0;\n",
        encoding="utf-8",
    )

    out_wav = tmp_path / "out.wav"
    res = PureDataAdapter().render(
        submission_dir=tmp_path,
        output_wav=out_wav,
        duration_sec=0.25,
        sample_rate=48_000,
    )
    assert res.success, f"Render failed: {res.error} {res.stderr}"
    assert out_wav.exists()

    audio, sr = sf.read(out_wav, dtype="float64", always_2d=True)
    assert sr == 48_000
    assert audio.shape == (12_000, 2)
    assert np.all(np.isfinite(audio))
    # Sample 0 must be non-zero (cosine peak near 1.0 on L, 0.5 on R)
    assert abs(audio[0, 0]) > 0.9
    assert abs(audio[0, 1]) > 0.4
    assert abs(np.max(np.abs(audio[:, 0])) - 1.0) < 0.05
    assert abs(np.max(np.abs(audio[:, 1])) - 0.5) < 0.05


def test_renderer_ignores_target_wav_in_workspace(tmp_path: Path) -> None:
    # Even if a target.wav sits next to submission.pd, renderer copies only validated .pd files
    (tmp_path / "target.wav").write_bytes(b"NOT_USED")
    (tmp_path / "submission.pd").write_text(
        "#N canvas 0 0 400 250 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 80 sig~ 0;\n"
        "#X obj 20 160 outlet~;\n"
        "#X obj 120 160 outlet~;\n"
        "#X connect 1 0 2 0;\n"
        "#X connect 1 0 3 0;\n",
        encoding="utf-8",
    )
    out_wav = tmp_path / "silent.wav"
    res = PureDataAdapter().render(tmp_path, out_wav, duration_sec=0.2, sample_rate=48_000)
    assert res.success
    audio, _ = sf.read(out_wav, dtype="float64", always_2d=True)
    assert audio.shape == (9_600, 2)
    assert np.max(np.abs(audio)) == 0.0
