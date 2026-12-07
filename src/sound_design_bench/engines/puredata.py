"""Pure Data (pd-vanilla) AST anti-cheat linter and synchronous batch renderer."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from sound_design_bench.engines.base import (
    EngineAdapter,
    PatchBudget,
    RenderResult,
    ValidationResult,
)
from sound_design_bench.engines.pd_vanilla_objects import (
    ALLOWED_PD_VANILLA_OBJECTS,
    BANNED_AUDIO_EXTENSIONS,
    BANNED_MSG_SELECTORS,
    BANNED_PD_OBJECTS,
    NAMED_TARGET_OBJECTS,
)

_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_SUBPATCH_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass
class PdRecord:
    """Single semicolon-terminated Pure Data patch record."""

    kind: str  # e.g. "#N", "#X", "#A"
    tokens: list[str]
    line_no: int


@dataclass
class PdFileAudit:
    """Per-file structural counts extracted by the static AST parser."""

    object_count: int = 0
    array_floats: int = 0
    numeric_literals: int = 0
    array_total_samples: int = 0
    top_level_inlets: int = 0
    top_level_audio_outlets: int = 0
    unique_obj_types: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def parse_pd_records(text: str) -> tuple[list[PdRecord], list[str]]:
    """Parse Pd patch text into semicolon-terminated records.

    Handles escaped characters (``\\;``, ``\\,``, ``\\$``) and multi-line records.
    """
    records: list[PdRecord] = []
    errors: list[str] = []

    current_tokens: list[str] = []
    buf: list[str] = []
    record_start_line = 1
    line_no = 1
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        if ch == "\r":
            i += 1
            continue

        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            # Preserve escape sequence in token so linter sees \; distinctly.
            if not buf and not current_tokens:
                record_start_line = line_no
            buf.append("\\")
            buf.append(nxt)
            if nxt == "\n":
                line_no += 1
            i += 2
            continue

        if ch == ";":
            if buf:
                current_tokens.append("".join(buf))
                buf = []
            if current_tokens:
                records.append(
                    PdRecord(
                        kind=current_tokens[0],
                        tokens=current_tokens,
                        line_no=record_start_line,
                    )
                )
                current_tokens = []
            i += 1
            continue

        if ch in (" ", "\t", "\n"):
            if buf:
                current_tokens.append("".join(buf))
                buf = []
            if ch == "\n":
                line_no += 1
            i += 1
            continue

        if not buf and not current_tokens:
            record_start_line = line_no
        buf.append(ch)
        i += 1

    if buf:
        current_tokens.append("".join(buf))
    if current_tokens:
        errors.append(
            f"Unterminated Pd record starting at line {record_start_line} (missing ';')."
        )

    return records, errors


def _is_number(token: str) -> bool:
    return bool(_NUMBER_RE.match(token))


def _is_forbidden_target(target: str) -> bool:
    low = target.strip().lower()
    if low == "pd" or low.startswith("pd-") or low.startswith("pd_"):
        return True
    if low == "_sdb" or low.startswith("_sdb"):
        return True
    return False


def _has_forbidden_path_or_ext(token: str) -> str | None:
    # Ignore pure numeric tokens and standard Pd math operators like / or /~
    if token in {"/", "/~", "\\,", "\\;"}:
        return None
    low = token.lower()
    # Path traversal or absolute/home paths
    if ".." in token or token.startswith("~/") or token.startswith("/"):
        return f"Forbidden path token '{token}'"
    if "/" in token and not _is_number(token):
        return f"Forbidden path separator in token '{token}'"
    # Backslash other than Pd's documented escapes (\; \, \$ \ )
    if "\\" in token:
        cleaned = re.sub(r"\\[;,$ ]", "", token)
        if "\\" in cleaned:
            return f"Forbidden backslash path/escape in token '{token}'"
    for ext in BANNED_AUDIO_EXTENSIONS:
        if low.endswith(ext) or (ext in low and not low.startswith("$")):
            return f"Forbidden external/audio file reference '{token}'"
    return None


def _audit_single_pd_file(
    file_path: Path,
    *,
    is_root: bool,
    allowed_abstractions: set[str],
) -> PdFileAudit:
    audit = PdFileAudit()
    label = file_path.name

    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        audit.errors.append(f"{label}: unable to read file: {exc}")
        return audit

    if b"\x00" in raw_bytes:
        audit.errors.append(f"{label}: binary null bytes detected in patch file.")
        return audit

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        audit.errors.append(f"{label}: invalid UTF-8 encoding: {exc}")
        return audit

    records, parse_errors = parse_pd_records(text)
    for err in parse_errors:
        audit.errors.append(f"{label}: {err}")

    if not records:
        audit.errors.append(f"{label}: empty patch file.")
        return audit

    if records[0].kind != "#N" or len(records[0].tokens) < 2 or records[0].tokens[1] != "canvas":
        audit.errors.append(
            f"{label}: patch must start with '#N canvas ...;' (found '{' '.join(records[0].tokens[:2])}')."
        )

    canvas_depth = 0

    for rec in records:
        toks = rec.tokens
        if rec.kind == "#N":
            if len(toks) >= 2 and toks[1] == "canvas":
                canvas_depth += 1
            elif len(toks) >= 2 and toks[1] == "struct":
                audit.errors.append(
                    f"{label}:{rec.line_no}: '#N struct' data structures are not permitted."
                )
            continue

        if rec.kind == "#A":
            # Inline array literal: #A <start_index> <v0> <v1> ...;
            values = toks[2:] if len(toks) >= 2 else []
            float_count = sum(1 for v in values if _is_number(v))
            audit.array_floats += float_count
            audit.numeric_literals += float_count
            continue

        if rec.kind != "#X":
            audit.errors.append(f"{label}:{rec.line_no}: unsupported record header '{rec.kind}'.")
            continue

        if len(toks) < 2:
            audit.errors.append(f"{label}:{rec.line_no}: malformed '#X' record.")
            continue

        rec_type = toks[1]

        if rec_type == "restore":
            # #X restore x y pd <subpatch_name> OR #X restore x y graph
            if len(toks) >= 5 and toks[4] == "pd":
                sub_name = toks[5] if len(toks) >= 6 else ""
                if sub_name and _is_forbidden_target(sub_name):
                    audit.errors.append(
                        f"{label}:{rec.line_no}: forbidden subpatch name '{sub_name}'."
                    )
            canvas_depth = max(0, canvas_depth - 1)
            continue

        if rec_type == "text":
            # Comments are inert, ignore.
            continue

        if rec_type in {"connect", "coords", "f", "floatatom", "symbolatom", "listbox", "scalar"}:
            continue

        if rec_type == "array":
            # #X array <name> <size> <type> <flags>
            if len(toks) >= 4:
                arr_name = toks[2]
                if _is_forbidden_target(arr_name):
                    audit.errors.append(
                        f"{label}:{rec.line_no}: forbidden array name '{arr_name}'."
                    )
                if _is_number(toks[3]):
                    size = int(float(toks[3]))
                    if size < 0:
                        audit.errors.append(f"{label}:{rec.line_no}: negative array size.")
                    else:
                        audit.array_total_samples += size
            continue

        if rec_type == "msg":
            # #X msg <x> <y> <payload...>
            payload = toks[4:]
            for idx, tok in enumerate(payload):
                if _is_number(tok):
                    audit.numeric_literals += 1
                path_err = _has_forbidden_path_or_ext(tok)
                if path_err:
                    audit.errors.append(f"{label}:{rec.line_no}: {path_err} in message box.")
                # Check internal message dispatch (\; <target> <selector> ...)
                if tok == "\\;" or tok.endswith("\\;"):
                    if idx + 1 < len(payload):
                        target = payload[idx + 1]
                        if _is_forbidden_target(target):
                            audit.errors.append(
                                f"{label}:{rec.line_no}: forbidden message target '{target}' after '\\;'."
                            )
                    if idx + 2 < len(payload):
                        selector = payload[idx + 2].lower()
                        if selector in BANNED_MSG_SELECTORS:
                            audit.errors.append(
                                f"{label}:{rec.line_no}: forbidden dynamic/control selector '{selector}' after '\\;'."
                            )
                # Also catch inline \; attached to tokens like \;pd or \;pd-foo
                if "\\;" in tok and tok != "\\;":
                    audit.errors.append(
                        f"{label}:{rec.line_no}: embedded '\\;' token '{tok}' is forbidden in messages."
                    )
            continue

        if rec_type == "obj":
            # #X obj <x> <y> <obj_name> [args...]
            if len(toks) < 5:
                audit.errors.append(f"{label}:{rec.line_no}: malformed '#X obj' record.")
                continue

            obj_name = toks[4]
            obj_args = toks[5:]
            audit.object_count += 1
            audit.unique_obj_types.add(obj_name)

            # Check path traversal / extensions on object name and all args
            for check_tok in [obj_name, *obj_args]:
                path_err = _has_forbidden_path_or_ext(check_tok)
                if path_err:
                    audit.errors.append(f"{label}:{rec.line_no}: {path_err} in '[{obj_name}]'.")

            if obj_name in BANNED_PD_OBJECTS:
                hint = (
                    " Use [outlet~] instead of [dac~]."
                    if obj_name == "dac~"
                    else ""
                )
                audit.errors.append(
                    f"{label}:{rec.line_no}: banned object '[{obj_name}]'.{hint}"
                )
                continue

            if obj_name not in ALLOWED_PD_VANILLA_OBJECTS and obj_name not in allowed_abstractions:
                audit.errors.append(
                    f"{label}:{rec.line_no}: unapproved/external object '[{obj_name}]' "
                    "(only Pd-vanilla built-ins and validated subpatches/ abstractions are allowed)."
                )
                continue

            # Track top-level interface on submission.pd
            if is_root and canvas_depth == 1:
                if obj_name == "inlet":
                    audit.top_level_inlets += 1
                elif obj_name == "outlet~":
                    audit.top_level_audio_outlets += 1

            # Guard named targets (send/receive/array/delay/table) against driver interference
            if obj_name in NAMED_TARGET_OBJECTS and obj_args:
                target = obj_args[0]
                if _is_forbidden_target(target):
                    audit.errors.append(
                        f"{label}:{rec.line_no}: forbidden target '{target}' in '[{obj_name}]'."
                    )
                if obj_name == "table" and len(obj_args) >= 2 and _is_number(obj_args[1]):
                    audit.array_total_samples += max(0, int(float(obj_args[1])))

            # Guard [array define <name> <size>] and other [array <subcmd> <name>]
            if obj_name == "array":
                subcmd = obj_args[0].lower() if obj_args else ""
                if subcmd in {"read", "write"}:
                    audit.errors.append(
                        f"{label}:{rec.line_no}: file I/O subcommand 'array {subcmd}' is forbidden."
                    )
                if len(obj_args) >= 2:
                    # Skip flags like -k (keep contents)
                    non_flag_args = [a for a in obj_args[1:] if not a.startswith("-")]
                    if non_flag_args:
                        arr_name = non_flag_args[0]
                        if _is_forbidden_target(arr_name):
                            audit.errors.append(
                                f"{label}:{rec.line_no}: forbidden array name '{arr_name}'."
                            )
                        if subcmd == "define" and len(non_flag_args) >= 2 and _is_number(non_flag_args[1]):
                            audit.array_total_samples += max(0, int(float(non_flag_args[1])))

            # Guard [clone] so it can only clone allowed vanilla objects or validated abstractions
            if obj_name == "clone":
                # [clone [-s N] [-x] <abstraction> <n_copies> ...]
                non_flag_args = [a for a in obj_args if not a.startswith("-")]
                cloned_target = None
                for a in non_flag_args:
                    if not _is_number(a):
                        cloned_target = a
                        break
                if cloned_target is None:
                    audit.errors.append(f"{label}:{rec.line_no}: malformed '[clone]' object.")
                elif cloned_target in BANNED_PD_OBJECTS or (
                    cloned_target not in ALLOWED_PD_VANILLA_OBJECTS
                    and cloned_target not in allowed_abstractions
                ):
                    audit.errors.append(
                        f"{label}:{rec.line_no}: '[clone]' targets unapproved object '{cloned_target}'."
                    )

            continue

        audit.errors.append(f"{label}:{rec.line_no}: unsupported '#X {rec_type}' record.")

    if canvas_depth != 1:
        audit.errors.append(
            f"{label}: unbalanced '#N canvas' / '#X restore' nesting (final depth={canvas_depth}, expected 1)."
        )

    if is_root:
        if audit.top_level_inlets < 1:
            audit.errors.append(
                f"{label}: missing top-level control [inlet] (must expose 1 [inlet] for t=0 trigger bang)."
            )
        elif audit.top_level_inlets > 1:
            audit.warnings.append(
                f"{label}: exposes {audit.top_level_inlets} top-level [inlet]s; only inlet 0 receives the t=0 bang."
            )
        if audit.top_level_audio_outlets < 2:
            audit.errors.append(
                f"{label}: requires 2 top-level stereo [outlet~] objects (found {audit.top_level_audio_outlets})."
            )
        elif audit.top_level_audio_outlets > 2:
            audit.warnings.append(
                f"{label}: exposes {audit.top_level_audio_outlets} [outlet~] objects; only outlets 0 (L) and 1 (R) are recorded."
            )

    return audit


def build_driver_patch(duration_sec: float, sample_rate: int, output_filename: str = "_sdb_out.wav") -> str:
    """Generate a trusted synchronous Pd batch capture harness patch."""
    n_samples = max(1, round(duration_sec * sample_rate))
    # Give Pd a small logical-time margin after tabwrite~ completes filling N samples
    delay_ms = int(round(duration_sec * 1000.0)) + 50
    lines = [
        "#N canvas 0 0 700 450 10;",
        f"#X obj 20 20 array define _sdb_L {n_samples};",
        f"#X obj 260 20 array define _sdb_R {n_samples};",
        "#X obj 20 60 loadbang;",
        "#X obj 20 95 t b b b b;",
        "#X msg 260 130 \\; pd dsp 1;",
        "#X obj 20 170 submission;",
        "#X obj 20 220 tabwrite~ _sdb_L;",
        "#X obj 180 220 tabwrite~ _sdb_R;",
        f"#X obj 20 270 delay {delay_ms};",
        "#X obj 20 310 t b b;",
        f"#X msg 120 350 write -wave -bytes 4 -r {sample_rate} {output_filename} _sdb_L _sdb_R;",
        "#X obj 120 390 soundfiler;",
        "#X msg 20 390 \\; pd quit;",
        # Connections (trigger fires right-to-left: outlet 3 -> 2 -> 1 -> 0)
        "#X connect 2 0 3 0;",
        "#X connect 3 3 4 0;",  # 1st: turn DSP on
        "#X connect 3 2 6 0;",  # 2nd: arm tabwrite~ L
        "#X connect 3 2 7 0;",  # 2nd: arm tabwrite~ R
        "#X connect 3 1 5 0;",  # 3rd: trigger [submission] inlet at sample 0
        "#X connect 3 0 8 0;",  # 4th: schedule write + quit after duration_ms + 50
        "#X connect 5 0 6 0;",  # submission L -> tabwrite~ L
        "#X connect 5 1 7 0;",  # submission R -> tabwrite~ R
        "#X connect 8 0 9 0;",  # delay -> trigger write & quit
        "#X connect 9 1 10 0;",  # write message -> soundfiler
        "#X connect 10 0 11 0;",
        "#X connect 9 0 12 0;",  # quit Pd cleanly
    ]
    return "\n".join(lines) + "\n"


class PureDataAdapter(EngineAdapter):
    """Pure Data (pd-vanilla) engine adapter with static AST auditing and offline rendering."""

    name = "puredata"
    submission_filename = "submission.pd"

    def __init__(self, pd_binary: str = "pd") -> None:
        self.pd_binary = pd_binary

    def _collect_submission_files(self, submission_dir: Path) -> tuple[Path | None, list[Path], list[str]]:
        errors: list[str] = []
        root_file = submission_dir / self.submission_filename
        if not root_file.exists():
            return None, [], [f"Missing required submission file: {self.submission_filename}"]
        if root_file.is_symlink() or not root_file.is_file():
            return None, [], [f"{self.submission_filename} must be a regular file (symlinks disallowed)."]

        subpatches: list[Path] = []
        sub_dir = submission_dir / "subpatches"
        if sub_dir.exists():
            if sub_dir.is_symlink() or not sub_dir.is_dir():
                errors.append("subpatches/ must be a regular directory.")
            else:
                for entry in sorted(sub_dir.iterdir()):
                    if entry.is_symlink():
                        errors.append(f"Symlink disallowed in subpatches/: {entry.name}")
                        continue
                    if entry.is_dir():
                        errors.append(f"Nested directories disallowed in subpatches/: {entry.name}")
                        continue
                    if entry.suffix != ".pd":
                        errors.append(f"Only .pd files are allowed in subpatches/ (found '{entry.name}').")
                        continue
                    if not _SUBPATCH_NAME_RE.match(entry.stem):
                        errors.append(
                            f"Invalid subpatch filename '{entry.name}' (use alphanumeric, '_', '-' only)."
                        )
                        continue
                    if _is_forbidden_target(entry.stem) or entry.stem == "submission":
                        errors.append(f"Reserved subpatch name '{entry.stem}' is disallowed.")
                        continue
                    subpatches.append(entry)

        return root_file, subpatches, errors

    def validate_submission(
        self, submission_dir: Path, budget: PatchBudget | None = None
    ) -> ValidationResult:
        budget = budget or PatchBudget()
        root_file, subpatches, errors = self._collect_submission_files(submission_dir)
        warnings: list[str] = []

        if root_file is None:
            return ValidationResult(
                valid=False,
                errors=errors,
                warnings=warnings,
                stats={
                    "bytes": 0,
                    "object_count": 0,
                    "array_floats": 0,
                    "numeric_literals": 0,
                    "array_total_samples": 0,
                    "subpatch_files": 0,
                    "unique_obj_types": 0,
                },
            )

        if len(subpatches) > budget.max_subpatch_files:
            errors.append(
                f"Too many subpatch files: {len(subpatches)} > limit {budget.max_subpatch_files}."
            )

        allowed_abstractions = {p.stem for p in subpatches}
        all_files = [root_file, *subpatches]
        total_bytes = sum(p.stat().st_size for p in all_files)

        total_objects = 0
        total_array_floats = 0
        total_numeric_literals = 0
        total_array_samples = 0
        unique_objs: set[str] = set()

        for idx, pd_path in enumerate(all_files):
            audit = _audit_single_pd_file(
                pd_path,
                is_root=(idx == 0),
                allowed_abstractions=allowed_abstractions,
            )
            errors.extend(audit.errors)
            warnings.extend(audit.warnings)
            total_objects += audit.object_count
            total_array_floats += audit.array_floats
            total_numeric_literals += audit.numeric_literals
            total_array_samples += audit.array_total_samples
            unique_objs.update(audit.unique_obj_types)

        if total_bytes > budget.max_total_bytes:
            errors.append(
                f"Patch total size {total_bytes} bytes exceeds limit {budget.max_total_bytes} bytes."
            )
        if total_objects > budget.max_objects:
            errors.append(
                f"Patch object count {total_objects} exceeds limit {budget.max_objects}."
            )
        if total_array_floats > budget.max_array_floats:
            errors.append(
                f"Inline #A array float count {total_array_floats} exceeds limit {budget.max_array_floats} (anti-PCM-smuggling cap)."
            )
        if total_numeric_literals > budget.max_numeric_literals:
            errors.append(
                f"Numeric literal count {total_numeric_literals} exceeds limit {budget.max_numeric_literals}."
            )
        if total_array_samples > budget.max_array_total_samples:
            errors.append(
                f"Total allocated array samples {total_array_samples} exceeds limit {budget.max_array_total_samples}."
            )

        stats = {
            "bytes": total_bytes,
            "object_count": total_objects,
            "array_floats": total_array_floats,
            "numeric_literals": total_numeric_literals,
            "array_total_samples": total_array_samples,
            "subpatch_files": len(subpatches),
            "unique_obj_types": len(unique_objs),
        }
        return ValidationResult(
            valid=(len(errors) == 0),
            errors=errors,
            warnings=warnings,
            stats=stats,
        )

    def render(
        self,
        submission_dir: Path,
        output_wav: Path,
        duration_sec: float,
        sample_rate: int = 48_000,
        timeout_sec: float = 30.0,
        budget: PatchBudget | None = None,
        subtype: str = "FLOAT",
    ) -> RenderResult:
        t0 = time.perf_counter()
        validation = self.validate_submission(submission_dir, budget=budget)
        if not validation.valid:
            return RenderResult(
                success=False,
                output_wav=output_wav,
                duration_sec=duration_sec,
                sample_rate=sample_rate,
                elapsed_sec=time.perf_counter() - t0,
                error="Validation failed: " + "; ".join(validation.errors),
            )

        if shutil.which(self.pd_binary) is None:
            return RenderResult(
                success=False,
                output_wav=output_wav,
                duration_sec=duration_sec,
                sample_rate=sample_rate,
                elapsed_sec=time.perf_counter() - t0,
                error=f"Pure Data binary '{self.pd_binary}' not found on PATH.",
            )

        expected_samples = max(1, round(duration_sec * sample_rate))
        root_file, subpatches, _ = self._collect_submission_files(submission_dir)
        assert root_file is not None

        with tempfile.TemporaryDirectory(prefix="sdb_pd_sandbox_") as tmp:
            sandbox = Path(tmp)
            shutil.copy2(root_file, sandbox / "submission.pd")
            sub_sandbox = sandbox / "subpatches"
            sub_sandbox.mkdir()
            for sp in subpatches:
                shutil.copy2(sp, sub_sandbox / sp.name)

            driver_path = sandbox / "_sdb_driver.pd"
            raw_out_path = sandbox / "_sdb_out.wav"
            driver_path.write_text(
                build_driver_patch(duration_sec, sample_rate, raw_out_path.name),
                encoding="utf-8",
            )

            cmd = [
                self.pd_binary,
                "-nogui",
                "-batch",
                "-noaudio",
                "-noprefs",
                "-nostdpath",
                "-r",
                str(sample_rate),
                "-path",
                str(sandbox),
                "-path",
                str(sub_sandbox),
                str(driver_path),
            ]

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=sandbox,
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=(exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")),
                    stderr=(exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")),
                    elapsed_sec=time.perf_counter() - t0,
                    error=f"Pure Data render timed out after {timeout_sec}s.",
                )

            if proc.returncode != 0:
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error=f"Pure Data exited with non-zero code {proc.returncode}.",
                )

            if not raw_out_path.exists():
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error="Pure Data completed but produced no output WAV.",
                )

            try:
                audio, sr = sf.read(raw_out_path, dtype="float64", always_2d=True)
            except Exception as exc:
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error=f"Failed to read rendered WAV: {exc}",
                )

            if sr != sample_rate:
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error=f"Unexpected rendered sample rate {sr} (expected {sample_rate}).",
                )

            if audio.shape != (expected_samples, 2):
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error=f"Unexpected rendered shape {audio.shape} (expected {(expected_samples, 2)}).",
                )

            if not np.all(np.isfinite(audio)):
                return RenderResult(
                    success=False,
                    output_wav=output_wav,
                    duration_sec=duration_sec,
                    sample_rate=sample_rate,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    elapsed_sec=time.perf_counter() - t0,
                    error="Rendered audio contains NaN or Inf values.",
                )

            output_wav.parent.mkdir(parents=True, exist_ok=True)
            if subtype == "PCM_24":
                sf.write(output_wav, np.clip(audio, -1.0, 1.0), sample_rate, subtype="PCM_24")
            else:
                sf.write(output_wav, audio.astype(np.float32), sample_rate, subtype=subtype)

            return RenderResult(
                success=True,
                output_wav=output_wav,
                duration_sec=duration_sec,
                sample_rate=sample_rate,
                stdout=proc.stdout,
                stderr=proc.stderr,
                elapsed_sec=time.perf_counter() - t0,
            )
