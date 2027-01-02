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
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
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


def _alignment_key(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", word).casefold() if c.isalnum())


MIN_DROPPED_WORD_S = 0.18
MIN_ALIGNMENT_MATCH_RATIO = 0.6
MIN_ALIGNMENT_TIME_COVERAGE = 0.6
_NUMBER_WORDS = frozenset(
    {
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "million",
        "billion",
        "trillion",
        "point",
        "half",
        "percent",
        "and",
        "a",
    }
)


def _spread_script_words(words: list[str], start: float, end: float) -> list[WordTiming]:
    """Distribute an interval across script words in proportion to their length."""
    end = max(start, end)
    weights = [max(1, len(_alignment_key(w))) for w in words]
    total = sum(weights)
    out: list[WordTiming] = []
    cursor = start
    for i, (word, weight) in enumerate(zip(words, weights, strict=True)):
        stop = end if i == len(words) - 1 else cursor + (end - start) * weight / total
        out.append(WordTiming(word=word, start_s=cursor, end_s=stop))
        cursor = stop
    return out


def _align_to_script(
    text: str, heard: list[WordTiming], duration_s: float | None = None
) -> list[WordTiming]:
    """Use the script's spelling and punctuation with Whisper's word timings."""
    script = text.split()
    heard = [w for w in heard if w.word.strip()]
    if not script or not heard:
        return heard

    aligned: list[WordTiming | None] = [None] * len(script)
    matcher = SequenceMatcher(
        None,
        [_alignment_key(w) for w in script],
        [_alignment_key(w.word) for w in heard],
        autojunk=False,
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for i, j in zip(range(i1, i2), range(j1, j2), strict=True):
                aligned[i] = WordTiming(
                    word=script[i], start_s=heard[j].start_s, end_s=heard[j].end_s
                )
        elif tag == "replace":
            start = heard[j1].start_s
            end = max(w.end_s for w in heard[j1:j2])
            aligned[i1:i2] = _spread_script_words(script[i1:i2], start, end)
        # Extra recognized words are discarded; missing script words are filled below.

    last_end = max(w.end_s for w in heard)
    audio_end = max(last_end, duration_s or 0.0)
    missing = [item is None for item in aligned]
    i = 0
    while i < len(aligned):
        if aligned[i] is not None:
            i += 1
            continue
        j = i
        while j < len(aligned) and aligned[j] is None:
            j += 1
        previous = aligned[i - 1] if i > 0 else None
        following = aligned[j] if j < len(aligned) else None
        neighbors = [n for n in (previous, following) if n is not None]
        neighbor_time = sum(max(0.0, n.end_s - n.start_s) for n in neighbors)
        neighbor_weight = sum(max(1, len(_alignment_key(n.word))) for n in neighbors)
        rate = neighbor_time / neighbor_weight if neighbor_weight else 0.08
        desired = sum(
            min(0.6, max(MIN_DROPPED_WORD_S, rate * max(1, len(_alignment_key(w)))))
            for w in script[i:j]
        )
        required = MIN_DROPPED_WORD_S * (j - i)
        start = previous.end_s if previous is not None else 0.0
        end = following.start_s if following is not None else audio_end
        end = max(start, end)
        if end - start + 1e-9 >= required:
            if previous is None:
                start = max(start, end - desired)
            elif following is None:
                end = min(audio_end, start + desired)
            aligned[i:j] = _spread_with_minimum(script[i:j], start, end, missing[i:j])
            i = j
            continue

        # The gap is too short: interpolate across the neighboring words and,
        # if those are also too short, expand to further words.
        lo = max(0, i - 1)
        hi = min(len(aligned), j + 1)
        while True:
            while hi < len(aligned) and aligned[hi - 1] is None:
                hi += 1
            block = [item for item in aligned[lo:hi] if item is not None]
            block_start = min((w.start_s for w in block), default=0.0)
            block_end = max((w.end_s for w in block), default=audio_end)
            if i == 0 and following is not None:
                block_start = max(0.0, min(block_start, following.start_s - desired))
            if j == len(aligned) and previous is not None:
                block_end = min(audio_end, max(block_end, previous.end_s + desired))
            if block_end - block_start + 1e-9 >= MIN_DROPPED_WORD_S * (hi - lo):
                break
            if lo == 0 and hi == len(aligned):
                block_start = 0.0
                block_end = max(block_end, audio_end)
                break

            def side_time(index: int, step: int) -> float:
                if index < 0 or index >= len(aligned):
                    return -1.0
                while 0 <= index < len(aligned):
                    item = aligned[index]
                    if item is not None:
                        return item.end_s - item.start_s
                    index += step
                return 0.0

            if side_time(lo - 1, -1) >= side_time(hi, 1):
                lo -= 1
            else:
                hi += 1
        aligned[lo:hi] = _spread_with_minimum(script[lo:hi], block_start, block_end, missing[lo:hi])
        i = j

    result: list[WordTiming] = []
    cursor = 0.0
    for item in aligned:
        assert item is not None
        start = max(cursor, item.start_s, 0.0)
        end = max(start, item.end_s)
        if result and result[-1].end_s > start:
            result[-1] = result[-1].model_copy(update={"end_s": start})
        result.append(WordTiming(word=item.word, start_s=start, end_s=end))
        cursor = start
    return result


def _spread_with_minimum(
    words: list[str], start: float, end: float, missing: list[bool]
) -> list[WordTiming]:
    """Spread words by length while giving dropped words at least the minimum duration."""
    end = max(start, end)
    span = end - start
    weights = [max(1, len(_alignment_key(w))) for w in words]
    fixed: set[int] = set()
    total_missing = sum(missing)
    if span < MIN_DROPPED_WORD_S * total_missing:
        return _spread_script_words(words, start, end)
    while True:
        remaining = span - MIN_DROPPED_WORD_S * len(fixed)
        weight = sum(w for k, w in enumerate(weights) if k not in fixed)
        durations = [
            MIN_DROPPED_WORD_S
            if k in fixed
            else (remaining * weights[k] / weight if weight else 0.0)
            for k in range(len(words))
        ]
        short = {
            k
            for k in range(len(words))
            if missing[k] and k not in fixed and durations[k] < MIN_DROPPED_WORD_S
        }
        if not short:
            break
        fixed.update(short)
    out: list[WordTiming] = []
    cursor = start
    for k, (word, duration) in enumerate(zip(words, durations, strict=True)):
        stop = end if k == len(words) - 1 else cursor + duration
        out.append(WordTiming(word=word, start_s=cursor, end_s=stop))
        cursor = stop
    return out


def _alignment_fallback_reason(text: str, heard: list[WordTiming], duration_s: float) -> str | None:
    """Return why Whisper's alignment is unreliable, or None if it is usable."""
    script = [key for w in text.split() if (key := _alignment_key(w))]
    heard = [w for w in heard if _alignment_key(w.word)]
    transcript = [_alignment_key(w.word) for w in heard]
    if not script:
        return None

    matched_script = 0
    matched_heard = 0
    matcher = SequenceMatcher(None, script, transcript, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched_script += i2 - i1
            matched_heard += j2 - j1
        elif tag == "replace":
            left = "".join(script[i1:i2])
            right = "".join(transcript[j1:j2])
            similarity = SequenceMatcher(None, left, right, autojunk=False).ratio()
            numeric = (
                any(c.isdigit() for c in right)
                and any(c.isalpha() for c in left)
                and all(w in _NUMBER_WORDS for w in script[i1:i2])
            )
            if similarity >= 0.55 or numeric:
                matched_script += i2 - i1
                matched_heard += j2 - j1
            elif i2 - i1 == j2 - j1:
                for a, b in zip(script[i1:i2], transcript[j1:j2], strict=True):
                    if SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.55:
                        matched_script += 1
                        matched_heard += 1

    match_ratio = (matched_script + matched_heard) / (len(script) + len(transcript))
    if heard and duration_s > 0:
        first = min(duration_s, max(0.0, min(w.start_s for w in heard)))
        last = min(duration_s, max(0.0, max(w.end_s for w in heard)))
        coverage = max(0.0, last - first) / duration_s
    else:
        coverage = 0.0
    low_match = match_ratio < MIN_ALIGNMENT_MATCH_RATIO
    low_coverage = coverage < MIN_ALIGNMENT_TIME_COVERAGE
    if low_match and low_coverage:
        return "low_match_ratio_and_time_coverage"
    if low_match:
        return "low_match_ratio"
    if low_coverage:
        return "low_time_coverage"
    return None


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


def _resolve_kokoro_path(path: Path) -> Path:
    """Resolve relative Kokoro paths against the configured base, independent of cwd."""
    path = Path(path).expanduser()
    if path.is_absolute():
        return path
    base = Path(settings.explainer_base_dir).expanduser()
    if not base.is_absolute():
        base = Path(__file__).resolve().parents[4] / base
    return (base / path).resolve()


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
    model_path = _resolve_kokoro_path(model_path)
    voices_path = _resolve_kokoro_path(voices_path)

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
    method = "estimated" if fallback else "whisper"
    if not fallback:
        try:
            audio_duration = duration_s
            if audio_duration is None or audio_duration <= 0:
                audio_duration = _get_audio_duration(audio_path)
            poor_alignment = _alignment_fallback_reason(text, words, audio_duration)
            if poor_alignment:
                _log.warning(
                    "Poor script alignment (%s); spreading script words over audio", poor_alignment
                )
                fallback.append(poor_alignment)
                words = _spread_script_words(text.split(), 0.0, audio_duration)
                method = "estimated_length_weighted"
            else:
                words = _align_to_script(text, words, audio_duration)
                method = "whisper_script"
        except Exception as e:
            _log.warning("Script alignment failed (%s); using fallback timing", e)
            fallback.append("script_alignment_error")
            words = _estimate_word_timings(text, duration_s or 0.0)
            method = "estimated"

    return TTSResult(
        audio_path=audio_path,
        duration_s=duration_s,
        words=words,
        alignment=method,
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
