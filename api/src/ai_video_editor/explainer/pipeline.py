"""Explainer Short rendering pipeline.

Orchestrates the full workflow:
1. Parse script JSON → beats
2. Synthesize narration (TTS) → per-beat audio + word timings
3. Render visuals (Manim/Blender/image) → per-beat video clips
4. Compose: concat clips, add captions, title banner, music, loudness norm
5. Export final MP4 + music-free TikTok version

Reuses the shared engine (compile, captions, loudness) so the explainer
pipeline benefits from existing battle-tested code.

Known gaps (acceptable for flagged-off first cut):
- No Supabase publish or ledger entry ("every stage travels")
- No MCP tool registration
- No machine-check entry
- api/CLAUDE.md and root CLAUDE.md not updated
"""

from __future__ import annotations

import ast
import json
import logging
import math
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ..config import settings
from ..story.render import _run_ffmpeg

_log = logging.getLogger(__name__)

# Output resolution (9:16 vertical)
WIDTH, HEIGHT = 1080, 1920
FPS = 30


class ExplainerError(RuntimeError):
    """Pipeline error with context about which step failed."""


class ExplainerDisabledError(ExplainerError):
    """The explainer pipeline is disabled."""


# ---------------------------------------------------------------------------
# Renderer Protocol and Registry (I7)
# ---------------------------------------------------------------------------


class VisualRenderer(Protocol):
    """Protocol for visual renderers (Manim, Blender, image)."""

    def render(
        self,
        scene_name: str,
        output_dir: Path,
        duration_s: float,
        *,
        equation: str | None = None,
        scene_file: Path | None = None,
        sim_data: Path | None = None,
        allow_placeholder: bool = False,
    ) -> tuple[Path, bool]:
        """Render a visual to video.

        Returns (video_path, is_placeholder).
        """
        ...


_RENDERERS: dict[str, VisualRenderer] = {}


def register_renderer(visual_type: str):
    """Decorator to register a renderer for a visual type."""

    def decorator(cls):
        _RENDERERS[visual_type] = cls()
        return cls

    return decorator


def get_renderer(visual_type: str) -> VisualRenderer:
    """Get the renderer for a visual type."""
    if visual_type not in _RENDERERS:
        raise ExplainerError(f"No renderer registered for {visual_type}")
    return _RENDERERS[visual_type]


# ---------------------------------------------------------------------------
# Path escaping for Windows compatibility (C1)
# ---------------------------------------------------------------------------


def _escape_ass_path(path: str) -> str:
    """Escape a path for use in ffmpeg's ass= filter.

    On Windows, paths like C:\\Users\\... need escaping:
    - Backslashes become forward slashes
    - Colons are escaped as \\:
    """
    return path.replace("\\", "/").replace(":", r"\:")


def _ass_filter(ass_path: Path, fonts_dir: Path | None = None) -> str:
    """Build the ass= filter string with proper escaping."""
    escaped = _escape_ass_path(str(ass_path))
    if fonts_dir:
        fonts_escaped = _escape_ass_path(str(fonts_dir))
        return f"ass='{escaped}':fontsdir='{fonts_escaped}'"
    return f"ass='{escaped}'"


# ---------------------------------------------------------------------------
# Output directory slugification (C4)
# ---------------------------------------------------------------------------


def _slugify(text: str) -> str:
    """Convert text to a safe directory name slug.

    Only allows [a-z0-9_-], which is safe on all platforms.
    """
    # Lowercase and replace spaces/special chars
    slug = text.lower()
    slug = re.sub(r"['\"`?:/<>|*\\]", "", slug)  # Remove problematic chars
    slug = re.sub(r"[\s_]+", "_", slug)  # Spaces to underscores
    slug = re.sub(r"[^a-z0-9_-]", "", slug)  # Remove anything else
    slug = re.sub(r"_+", "_", slug)  # Collapse multiple underscores
    slug = slug.strip("_-")
    return slug[:50] or "untitled"


BUNDLED_SCENES_DIR = Path(__file__).resolve().parent / "scenes"
_REPO_ROOT = Path(__file__).resolve().parents[4]
_SCENE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Equation-beat captions sit below the center band and above the platform UI.
_EQUATION_CAPTION_TOP = 1300
_EQUATION_CAPTION_BOTTOM = 1620


