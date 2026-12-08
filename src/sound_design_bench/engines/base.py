"""Engine-agnostic abstraction for audio synthesis engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel, Field


class PatchBudget(BaseModel):
    """Static complexity and anti-smuggling limits enforced on submissions."""

    max_total_bytes: int = Field(default=131_072, ge=1)
    max_objects: int = Field(default=400, ge=1)
    max_array_floats: int = Field(default=512, ge=0)
    max_numeric_literals: int = Field(default=2_048, ge=0)
    max_array_total_samples: int = Field(default=262_144, ge=0)
    max_subpatch_files: int = Field(default=12, ge=0)


class ValidationResult(BaseModel):
    """Outcome of statically auditing a submitted patch."""

    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)


class RenderResult(BaseModel):
    """Outcome of rendering a validated patch offline."""

    success: bool
    output_wav: Path
    duration_sec: float
    sample_rate: int
    stdout: str = ""
    stderr: str = ""
    elapsed_sec: float = 0.0
    error: str | None = None


class EngineAdapter(ABC):
    """Abstract interface implemented by each synthesis engine (Pure Data, Vital, etc.)."""

    name: str
    submission_filename: str

    @abstractmethod
    def validate_submission(
        self, submission_dir: Path, budget: PatchBudget | None = None
    ) -> ValidationResult:
        """Statically audit a submission directory before execution."""

    @abstractmethod
    def render(
        self,
        submission_dir: Path,
        output_wav: Path,
        duration_sec: float,
        sample_rate: int = 48_000,
        timeout_sec: float = 30.0,
        budget: PatchBudget | None = None,
    ) -> RenderResult:
        """Validate and render a submission in an isolated sandbox to a stereo WAV."""
