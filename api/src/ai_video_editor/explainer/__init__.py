"""Scripted physics/ML explainer Shorts pipeline.

This module produces vertical Shorts (9:16, 1080x1920, 45-60 s) from a
script JSON. The pipeline:

1. Parse script → list of beats (narration, equation, visual type).
2. Generate voiceover with local TTS (Piper) → word-timed audio.
3. Render visuals per beat (Manim for equations, Blender stub for 3D).
4. Concat beats + add captions, title banner, music bed, loudness norm.
5. Export final MP4 + music-free TikTok version.

Entry point: `uv run explainer-short --script path.json`

The module is additive: League/Valorant behavior is unchanged. Gate
behind the `EXPLAINER_ENABLED` flag (default False) until stable.
"""

from .models import Beat, ExplainerScript, VisualSpec
from .tts import TTSResult, synthesize_narration

__all__ = [
    "Beat",
    "ExplainerScript",
    "TTSResult",
    "VisualSpec",
    "synthesize_narration",
]
