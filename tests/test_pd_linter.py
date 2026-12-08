"""Comprehensive anti-cheat and structural tests for the Pure Data static AST linter."""

from __future__ import annotations

from pathlib import Path

import pytest

from sound_design_bench.engines.base import PatchBudget
from sound_design_bench.engines.puredata import PureDataAdapter

SEED_DIR = Path(__file__).resolve().parent.parent / "seed_tasks"
STARTER_PD = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "sound_design_bench"
    / "assets"
    / "pd_starter_template.pd"
)


def _write_submission(tmp_path: Path, pd_text: str) -> Path:
    (tmp_path / "submission.pd").write_text(pd_text, encoding="utf-8")
    return tmp_path


def test_all_seed_tasks_and_starter_pass_linter(tmp_path: Path) -> None:
    import shutil

    from sound_design_bench.tasks.schema import load_seed_spec

    adapter = PureDataAdapter()

    # Starter template
    starter_dir = tmp_path / "starter"
    starter_dir.mkdir()
    (starter_dir / "submission.pd").write_text(STARTER_PD.read_text(encoding="utf-8"), encoding="utf-8")
    res = adapter.validate_submission(starter_dir)
    assert res.valid, f"Starter template failed: {res.errors}"

    # All 50 v2 seed tasks: 25 Tier 1 (Pure Data oracles) + 25 Tier 2 (CC0 real-world audio, no oracle)
    spec_paths = sorted(SEED_DIR.glob("*/spec.toml"))
    assert len(spec_paths) == 50
    t1_count = 0
    t2_count = 0
    for spec_path in spec_paths:
        task_dir = spec_path.parent
        spec = load_seed_spec(spec_path)
        assert spec.blind_instruction is True
        if spec.tier == "tier-1":
            t1_count += 1
            assert spec.target_source == "oracle"
            oracle = task_dir / "oracle.pd"
            assert oracle.exists(), f"Missing oracle.pd for {spec.id}"
            sub = tmp_path / spec.id
            sub.mkdir()
            (sub / "submission.pd").write_text(oracle.read_text(encoding="utf-8"), encoding="utf-8")
            if (task_dir / "subpatches").exists():
                shutil.copytree(task_dir / "subpatches", sub / "subpatches")
            res = adapter.validate_submission(sub)
            assert res.valid, f"{spec.id} oracle failed validation: {res.errors}"
            assert res.stats["object_count"] > 0
        else:
            t2_count += 1
            assert spec.tier == "tier-2"
            assert spec.target_source == "file"
            assert not (task_dir / "oracle.pd").exists(), f"Tier 2 task {spec.id} must not have oracle.pd"
            assert (task_dir / "target.flac").exists(), f"Missing target.flac for {spec.id}"
            assert spec.source is not None, f"Missing [source] provenance for {spec.id}"
            assert spec.source.license in {"CC0-1.0", "Public Domain"}
    assert t1_count == 25
    assert t2_count == 25


@pytest.mark.parametrize(
    "banned_obj",
    [
        "readsf~ 2",
        "writesf~ 2",
        "soundfiler",
        "text define foo",
        "textfile",
        "qlist",
        "file define foo",
        "savestate",
        "pdcontrol",
        "shell",
        "system",
        "netsend",
        "netreceive 3000",
        "declare -lib zexy",
        "import cyclone",
        "namecanvas mycv",
        "dac~",
        "adc~",
    ],
)
def test_banned_objects_are_rejected(tmp_path: Path, banned_obj: str) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        f"#X obj 20 80 {banned_obj};\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("banned" in e.lower() for e in res.errors)


def test_dynamic_canvas_patching_is_rejected(tmp_path: Path) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X msg 20 80 \\; pd-submission.pd obj 10 10 readsf~;\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("forbidden" in e.lower() for e in res.errors)


def test_driver_symbol_tampering_is_rejected(tmp_path: Path) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 80 osc~ 440;\n"
        "#X obj 20 120 tabwrite~ _sdb_L;\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("_sdb_l" in e.lower() or "forbidden target" in e.lower() for e in res.errors)


def test_inline_array_pcm_smuggling_is_rejected(tmp_path: Path) -> None:
    floats = " ".join(["0.1"] * 600)
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 60 array define mywav 600;\n"
        f"#A 0 {floats};\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("array float count" in e.lower() for e in res.errors)


def test_message_literal_smuggling_is_rejected(tmp_path: Path) -> None:
    nums = " ".join(["1"] * 2200)
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        f"#X msg 20 80 {nums};\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("numeric literal count" in e.lower() for e in res.errors)


def test_oversized_patch_is_rejected(tmp_path: Path) -> None:
    padding = "a" * 140_000
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        f"#X text 20 60 {padding};\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("exceeds limit" in e.lower() for e in res.errors)


def test_path_traversal_and_wav_reference_rejected(tmp_path: Path) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X msg 20 80 open ../target.wav;\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("forbidden" in e.lower() for e in res.errors)


def test_unknown_external_object_is_rejected(tmp_path: Path) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 80 my_secret_external~ 440;\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert not res.valid
    assert any("unapproved" in e.lower() for e in res.errors)


def test_valid_subpatch_abstraction_is_accepted(tmp_path: Path) -> None:
    sub_dir = tmp_path / "subpatches"
    sub_dir.mkdir()
    (sub_dir / "my_osc.pd").write_text(
        "#N canvas 0 0 300 200 10;\n"
        "#X obj 20 20 osc~ 220;\n"
        "#X obj 20 80 outlet~;\n"
        "#X connect 0 0 1 0;\n",
        encoding="utf-8",
    )
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 80 my_osc;\n"
        "#X obj 20 180 outlet~;\n"
        "#X obj 120 180 outlet~;\n"
        "#X connect 1 0 2 0;\n"
        "#X connect 1 0 3 0;\n"
    )
    res = PureDataAdapter().validate_submission(_write_submission(tmp_path, pd_text))
    assert res.valid, f"Valid subpatch rejected: {res.errors}"
    assert res.stats["subpatch_files"] == 1


def test_missing_outlet_and_oom_array_are_rejected(tmp_path: Path) -> None:
    pd_text = (
        "#N canvas 0 0 450 300 10;\n"
        "#X obj 20 20 inlet;\n"
        "#X obj 20 60 array define huge 500000;\n"
        "#X obj 20 180 outlet~;\n"
    )
    res = PureDataAdapter().validate_submission(
        _write_submission(tmp_path, pd_text),
        budget=PatchBudget(max_array_total_samples=262_144),
    )
    assert not res.valid
    assert any("outlet~" in e.lower() for e in res.errors)
    assert any("array samples" in e.lower() for e in res.errors)
