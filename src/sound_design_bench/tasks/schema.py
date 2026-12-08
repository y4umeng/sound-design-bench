"""Pydantic schemas for seed_tasks/<id>/spec.toml and Harbor 1.4 task compilation."""

from __future__ import annotations

import tomllib
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sound_design_bench.engines.base import PatchBudget


class NetworkProfile(StrEnum):
    """Harbor network policy presets for compiled tasks."""

    PORTABLE = "portable"
    OFFLINE_VERIFIER = "offline-verifier"
    STRICT_OFFLINE = "strict-offline"
    ALLOWLIST = "allowlist"


class SourceProvenance(BaseModel):
    """License and origin provenance for externally sourced Tier 2 audio clips."""

    repository: str
    original_file: str
    url: str
    license: str
    author: str = ""
    trim_start_sec: float = 0.0
    notes: str = ""


class SeedTaskSpec(BaseModel):
    """Authoring specification stored in seed_tasks/<task_id>/spec.toml."""

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str
    description: str
    tier: Literal["tier-1", "tier-2"]
    difficulty: Literal["easy", "medium", "hard"]
    engine: str = "puredata"
    duration_sec: float = Field(gt=0.2, le=30.0)
    sample_rate: int = 48_000
    target_source: Literal["oracle", "generator", "file"] = "oracle"
    blind_instruction: bool = True
    tags: list[str] = Field(default_factory=list)
    hints: list[str] = Field(default_factory=list)
    agent_timeout_sec: float = 1800.0
    verifier_timeout_sec: float = 120.0
    budget: PatchBudget = Field(default_factory=PatchBudget)
    source: SourceProvenance | None = None

    @property
    def harbor_slug(self) -> str:
        """Harbor package name slug (lowercase alphanumeric and hyphens)."""
        return self.id.replace("_", "-")


def load_seed_spec(spec_path: Path) -> SeedTaskSpec:
    """Parse and validate a seed task spec.toml file."""
    data = tomllib.loads(spec_path.read_text(encoding="utf-8"))
    return SeedTaskSpec.model_validate(data)
