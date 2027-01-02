"""Local TTS integration for explainer narration.

Uses Kokoro (https://github.com/hexgrad/kokoro) via kokoro-onnx as the
default, with Piper as a fallback. Both run offline on CPU.

Kokoro-82M with voice am_adam produces better quality than Piper and
synthesizes ~9 s of CPU time for 56 s of speech. Word-level timing is
obtained by running faster-whisper on the generated audio.

The TTS output is a WAV file plus word-level timing. The explainer
pipeline uses the timing for word-synced captions (ASS format).
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..candidates.probe import _ffprobe_path
from ..config import settings
from .models import WordTiming

_log = logging.getLogger(__name__)

# TTS settings
DEFAULT_KOKORO_VOICE = "am_adam"
DEFAULT_PIPER_MODEL = "en_US-lessac-medium"
DEFAULT_SAMPLE_RATE = 24000  # Kokoro uses 24kHz
PIPER_SAMPLE_RATE = 22050


class TTSError(RuntimeError):
    """TTS synthesis failed."""


class MissingToolError(TTSError):
    """A required tool (Kokoro, Piper, ffmpeg) is not installed."""


@dataclass
class TTSResult:
    """Result of synthesizing one beat's narration."""

    audio_path: Path
    duration_s: float
    words: list[WordTiming]
    is_placeholder: bool = False
    alignment: str = "whisper"
    alignment_fallback_reason: str | None = None


def _kokoro_available() -> bool:
    """Check if kokoro-onnx is installed."""
    try:
        from kokoro_onnx import Kokoro  # noqa: F401

        return True
    except ImportError:
        return False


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

    Used when faster-whisper is unavailable or when running in placeholder mode.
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
                _ffprobe_path(),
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
        if r.returncode != 0:
            raise TTSError(f"ffprobe failed: {r.stderr[:200]}")
        return float(r.stdout.strip())
    except subprocess.TimeoutExpired as e:
        raise TTSError("ffprobe timed out") from e
    except ValueError as e:
        raise TTSError("Could not parse duration from ffprobe output") from e


def _transcribe_for_word_timings(
    audio_path: Path, text: str, *, fallback: list[str] | None = None
) -> list[WordTiming]:
    """Use faster-whisper to get accurate word timings from generated audio.

    Falls back to even distribution if faster-whisper is unavailable. The reason
    for a fallback is appended to fallback when that list is given.
    """
    reason = "whisper_error"
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            str(audio_path),
            word_timestamps=True,
            language="en",
        )

        words: list[WordTiming] = []
        for segment in segments:
            if segment.words:
                for w in segment.words:
                    words.append(
                        WordTiming(
                            word=w.word.strip(),
                            start_s=w.start,
                            end_s=w.end,
                        )
                    )

        if words:
            return words
        reason = "no_words"
        _log.warning("faster-whisper returned no words; using fallback timing")
    except ImportError:
        reason = "whisper_unavailable"
        _log.warning("faster-whisper not available; using fallback timing")
    except Exception as e:
        reason = "whisper_error"
        _log.warning("faster-whisper failed (%s); using fallback timing", e)

    if fallback is not None:
        fallback.append(reason)
    # Fallback to even distribution
    duration_s = _get_audio_duration(audio_path)
    return _estimate_word_timings(text, duration_s)


def _create_placeholder_audio(
    output_path: Path, text: str, duration_s: float | None = None
) -> TTSResult:
    """Create silent placeholder audio with estimated word timings."""
    # Estimate ~150 wpm = 2.5 words/sec
    words = text.split()
    if duration_s is None:
        duration_s = max(1.0, len(words) / 2.5)

    cmd = [
        str(settings.ffmpeg_path) if settings.ffmpeg_path else "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r={DEFAULT_SAMPLE_RATE}:cl=mono",
        "-t",
        str(duration_s),
        str(output_path),
    ]

    r = subprocess.run(cmd, capture_output=True, timeout=30)
    if r.returncode != 0:
        raise TTSError(f"ffmpeg failed to create placeholder audio: {r.stderr.decode()[:200]}")

    return TTSResult(
        audio_path=output_path,
        duration_s=duration_s,
        words=_estimate_word_timings(text, duration_s),
        is_placeholder=True,
        alignment="estimated",
        alignment_fallback_reason="placeholder_audio",
    )


def _synthesize_kokoro(
    text: str,
    output_path: Path,
    voice: str = DEFAULT_KOKORO_VOICE,
    speed: float = 1.0,
    model_path: Path | None = None,
    voices_path: Path | None = None,
) -> tuple[float, int]:
    """Synthesize speech using Kokoro-82M via kokoro-onnx.

    Returns (duration_s, sample_rate).
    """
    import soundfile as sf
    from kokoro_onnx import Kokoro

    # Explicit arguments override the configured settings.
    if model_path is None:
        model_path = settings.explainer_kokoro_model_path or Path("voices/kokoro-v1.0.onnx")
    if voices_path is None:
        voices_path = settings.explainer_kokoro_voices_path or Path("voices/voices-v1.0.bin")
    model_path = Path(model_path).expanduser()
    voices_path = Path(voices_path).expanduser()

    if not model_path.exists() or not voices_path.exists():
        raise MissingToolError(
            f"Kokoro model files not found. Expected:\n"
            f"  {model_path}\n  {voices_path}\n"
            "Download from https://github.com/hexgrad/kokoro"
        )

    k = Kokoro(str(model_path), str(voices_path))
    audio, sr = k.create(text, voice=voice, speed=speed, lang="en-us")
    audio = audio.astype(np.float32)

    # Trim leading/trailing near-silence
    threshold = 0.01 * np.max(np.abs(audio))
    idx = np.where(np.abs(audio) > threshold)[0]
    if len(idx) > 0:
        start = max(idx[0] - int(0.03 * sr), 0)
        end = idx[-1] + int(0.06 * sr)
        audio = audio[start:end]

    sf.write(str(output_path), audio, sr)
    return len(audio) / sr, sr


