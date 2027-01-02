"""Scripted physics/ML explainer Shorts pipeline.

This module produces vertical Shorts (9:16, 1080x1920, 45-60 s) from a
script JSON. The pipeline:

1. Parse script → list of beats (narration, equation, visual type).
2. Generate voiceover with local TTS (Piper) → word-timed audio.
3. Render visuals per beat (Manim for equations, Blender stub for 3D).
4. Concat beats + add captions, title banner, music bed, loudness norm.
5. Export final MP4 + music-free TikTok version.

Entry point: `uv run explainer-short --script path.json`

Kokoro models: relative `explainer_kokoro_model_path` and
`explainer_kokoro_voices_path` values are resolved against
`explainer_base_dir`, which defaults to the repository root in an editable
install. For non-editable installs, `explainer_base_dir` must be set with
`EXPLAINER_BASE_DIR` to the directory containing the Kokoro model and voice
files (by default `voices/kokoro-v1.0.onnx` and `voices/voices-v1.0.bin`).
Absolute model and voice paths are used as given.

Captions: Whisper timings are kept when at least 60% of words match the script
and the recognized words span at least 60% of the audio. Otherwise the script
words are spread across the whole audio in proportion to their length, and the
manifest records `estimated_length_weighted` and the fallback reason.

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
