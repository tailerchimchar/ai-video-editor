"""Local TTS integration for explainer narration.

Uses Piper (https://github.com/rhasspy/piper) for CPU-friendly, free,
offline text-to-speech with word-level timing. Piper is MIT-licensed and
runs on CPU without CUDA.

Why Piper over alternatives:
- **Kokoro**: Good quality but requires more memory and is slower on CPU.
- **Coqui TTS**: Heavier dependencies, some models need GPU for real-time.
- **espeak**: Fast but robotic; not suitable for educational content.
- **Piper**: Lightweight, fast on CPU, multiple voice options, word timing
  via phoneme alignment.

The TTS output is a WAV file plus word-level timing JSON. The explainer
pipeline uses the timing for word-synced captions (ASS format).
"""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import BeatTiming, WordTiming

_log = logging.getLogger(__name__)

# Default Piper model (English, medium quality, CPU-friendly)
# Download from: https://github.com/rhasspy/piper/releases
# Place in WORKSPACE/tts/models/ or set PIPER_MODEL_PATH
DEFAULT_MODEL = "en_US-lessac-medium"
DEFAULT_SAMPLE_RATE = 22050


@dataclass
class TTSResult:
    """Result of synthesizing one beat's narration."""

    audio_path: Path
    duration_s: float
    words: list[WordTiming]


def _piper_available() -> bool:
    """Check if Piper CLI is installed."""
    try:
        r = subprocess.run(
            ["piper", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _estimate_word_timings(text: str, duration_s: float) -> list[WordTiming]:
    """Fallback: evenly distribute words across duration.

    Used when Piper doesn't provide phoneme-level timing or when running
    in stub mode without Piper installed.
    """
    words = text.split()
    if not words:
        return []
    word_dur = duration_s / len(words)
    return [
        WordTiming(word=w, start_s=i * word_dur, end_s=(i + 1) * word_dur)
        for i, w in enumerate(words)
    ]


def _get_audio_duration(path: Path) -> float:
    """Get duration of audio file using ffprobe."""
    try:
        r = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return float(r.stdout.strip())
    except (subprocess.TimeoutExpired, ValueError, FileNotFoundError):
        return 0.0


def synthesize_beat(
    text: str,
    output_dir: Path,
    beat_index: int,
    *,
    model: str = DEFAULT_MODEL,
    model_path: Path | None = None,
) -> TTSResult:
    """Synthesize narration for one beat using Piper.

    Args:
        text: The narration text to speak.
        output_dir: Directory to write the WAV file.
        beat_index: Index of this beat (for filename).
        model: Piper model name (e.g., "en_US-lessac-medium").
        model_path: Path to .onnx model file (overrides model name).

    Returns:
        TTSResult with audio path, duration, and word timings.

    If Piper is not installed, returns a stub result with estimated timings.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    audio_path = output_dir / f"beat_{beat_index:02d}.wav"
    json_path = output_dir / f"beat_{beat_index:02d}.json"

    if not _piper_available():
        _log.warning("Piper not installed; using stub TTS with estimated timings")
        # Estimate ~150 wpm = 2.5 words/sec
        words = text.split()
        duration_s = len(words) / 2.5
        # Create silent audio placeholder
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={DEFAULT_SAMPLE_RATE}:cl=mono",
                "-t",
                str(duration_s),
                str(audio_path),
            ],
            capture_output=True,
            timeout=30,
        )
        return TTSResult(
            audio_path=audio_path,
            duration_s=duration_s,
            words=_estimate_word_timings(text, duration_s),
        )

    # Build Piper command
    cmd = ["piper", "--output_file", str(audio_path), "--json", str(json_path)]
    if model_path and model_path.exists():
        cmd.extend(["--model", str(model_path)])
    else:
        cmd.extend(["--model", model])

    try:
        proc = subprocess.run(
            cmd,
            input=text,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            _log.error("Piper failed: %s", proc.stderr)
            raise RuntimeError(f"Piper TTS failed: {proc.stderr[:500]}")
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Piper TTS timed out") from e

    duration_s = _get_audio_duration(audio_path)

    # Parse word timings from Piper's JSON output
    words: list[WordTiming] = []
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            # Piper's JSON format varies by version; handle common shapes
            if isinstance(data, list):
                # List of {word, start, end} or phoneme data
                for item in data:
                    if "word" in item and "start" in item and "end" in item:
                        words.append(
                            WordTiming(
                                word=item["word"],
                                start_s=float(item["start"]),
                                end_s=float(item["end"]),
                            )
                        )
        except (json.JSONDecodeError, KeyError) as e:
            _log.warning("Could not parse Piper timing JSON: %s", e)

    # Fallback to estimated timings if Piper didn't provide them
    if not words:
        words = _estimate_word_timings(text, duration_s)

    return TTSResult(audio_path=audio_path, duration_s=duration_s, words=words)


def synthesize_narration(
    beats: list[str],
    output_dir: Path,
    *,
    model: str = DEFAULT_MODEL,
    model_path: Path | None = None,
) -> list[BeatTiming]:
    """Synthesize all beats' narration.

    Args:
        beats: List of narration texts, one per beat.
        output_dir: Directory to write WAV files.
        model: Piper model name.
        model_path: Path to .onnx model file.

    Returns:
        List of BeatTiming with audio paths and word timings.
    """
    results: list[BeatTiming] = []
    for i, text in enumerate(beats):
        result = synthesize_beat(text, output_dir, i, model=model, model_path=model_path)
        results.append(
            BeatTiming(
                index=i,
                narration=text,
                audio_path=str(result.audio_path),
                duration_s=result.duration_s,
                words=result.words,
            )
        )
    return results