def _synthesize_piper(
    text: str,
    output_path: Path,
    model: str = DEFAULT_PIPER_MODEL,
    model_path: Path | None = None,
) -> float:
    """Synthesize speech using Piper TTS CLI.

    Returns duration_s.
    """
    cmd = ["piper", "--output_file", str(output_path)]
    if model_path and model_path.exists():
        cmd.extend(["--model", str(model_path)])
    else:
        cmd.extend(["--model", model])

    proc = subprocess.run(
        cmd,
        input=text,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise TTSError(f"Piper TTS failed: {proc.stderr[:500]}")

    if not output_path.exists():
        raise TTSError(f"Piper did not create output file: {output_path}")

    return _get_audio_duration(output_path)


def synthesize_beat(
    text: str,
    output_dir: Path,
    beat_index: int,
    *,
    voice: str = DEFAULT_KOKORO_VOICE,
    model: str = DEFAULT_PIPER_MODEL,
    model_path: Path | None = None,
    kokoro_model_path: Path | None = None,
    kokoro_voices_path: Path | None = None,
    speed: float = 1.0,
    allow_placeholder: bool = False,
    prefer_piper: bool = False,
) -> TTSResult:
    """Synthesize narration for one beat.

    Tries Kokoro first (better quality), falls back to Piper, then to
    placeholder if allow_placeholder is True.

    Args:
        text: The narration text to speak.
        output_dir: Directory to write the WAV file.
        beat_index: Index of this beat (for filename).
        voice: Kokoro voice name (e.g., "am_adam").
        model: Piper model name (e.g., "en_US-lessac-medium").
        model_path: Path to Piper .onnx model file.
        kokoro_model_path: Path to Kokoro .onnx model file.
        kokoro_voices_path: Path to Kokoro voices.bin file.
        speed: Speech speed multiplier (1.0 = normal).
        allow_placeholder: If True, create silent audio when TTS is missing.
        prefer_piper: If True, try Piper before Kokoro.

    Returns:
        TTSResult with audio path, duration, and word timings.

    Raises:
        MissingToolError: When no TTS is available and allow_placeholder is False.
        TTSError: When synthesis fails.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    audio_path = output_dir / f"beat_{beat_index:02d}.wav"

    duration_s: float | None = None
    tts_used: str | None = None

    # Try TTS engines in order (Kokoro first by default, better quality)
    engines = ["piper", "kokoro"] if prefer_piper else ["kokoro", "piper"]

    for engine in engines:
        if tts_used is not None:
            break

        if engine == "kokoro" and _kokoro_available():
            try:
                duration_s, _ = _synthesize_kokoro(
                    text,
                    audio_path,
                    voice=voice,
                    speed=speed,
                    model_path=kokoro_model_path,
                    voices_path=kokoro_voices_path,
                )
                tts_used = "kokoro"
            except MissingToolError:
                _log.warning("Kokoro model files not found; trying fallback")
            except Exception as e:
                _log.warning("Kokoro failed (%s); trying fallback", e)

        elif engine == "piper" and _piper_available():
            try:
                duration_s = _synthesize_piper(text, audio_path, model=model, model_path=model_path)
                tts_used = "piper"
            except Exception as e:
                _log.warning("Piper failed (%s); trying fallback", e)

    if tts_used is None:
        if not allow_placeholder:
            raise MissingToolError(
                "No TTS engine available. Install kokoro-onnx (recommended) or Piper, "
                "or set EXPLAINER_ALLOW_PLACEHOLDER=true to use silent placeholders."
            )
        _log.warning("No TTS available; creating placeholder audio for beat %d", beat_index)
        return _create_placeholder_audio(audio_path, text)

    _log.debug("Synthesized beat %d with %s (%.1f s)", beat_index, tts_used, duration_s)

    # Get word timings via faster-whisper
    fallback: list[str] = []
    words = _transcribe_for_word_timings(audio_path, text, fallback=fallback)

    return TTSResult(
        audio_path=audio_path,
        duration_s=duration_s,
        words=words,
        alignment="estimated" if fallback else "whisper",
        alignment_fallback_reason=fallback[0] if fallback else None,
    )


def synthesize_narration(
    beats: list[str],
    output_dir: Path,
    *,
    voice: str = DEFAULT_KOKORO_VOICE,
    model: str = DEFAULT_PIPER_MODEL,
    model_path: Path | None = None,
    speed: float = 1.0,
    allow_placeholder: bool = False,
) -> list[TTSResult]:
    """Synthesize all beats' narration.

    Args:
        beats: List of narration texts, one per beat.
        output_dir: Directory to write WAV files.
        voice: Kokoro voice name.
        model: Piper model name.
        model_path: Path to .onnx model file.
        speed: Speech speed multiplier.
        allow_placeholder: If True, allow placeholder audio when tools are missing.

    Returns:
        List of TTSResult with audio paths and word timings.
    """
    results: list[TTSResult] = []
    for i, text in enumerate(beats):
        result = synthesize_beat(
            text,
            output_dir,
            i,
            voice=voice,
            model=model,
            model_path=model_path,
            speed=speed,
            allow_placeholder=allow_placeholder,
        )
        results.append(result)
    return results