def _scene_class(module: Path, scene_name: str) -> ast.ClassDef | None:
    """Find a top-level class without importing or executing the module."""
    try:
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
    except (OSError, SyntaxError, UnicodeError) as e:
        _log.warning("Skipping unreadable scene module %s: %s", module, e)
        return None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == scene_name:
            return node
    return None


def resolve_scene_file(scene_name: str, scenes_dir: Path | None = None) -> Path | None:
    """Resolve a scene by class name, keeping the legacy one-file-per-scene lookup."""
    if not _SCENE_NAME.fullmatch(scene_name):
        raise ExplainerError(f"Invalid scene name {scene_name!r}")
    directory = BUNDLED_SCENES_DIR if scenes_dir is None else Path(scenes_dir)
    legacy = directory / f"{scene_name}.py"
    if legacy.is_file():
        return legacy
    if not directory.is_dir():
        return None

    matches = [
        module
        for module in sorted(directory.glob("*.py"))
        if module.is_file() and _scene_class(module, scene_name) is not None
    ]
    if len(matches) > 1:
        names = ", ".join(str(m) for m in matches)
        raise ExplainerError(f"Scene {scene_name!r} is defined in multiple modules: {names}")
    return matches[0] if matches else None


def _channel_slug() -> str:
    """Safe channel slug for output filenames."""
    return _slugify(settings.explainer_channel_slug.strip() or settings.explainer_channel_name)


def _vault_dir() -> Path:
    """Resolve the vault directory; relative paths are based at the repo root."""
    configured = Path(settings.explainer_vault_dir).expanduser()
    if configured.is_absolute():
        return configured
    root = _REPO_ROOT / configured
    if root.is_dir():
        return root
    cwd = Path.cwd() / configured
    return cwd if cwd.is_dir() else root


def _read_vault() -> dict:
    """Read the channel's vault notes and summarize them for the manifest."""
    vault = _vault_dir()
    summary: dict = {"path": str(vault), "available": vault.is_dir(), "notes": []}
    if not vault.is_dir():
        _log.warning("Explainer vault directory not found: %s", vault)
        return summary

    for note in sorted(vault.glob("*.md")):
        if not note.is_file():
            continue
        try:
            text = note.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as e:
            _log.warning("Could not read vault note %s: %s", note, e)
            continue
        status = None
        lines = text.splitlines()
        if lines and lines[0].strip() == "---":
            for line in lines[1:]:
                if line.strip() == "---":
                    break
                if line.startswith("status:"):
                    status = line.split(":", 1)[1].strip()
                    break
        summary["notes"].append({"name": note.name, "status": status})
    _log.info("Read %d vault notes from %s", len(summary["notes"]), vault)
    return summary


def _is_equation_beat(beat, scenes_dir: Path | None = None) -> bool:
    """Whether a beat displays equations that captions must avoid."""
    if beat.equation:
        return True
    visual = beat.visual
    if visual.type.value != "manim" or not visual.scene:
        return False
    scene_file = resolve_scene_file(visual.scene, scenes_dir)
    if scene_file is None:
        return False
    cls = _scene_class(scene_file, visual.scene)
    if cls is None:
        return False
    for node in ast.walk(cls):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name in ("MathTex", "Tex"):
                return True
    return False


# ---------------------------------------------------------------------------
# Shared encoding and helpers
# ---------------------------------------------------------------------------


def _ffmpeg_path() -> str:
    """Get configured ffmpeg path (I8)."""
    return str(settings.ffmpeg_path) if settings.ffmpeg_path else "ffmpeg"


def _ffprobe_path() -> str:
    """Get configured ffprobe path (I8)."""
    return str(settings.ffprobe_path) if settings.ffprobe_path else "ffprobe"


