"""Explainer Short rendering pipeline.

Orchestrates the full workflow:
1. Parse script JSON → beats
2. Synthesize narration (TTS) → per-beat audio + word timings
3. Render visuals (Manim/Blender/image) → per-beat video clips
4. Compose: concat clips, add captions, title banner, music, loudness norm
5. Export final MP4 + music-free TikTok version

Reuses the shared engine (compile, captions, loudness) so the explainer
pipeline benefits from existing battle-tested code.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from ..story.render import _run_ffmpeg
from .blender_render import render_blender_scene
from .manim_render import render_manim_scene
from .models import Beat, ExplainerScript, VisualType
from .tts import TTSResult, synthesize_beat

_log = logging.getLogger(__name__)

# Output resolution (9:16 vertical)
WIDTH, HEIGHT = 1080, 1920
FPS = 30


class ExplainerError(RuntimeError):
    """Pipeline error with context about which step failed."""


class ExplainerDisabledError(ExplainerError):
    """The explainer pipeline is disabled."""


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


def _merge_audio_video(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    *,
    target_duration: float | None = None,
) -> None:
    """Merge audio track onto video, adjusting video duration if needed."""
    cmd = [
        "ffmpeg",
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


def _create_caption_ass(
    words: list[dict],
    duration_s: float,
    output_path: Path,
) -> None:
    """Create ASS caption file for word-timed captions.

    Uses the existing caption_ass module for consistent styling with
    the gaming Shorts.
    """
    from ..caption_ass import CaptionLook, build_caption_ass

    look = CaptionLook(
        size=72,  # slightly smaller for vertical
        margin_x=60,
    )

    # Convert to the format expected by build_caption_ass
    word_data = [{"word": w["word"], "start": w["start_s"], "end": w["end_s"]} for w in words]

    ass_content = build_caption_ass(
        word_data,
        preset="pop",
        play_w=WIDTH,
        play_h=HEIGHT,
        look=look,
    )
    output_path.write_text(ass_content, encoding="utf-8")


def _burn_captions(
    video_path: Path,
    ass_path: Path,
    output_path: Path,
) -> None:
    """Burn ASS captions into video."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"ass={ass_path}",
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
        bottom=200,  # below title area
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
    """Build loudnorm command with light compression before loudnorm.

    Applies light compression to reach about -14 LUFS with a -1 dBTP peak,
    which sounds better for voice-over content on mobile platforms.
    """
    # Light compression: 3:1 ratio, -18 dB threshold, 10ms attack, 100ms release
    # Then EBU R128 loudnorm to -14 LUFS with -1 dBTP true peak
    return [
        "ffmpeg",
        "-y",
        "-i",
        input_path,
        "-af",
        "acompressor=ratio=3:threshold=-18dB:attack=10:release=100,loudnorm=I=-14:TP=-1:LRA=11",
        "-c:v",
        "copy",
        output_path,
    ]


def render_beat(
    beat: Beat,
    beat_index: int,
    audio_result: TTSResult,
    work_dir: Path,
    scenes_dir: Path | None = None,
    *,
    allow_placeholder: bool = False,
) -> tuple[Path, bool]:
    """Render one beat: visual + audio merged.

    Returns (video_path, is_placeholder).
    """
    beat_dir = work_dir / f"beat_{beat_index:02d}"
    beat_dir.mkdir(parents=True, exist_ok=True)

    duration_s = audio_result.duration_s
    if beat.duration_override_s:
        duration_s = beat.duration_override_s

    is_placeholder = audio_result.is_placeholder
    video_path: Path

    # Render visual based on type
    visual = beat.visual
    if visual.type == VisualType.MANIM:
        scene_file = None
        if scenes_dir and visual.scene:
            candidate = scenes_dir / f"{visual.scene}.py"
            if candidate.exists():
                scene_file = candidate

        sim_data = Path(visual.data) if visual.data else None

        video_path = render_manim_scene(
            visual.scene or f"Beat{beat_index}",
            beat_dir,
            duration_s,
            equation=beat.equation,
            scene_file=scene_file,
            sim_data=sim_data,
            allow_placeholder=allow_placeholder,
        )
        if "_placeholder" in video_path.name:
            is_placeholder = True

    elif visual.type == VisualType.BLENDER:
        script_file = None
        if scenes_dir and visual.scene:
            candidate = scenes_dir / f"{visual.scene}.py"
            if candidate.exists():
                script_file = candidate

        sim_data = Path(visual.data) if visual.data else None

        video_path = render_blender_scene(
            visual.scene or f"Beat{beat_index}",
            beat_dir,
            duration_s,
            script_file=script_file,
            sim_data=sim_data,
            allow_placeholder=allow_placeholder,
        )
        if "_placeholder" in video_path.name:
            is_placeholder = True

    elif visual.type == VisualType.IMAGE:
        # Create video from static image
        image_path = visual.image
        if not image_path or not Path(image_path).exists():
            raise ExplainerError(f"Image not found: {image_path}")

        video_path = beat_dir / "image_clip.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(image_path),
            "-t",
            str(duration_s),
            "-vf",
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2",
            *_encode_opts(),
            str(video_path),
        ]
        ok, err = _run_ffmpeg(cmd, timeout=60)
        if not ok:
            raise ExplainerError(f"Image-to-video failed: {err}")
    else:
        raise ExplainerError(f"Unknown visual type: {visual.type}")

    # Merge audio onto video
    merged_path = beat_dir / "merged.mp4"
    _merge_audio_video(video_path, audio_result.audio_path, merged_path)

    return merged_path, is_placeholder


