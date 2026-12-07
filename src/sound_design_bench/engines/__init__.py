"""Engine adapter registry for Sound Design Bench."""

from sound_design_bench.engines.base import (
    EngineAdapter,
    PatchBudget,
    RenderResult,
    ValidationResult,
)
from sound_design_bench.engines.puredata import PureDataAdapter


def get_engine(name: str = "puredata") -> EngineAdapter:
    """Return an instantiated EngineAdapter by engine name."""
    normalized = name.strip().lower()
    if normalized in {"puredata", "pd", "pd-vanilla"}:
        return PureDataAdapter()
    raise ValueError(f"Unsupported engine '{name}'. Available engines: puredata")


__all__ = [
    "EngineAdapter",
    "PatchBudget",
    "PureDataAdapter",
    "RenderResult",
    "ValidationResult",
    "get_engine",
]