def _encode_opts() -> list[str]:
    """FFmpeg encoding options matching the shared engine."""
    return [
        "-c:v",
        settings.ffmpeg_video_codec,
        *settings.ffmpeg_video_codec_opts.split(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        "192k",
    ]


def _create_placeholder_video(output_path: Path, duration_s: float, text: str) -> Path:
    """Create a placeholder video with text overlay.

    Shared implementation for all renderers (I7 - dedupe).
    """
    safe_text = text.replace("'", "")[:50]
    vf = (
        "drawtext=text='PLACEHOLDER':fontsize=84:fontcolor=yellow:"
        "x=(w-text_w)/2:y=h*0.25,"
        f"drawtext=text='{safe_text}':fontsize=48:fontcolor=white"
    )
    vf += ":x=(w-text_w)/2:y=h*0.32"
    cmd = [
        _ffmpeg_path(),
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x1a1a2e:s={WIDTH}x{HEIGHT}:d={duration_s}:r={FPS}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    r = subprocess.run(cmd, capture_output=True, timeout=60)
    if r.returncode != 0:
        raise ExplainerError(f"ffmpeg placeholder failed: {r.stderr.decode()[:200]}")

    # Mark as placeholder in filename
    placeholder_path = output_path.with_name(f"{output_path.stem}_placeholder.mp4")
    output_path.rename(placeholder_path)
    return placeholder_path


# ---------------------------------------------------------------------------
# Audio/video processing
# ---------------------------------------------------------------------------


def _merge_audio_video(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    *,
    target_duration: float | None = None,
) -> None:
    """Merge audio track onto video, adjusting video duration if needed."""
    cmd = [
        _ffmpeg_path(),
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
    ]
    if target_duration:
        cmd.extend(["-t", str(target_duration)])
    cmd.extend([*_encode_opts(), str(output_path)])

    ok, err = _run_ffmpeg(cmd, timeout=120)
    if not ok:
        raise ExplainerError(f"Audio-video merge failed: {err}")


def _normalize_beat(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    target_duration: float,
) -> None:
    """Normalize a beat to exact duration with padding (I2).

    Pads video and audio to match target duration, ensuring consistent
    timing for caption offsets.
    """
    # Pad video to target duration, pad audio to match
    vf = f"tpad=stop_mode=clone:stop_duration={target_duration}"
    af = f"apad=whole_dur={target_duration}"

    cmd = [
        _ffmpeg_path(),
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        str(target_duration),
        "-vf",
        f"fps={FPS},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,{vf}",
        "-af",
        af,
        *_encode_opts(),
        str(output_path),
    ]

    ok, err = _run_ffmpeg(cmd, timeout=120)
    if not ok:
        raise ExplainerError(f"Beat normalization failed: {err}")


def _create_caption_ass(
    words: list[dict],
    duration_s: float,
    output_path: Path,
    *,
    equation: bool = False,
) -> None:
    """Create ASS caption file for word-timed captions.

    Uses explicit SafeBand for explainer content (I9), not League HUD.
    Captions are centered vertically per prototype learnings.
    """
    from ..caption_ass import CaptionLook, SafeBand, build_caption_ass
    from ..caption_metrics import load_caption_font

    look = CaptionLook(
        size=72,
        margin_x=60,
    )

    # Explicit safe band for explainer (not League HUD)
    # For 1920-high frame: middle area around y=960 (center)
    # Keep key visuals out of bottom ~15% (platform UI) and top ~20% (title area)
    # Captions sit in the middle band: roughly y=750 to y=1150.
    # SafeBand uses pixels of the actual output frame.
    top, bottom = 750, 1150
    if equation:
        top, bottom = _EQUATION_CAPTION_TOP, _EQUATION_CAPTION_BOTTOM
    band = SafeBand(top=top, bottom=bottom)

    # Convert to the format expected by build_caption_ass
    word_data = [{"word": w["word"], "start": w["start_s"], "end": w["end_s"]} for w in words]

    ass_content = build_caption_ass(
        word_data,
        preset="pop",
        play_w=WIDTH,
        play_h=HEIGHT,
        look=look,
        band=band,
        fit_band=True,
        measure=load_caption_font(look.font),
    )
    output_path.write_text(ass_content, encoding="utf-8")


def _parse_ass_time(value: str) -> float:
    h, m, sec = value.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


def _create_segmented_caption_ass(
    words: list[dict],
    segments: list[tuple[float, float, bool]],
    total_duration: float,
    output_path: Path,
) -> None:
    """Create captions with equation beats moved out of the center band.

    segments contains (start, end, is_equation) for each beat.
    """
    from ..ass_core import fmt_time

    if not any(is_eq for _, _, is_eq in segments):
        _create_caption_ass(words, total_duration, output_path)
        return

    # Merge adjacent beats that use the same layout.
    runs: list[tuple[int, int, bool]] = []
    for i, (_, _, is_eq) in enumerate(segments):
        if runs and runs[-1][2] == is_eq:
            runs[-1] = (runs[-1][0], i, is_eq)
        else:
            runs.append((i, i, is_eq))

    header: list[str] = []
    styles: dict[str, str] = {}
    events: list[tuple[float, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, (first, last, is_eq) in enumerate(runs):
            run_words = [w for w in words if first <= w.get("beat", 0) <= last]
            if not run_words:
                continue
            part = Path(tmp) / f"part_{n}.ass"
            _create_caption_ass(run_words, total_duration, part, equation=is_eq)
            lines = part.read_text(encoding="utf-8").splitlines()
            if not header:
                header = [line for line in lines if not line.startswith("Dialogue:")]
            start, end = segments[first][0], segments[last][1]

            for line in lines:
                if line.startswith("Style:"):
                    fields = line.split(":", 1)[1].strip()
                    name = fields.split(",", 1)[0]
                    new_name = f"{name}Equation" if is_eq else name
                    styles[new_name] = "Style: " + new_name + fields[len(name) :]
                elif line.startswith("Dialogue:"):
                    fields = line.split(":", 1)[1].strip().split(",", 9)
                    a = max(_parse_ass_time(fields[1]), start)
                    b = min(_parse_ass_time(fields[2]), end)
                    # Stay inside the beat even after ASS centisecond rounding.
                    a_cs = math.ceil(a * 100 - 1e-6)
                    b_cs = math.floor(b * 100 + 1e-6)
                    if b_cs <= a_cs:
                        continue
                    fields[1] = fmt_time(a_cs / 100)
                    fields[2] = fmt_time(b_cs / 100)
                    if is_eq:
                        fields[3] = f"{fields[3]}Equation"
                    events.append((a_cs / 100, "Dialogue: " + ",".join(fields)))

    merged: list[str] = []
    inserted = False
    for line in header:
        if line.startswith("Style:"):
            if not inserted:
                merged.extend(styles.values())
                inserted = True
            continue
        merged.append(line)
    events.sort(key=lambda e: e[0])
    while merged and not merged[-1]:
        merged.pop()
    merged.extend(line for _, line in events)
    output_path.write_text("\n".join(merged) + "\n", encoding="utf-8")


def _burn_captions(
    video_path: Path,
    ass_path: Path,
    output_path: Path,
) -> None:
    """Burn ASS captions into video with Windows-safe path escaping (C1)."""
    # Use proper escaping for Windows paths
    filter_str = _ass_filter(ass_path)
    cmd = [
        _ffmpeg_path(),
        "-y",
        "-i",
        str(video_path),
        "-vf",
        filter_str,
        *_encode_opts(),
        str(output_path),
    ]
    ok, err = _run_ffmpeg(cmd, timeout=180)
    if not ok:
        raise ExplainerError(f"Caption burn failed: {err}")


def _add_title_banner(
    video_path: Path,
    title: str,
    output_path: Path,
    duration_s: float,
) -> None:
    """Add title banner at top of video using existing title_banner module."""
    from ..title_banner import TitleLook, TitleSpec, build_title_ass

    spec = TitleSpec(text=title.upper())
    look = TitleLook(size=64, top=40)

    ass_content = build_title_ass(
        spec,
        duration=duration_s,
        bottom=200,
        play_w=WIDTH,
        play_h=HEIGHT,
        look=look,
    )

    with tempfile.NamedTemporaryFile(mode="w", suffix=".ass", delete=False, encoding="utf-8") as f:
        f.write(ass_content)
        ass_path = Path(f.name)

    try:
        _burn_captions(video_path, ass_path, output_path)
    finally:
        ass_path.unlink(missing_ok=True)


def _mix_music(
    video_path: Path,
    music_path: Path,
    output_path: Path,
    volume: float,
) -> None:
    """Mix background music under narration."""
    from ..compile import _mix_music as compile_mix

    ok, err = compile_mix(str(video_path), str(music_path), str(output_path), volume)
    if not ok:
        raise ExplainerError(f"Music mix failed: {err}")


def _concat_clips(parts: list[Path], output_path: Path) -> None:
    """Concatenate video clips using ffmpeg concat demuxer."""
    from ..compile import _concat

    ok, err = _concat([str(p) for p in parts], str(output_path))
    if not ok:
        raise ExplainerError(f"Concat failed: {err}")


def _loudnorm_with_compression(input_path: str, output_path: str) -> list[str]:
    """Build loudnorm command with light compression.

    Applies light compression to reach about -14 LUFS with a -1 dBTP peak,
    which sounds better for voice-over content on mobile platforms.
    """
    return [
        _ffmpeg_path(),
        "-y",
        "-i",
        input_path,
        "-af",
        "acompressor=ratio=3:threshold=-18dB:attack=10:release=100,loudnorm=I=-14:TP=-1:LRA=11",
        "-c:v",
        "copy",
        output_path,
    ]


# ---------------------------------------------------------------------------
# Beat rendering
# ---------------------------------------------------------------------------


def render_beat(
    beat,  # Beat model
    beat_index: int,
    audio_result,  # TTSResult
    work_dir: Path,
    scenes_dir: Path | None = None,
    *,
    allow_placeholder: bool = False,
) -> tuple[Path, bool, float]:
    """Render one beat: visual + audio merged.

    Returns (video_path, is_placeholder, actual_duration).
    """

    beat_dir = work_dir / f"beat_{beat_index:02d}"
    beat_dir.mkdir(parents=True, exist_ok=True)

    # Use audio duration as the beat duration (I2 - time visuals to narration)
    duration_s = audio_result.duration_s
    if beat.duration_override_s:
        duration_s = max(duration_s, beat.duration_override_s)

    is_placeholder = audio_result.is_placeholder
    video_path: Path

    # Use renderer registry (I7)
    visual = beat.visual
    renderer = get_renderer(visual.type.value)

    scenes_dir = BUNDLED_SCENES_DIR if scenes_dir is None else Path(scenes_dir)
    scene_file = None
    if visual.scene:
        scene_file = resolve_scene_file(visual.scene, scenes_dir)

    sim_data = None
    if visual.data:
        # Resolve relative paths against scenes_dir or work_dir
        data_path = Path(visual.data)
        if not data_path.is_absolute():
            if scenes_dir and (scenes_dir / visual.data).exists():
                sim_data = scenes_dir / visual.data
            elif (work_dir / visual.data).exists():
                sim_data = work_dir / visual.data
            elif (_vault_dir() / visual.data).is_file():
                sim_data = _vault_dir() / visual.data
        elif data_path.exists():
            sim_data = data_path

    video_path, render_placeholder = renderer.render(
        visual.scene or f"Beat{beat_index}",
        beat_dir,
        duration_s,
        equation=beat.equation,
        scene_file=scene_file,
        sim_data=sim_data,
        allow_placeholder=allow_placeholder,
    )

    if render_placeholder:
        is_placeholder = True

    # Normalize beat to exact duration (I2)
    merged_path = beat_dir / "merged.mp4"
    _normalize_beat(video_path, audio_result.audio_path, merged_path, duration_s)

    return merged_path, is_placeholder, duration_s


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def render_explainer(
    script,  # ExplainerScript
    output_dir: Path,
    *,
    scenes_dir: Path | None = None,
    with_captions: bool = True,
    with_title: bool = True,
    with_music: bool = True,
    allow_placeholder: bool = False,
) -> dict:
    """Render a complete explainer Short from a script.

    Args:
        script: The parsed ExplainerScript.
        output_dir: Directory to write output files.
        scenes_dir: Optional directory with custom Manim/Blender scenes.
        with_captions: Whether to burn word captions.
        with_title: Whether to add title banner.
        with_music: Whether to mix background music.
        allow_placeholder: If True, allow placeholder output when tools missing.

    Returns:
        dict with output paths and metadata.

    Raises:
        ExplainerDisabledError: When explainer_enabled is False.
        ExplainerError: When rendering fails.
    """
    from .tts import synthesize_beat

    # Check if explainer pipeline is enabled
    if not settings.explainer_enabled:
        raise ExplainerDisabledError(
            "Explainer pipeline is disabled. Set EXPLAINER_ENABLED=true to enable."
        )

    # Use allow_placeholder from settings if not explicitly set
    allow_placeholder = allow_placeholder or settings.explainer_allow_placeholder
    scenes_dir = BUNDLED_SCENES_DIR if scenes_dir is None else Path(scenes_dir)
    vault = _read_vault()
    channel_slug = _channel_slug()

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / "_work"
    work_dir.mkdir(exist_ok=True)

    _log.info("Rendering explainer: %s (%d beats)", script.title, len(script.beats))

    # Track placeholders
    has_placeholder = False
    placeholders: list[str] = []  # Track what used placeholders (I1)

    # Step 1: Synthesize all narration
    _log.info("Step 1: Synthesizing narration...")
    tts_dir = work_dir / "tts"
    beat_audio: list = []
    all_words: list[dict] = []
    time_offset = 0.0

    for i, beat in enumerate(script.beats):
        result = synthesize_beat(
            beat.narration,
            tts_dir,
            i,
            voice=settings.explainer_tts_voice,
            model=settings.explainer_tts_model,
            model_path=settings.explainer_tts_model_path,
            kokoro_model_path=settings.explainer_kokoro_model_path,
            kokoro_voices_path=settings.explainer_kokoro_voices_path,
            allow_placeholder=allow_placeholder,
        )
        beat_audio.append(result)
        if result.is_placeholder:
            has_placeholder = True
            placeholders.append(f"beat_{i}_tts")

        # Accumulate words with global timing
        for w in result.words:
            all_words.append(
                {
                    "word": w.word,
                    "start_s": w.start_s + time_offset,
                    "end_s": w.end_s + time_offset,
                }
            )
        time_offset += result.duration_s

    total_duration = time_offset
    _log.info("Total narration duration: %.1f s", total_duration)

    # Step 2: Render each beat's visual
    _log.info("Step 2: Rendering visuals...")
    beat_clips: list[Path] = []
    beat_durations: list[float] = []

    for i, (beat, audio) in enumerate(zip(script.beats, beat_audio, strict=True)):
        _log.info("  Rendering beat %d/%d: %s", i + 1, len(script.beats), beat.visual.type)
        clip_path, is_placeholder, actual_duration = render_beat(
            beat, i, audio, work_dir, scenes_dir, allow_placeholder=allow_placeholder
        )
        beat_clips.append(clip_path)
        beat_durations.append(actual_duration)
        if is_placeholder:
            has_placeholder = True
            placeholders.append(f"beat_{i}_visual")

    # Recalculate total duration from actual beat durations (I2)
    total_duration = sum(beat_durations)

    # Recalculate word timings with actual beat durations (I2)
    all_words = []
    time_offset = 0.0
    segments: list[tuple[float, float, bool]] = []
    for i, (audio, actual_dur) in enumerate(zip(beat_audio, beat_durations, strict=True)):
        # Scale word timings to actual beat duration
        scale = actual_dur / audio.duration_s if audio.duration_s > 0 else 1.0
        for w in audio.words:
            all_words.append(
                {
                    "word": w.word,
                    "start_s": w.start_s * scale + time_offset,
                    "end_s": w.end_s * scale + time_offset,
                    "beat": i,
                }
            )
        segments.append(
            (
                time_offset,
                time_offset + actual_dur,
                _is_equation_beat(script.beats[i], scenes_dir),
            )
        )
        time_offset += actual_dur

    # Step 3: Concatenate all beats
    _log.info("Step 3: Concatenating beats...")
    concat_path = work_dir / "concat.mp4"
    _concat_clips(beat_clips, concat_path)

    # Step 4: Add captions
    current_path = concat_path
    if with_captions and all_words:
        _log.info("Step 4: Adding captions...")
        ass_path = work_dir / "captions.ass"
        _create_segmented_caption_ass(all_words, segments, total_duration, ass_path)
        captioned_path = work_dir / "captioned.mp4"
        _burn_captions(concat_path, ass_path, captioned_path)
        current_path = captioned_path

    # Step 5: Add title banner
    if with_title:
        _log.info("Step 5: Adding title banner...")
        titled_path = work_dir / "titled.mp4"
        _add_title_banner(current_path, script.title, titled_path, total_duration)
        current_path = titled_path

    # Step 6: Mix background music (YouTube version)
    music_free_path = current_path
    has_music = False
    if with_music and script.music_path:
        music_p = Path(script.music_path)
        if music_p.exists():
            _log.info("Step 6: Mixing music...")
            with_music_path = work_dir / "with_music.mp4"
            _mix_music(current_path, music_p, with_music_path, script.music_volume)
            current_path = with_music_path
            has_music = True
        else:
            _log.warning("Music file not found: %s", script.music_path)

    # Step 7: Loudness normalization
    _log.info("Step 7: Normalizing loudness...")
    final_stem = f"{channel_slug}_final_placeholder" if has_placeholder else f"{channel_slug}_final"
    final_path = output_dir / f"{final_stem}.mp4"
    loudnorm_result = subprocess.run(
        _loudnorm_with_compression(str(current_path), str(final_path)),
        capture_output=True,
        timeout=120,
    )
    if loudnorm_result.returncode != 0:
        err = loudnorm_result.stderr.decode()[:200]
        raise ExplainerError(f"Loudness normalization failed: {err}")

    # Step 8: Create TikTok version (no music)
    tiktok_stem = f"{channel_slug}_final_tiktok"
    if has_placeholder:
        tiktok_stem += "_placeholder"
    tiktok_path = output_dir / f"{tiktok_stem}.mp4"
    tiktok_result = subprocess.run(
        _loudnorm_with_compression(str(music_free_path), str(tiktok_path)),
        capture_output=True,
        timeout=120,
    )
    if tiktok_result.returncode != 0:
        err = tiktok_result.stderr.decode()[:200]
        raise ExplainerError(f"TikTok loudness normalization failed: {err}")

    # Write manifest
    word_alignment = [
        {
            "beat": i,
            "method": audio.alignment,
            "fallback": audio.alignment not in ("whisper", "whisper_script"),
            "reason": audio.alignment_fallback_reason,
        }
        for i, audio in enumerate(beat_audio)
    ]
    manifest = {
        "title": script.title,
        "channel": script.effective_channel_name(),
        "channel_slug": channel_slug,
        "vault": vault,
        "duration_s": total_duration,
        "beats": len(script.beats),
        "output": str(final_path),
        "tiktok": str(tiktok_path),
        "rendered_at": datetime.now(timezone.utc).isoformat(),
        "has_captions": with_captions,
        "has_title": with_title,
        "has_music": has_music,
        "is_placeholder": has_placeholder,
        "placeholders": placeholders,  # (I1) List what used placeholders
        "alignment_fallback": any(item["fallback"] for item in word_alignment),
        "word_alignment": word_alignment,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    _log.info("Done! Output: %s%s", final_path, " (placeholder)" if has_placeholder else "")
    return manifest


# ---------------------------------------------------------------------------
# Register built-in renderers (done at import time)
# ---------------------------------------------------------------------------


def _init_renderers():
    """Initialize the renderer registry with built-in renderers."""
    # Import renderers to trigger registration
    from . import blender_render, manim_render  # noqa: F401
    from .models import VisualType

    # Register image renderer inline (simple)
    @register_renderer(VisualType.IMAGE.value)
    class ImageRenderer:
        def render(
            self,
            scene_name: str,
            output_dir: Path,
            duration_s: float,
            *,
            equation: str | None = None,
            scene_file: Path | None = None,
            sim_data: Path | None = None,
            allow_placeholder: bool = False,
            image_path: str | None = None,
        ) -> tuple[Path, bool]:
            if not image_path or not Path(image_path).exists():
                if allow_placeholder:
                    return _create_placeholder_video(
                        output_dir / f"{scene_name}.mp4", duration_s, "Missing image"
                    ), True
                raise ExplainerError(f"Image not found: {image_path}")

            video_path = output_dir / "image_clip.mp4"
            cmd = [
                _ffmpeg_path(),
                "-y",
                "-loop",
                "1",
                "-i",
                str(image_path),
                "-t",
                str(duration_s),
                "-vf",
                f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
                f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2",
                *_encode_opts(),
                str(video_path),
            ]
            ok, err = _run_ffmpeg(cmd, timeout=60)
            if not ok:
                raise ExplainerError(f"Image-to-video failed: {err}")
            return video_path, False


_init_renderers()
