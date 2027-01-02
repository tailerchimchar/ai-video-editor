"""Data models for explainer scripts.

A script is a JSON file with metadata and a list of beats. Each beat has
narration text, an optional LaTeX equation, and a visual specification.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


class VisualType(str, Enum):
    """The rendering backend for a beat's visual."""

    MANIM = "manim"
    BLENDER = "blender"
    IMAGE = "image"  # static PNG/JPG


class VisualSpec(BaseModel):
    """Specification for a beat's visual content."""

    type: VisualType
    scene: str | None = None  # Manim scene class name or Blender script name
    data: str | None = None  # path to simulation data (JSON/CSV)
    image: str | None = None  # path to static image (for IMAGE type)

    @model_validator(mode="after")
    def _validate_fields(self) -> VisualSpec:
        if self.type == VisualType.IMAGE and not self.image:
            raise ValueError("IMAGE visual requires 'image' path")
        if self.type in (VisualType.MANIM, VisualType.BLENDER) and not self.scene:
            raise ValueError(f"{self.type.value} visual requires 'scene' name")
        return self


class Beat(BaseModel):
    """One segment of an explainer Short.

    A beat corresponds to one idea or sentence. The pipeline renders each
    beat's visual, times it to the narration, and concats them.
    """

    narration: str = Field(..., min_length=1, description="Text to speak (TTS input)")
    equation: str | None = Field(None, description="LaTeX equation to display (rendered by Manim)")
    visual: VisualSpec = Field(..., description="How to render this beat's visual")
    duration_override_s: float | None = Field(
        None, ge=1.0, le=30.0, description="Force this beat to a specific duration"
    )


class ExplainerScript(BaseModel):
    """A complete script for one explainer Short.

    The script drives the entire pipeline: TTS, visual rendering, and final
    composition.
    """

    title: str = Field(..., min_length=1, max_length=100)
    channel_name: str | None = Field(None, description="Channel branding (falls back to setting)")
    duration_target_s: float = Field(
        55.0, ge=30.0, le=90.0, description="Target duration in seconds"
    )
    beats: list[Beat] = Field(..., min_length=1)
    music_path: str | None = Field(None, description="Royalty-free music bed")
    music_volume: float = Field(0.15, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_beats(self) -> ExplainerScript:
        if not self.beats:
            raise ValueError("Script must have at least one beat")
        return self

    def effective_channel_name(self) -> str:
        """Return channel_name from script, falling back to setting."""
        if self.channel_name:
            return self.channel_name
        from ..config import settings

        return settings.explainer_channel_name

    @classmethod
    def from_json(cls, path: str | Path) -> ExplainerScript:
        """Load a script from a JSON file."""
        import json

        text = Path(path).read_text(encoding="utf-8")
        return cls.model_validate(json.loads(text))

    def to_json(self, path: str | Path) -> None:
        """Write the script to a JSON file."""
        import json

        Path(path).write_text(json.dumps(self.model_dump(mode="json"), indent=2), encoding="utf-8")

    def total_narration_words(self) -> int:
        """Count total words across all beats (rough duration estimate)."""
        return sum(len(b.narration.split()) for b in self.beats)


class WordTiming(BaseModel):
    """Timing for a single word in the narration."""

    word: str
    start_s: float
    end_s: float


class BeatTiming(BaseModel):
    """Timing result for one beat after TTS."""

    index: int
    narration: str
    audio_path: str
    duration_s: float
    words: list[WordTiming]