def render_explainer(
    script: ExplainerScript,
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
    # Check if explainer pipeline is enabled
    if not settings.explainer_enabled:
        raise ExplainerDisabledError(
            "Explainer pipeline is disabled. Set EXPLAINER_ENABLED=true to enable."
        )

    # Use allow_placeholder from settings if not explicitly set
    allow_placeholder = allow_placeholder or settings.explainer_allow_placeholder

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / "_work"
    work_dir.mkdir(exist_ok=True)

    _log.info("Rendering explainer: %s (%d beats)", script.title, len(script.beats))

    # Track whether any component used a placeholder
    has_placeholder = False

    # Step 1: Synthesize all narration
    _log.info("Step 1: Synthesizing narration...")
    tts_dir = work_dir / "tts"
    beat_audio: list[TTSResult] = []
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
    for i, (beat, audio) in enumerate(zip(script.beats, beat_audio, strict=True)):
        _log.info("  Rendering beat %d/%d: %s", i + 1, len(script.beats), beat.visual.type)
        clip_path, is_placeholder = render_beat(
            beat, i, audio, work_dir, scenes_dir, allow_placeholder=allow_placeholder
        )
        beat_clips.append(clip_path)
        if is_placeholder:
            has_placeholder = True

    # Step 3: Concatenate all beats
    _log.info("Step 3: Concatenating beats...")
    concat_path = work_dir / "concat.mp4"
    _concat_clips(beat_clips, concat_path)

    # Step 4: Add captions
    if with_captions and all_words:
        _log.info("Step 4: Adding captions...")
        ass_path = work_dir / "captions.ass"
        _create_caption_ass(all_words, total_duration, ass_path)
        captioned_path = work_dir / "captioned.mp4"
        _burn_captions(concat_path, ass_path, captioned_path)
        current_path = captioned_path
    else:
        current_path = concat_path

    # Step 5: Add title banner
    if with_title:
        _log.info("Step 5: Adding title banner...")
        titled_path = work_dir / "titled.mp4"
        _add_title_banner(current_path, script.title, titled_path, total_duration)
        current_path = titled_path

    # Step 6: Mix background music (YouTube version)
    music_free_path = current_path  # save pre-music version for TikTok
    if with_music and script.music_path and Path(script.music_path).exists():
        _log.info("Step 6: Mixing music...")
        with_music_path = work_dir / "with_music.mp4"
        _mix_music(current_path, Path(script.music_path), with_music_path, script.music_volume)
        current_path = with_music_path

    # Step 7: Loudness normalization (with light compression for voice clarity)
    _log.info("Step 7: Normalizing loudness...")
    # Mark placeholder in filename if any component used placeholder
    final_stem = "final_placeholder" if has_placeholder else "final"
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
    tiktok_stem = "final_tiktok_placeholder" if has_placeholder else "final_tiktok"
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
    manifest = {
        "title": script.title,
        "channel": script.effective_channel_name(),
        "duration_s": total_duration,
        "beats": len(script.beats),
        "output": str(final_path),
        "tiktok": str(tiktok_path),
        "rendered_at": datetime.now(timezone.utc).isoformat(),
        "has_captions": with_captions,
        "has_title": with_title,
        "has_music": with_music and script.music_path is not None,
        "is_placeholder": has_placeholder,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    _log.info("Done! Output: %s%s", final_path, " (placeholder)" if has_placeholder else "")
    return manifest
