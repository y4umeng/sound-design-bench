"""Optional host-side Audio-LLM rubric judge (never executed inside offline verifier containers)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import BaseModel, Field

RUBRIC_PROMPT = """You are an expert audio mastering and synthesis engineer evaluating how faithfully a synthesized audio clip (Clip B) recreates a reference target sound (Clip A).

Score each dimension from 1 (completely unrelated) to 5 (indistinguishable / studio-grade match) and respond ONLY with valid JSON matching this schema:
{
  "timbre_spectral_balance": <1-5>,
  "pitch_harmonic_content": <1-5>,
  "envelope_rhythm": <1-5>,
  "modulation_spatialization": <1-5>,
  "overall_perceptual_match": <1-5>,
  "critique": "<2-3 concise sentences explaining the main similarities and discrepancies>"
}
"""


class JudgeRubricResult(BaseModel):
    """Structured 1-5 perceptual rubric returned by a host-side Audio-LLM."""

    timbre_spectral_balance: int = Field(ge=1, le=5)
    pitch_harmonic_content: int = Field(ge=1, le=5)
    envelope_rhythm: int = Field(ge=1, le=5)
    modulation_spatialization: int = Field(ge=1, le=5)
    overall_perceptual_match: int = Field(ge=1, le=5)
    critique: str


def judge_audio_pair(
    target_wav: Path,
    rendered_wav: Path,
    *,
    model: str = "gemini-2.5-flash",
) -> JudgeRubricResult:
    """Invoke Gemini native audio judging on a (target, rendered) WAV pair."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "Optional extra 'judge' is not installed. Run `uv sync --extra judge` to enable sdb-judge."
        ) from exc

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY (or GOOGLE_API_KEY) on the host to run sdb-judge.")

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model,
        contents=[
            RUBRIC_PROMPT,
            "Clip A (Target Reference):",
            types.Part.from_bytes(data=target_wav.read_bytes(), mime_type="audio/wav"),
            "Clip B (Synthesized Submission):",
            types.Part.from_bytes(data=rendered_wav.read_bytes(), mime_type="audio/wav"),
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    payload = json.loads(resp.text or "{}")
    return JudgeRubricResult.model_validate(payload)
