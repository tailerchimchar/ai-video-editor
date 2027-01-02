"""Blender integration stub for 3D scene rendering.

Blender support is not yet implemented. This module provides a stub
renderer that always creates a placeholder video or raises an error.

When Blender is needed, implement:
- Cycles (CPU) rendering as per vault notes
- Simulation data animation
- 3D scene composition
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from ..config import settings

_log = logging.getLogger(__name__)

# Vertical Short resolution (9:16)
WIDTH, HEIGHT = 1080, 1920
FPS = 30


class BlenderError(RuntimeError):
    """Blender rendering failed."""


class MissingToolError(BlenderError):
    """Blender is not installed or not implemented."""


def _ffmpeg_path() -> str:
    """Get configured ffmpeg path."""
    return str(settings.ffmpeg_path) if settings.ffmpeg_path else "ffmpeg"


def _create_placeholder_video(
    output_path: Path, duration_s: float, text: str, *, allow_placeholder: bool
) -> Path:
    """Create a placeholder video with text."""
    if not allow_placeholder:
        raise MissingToolError(
            "Blender rendering is not yet implemented. Set "
            "EXPLAINER_ALLOW_PLACEHOLDER=true to use placeholder videos."
        )

    safe_text = text.replace("'", "")[:50]
    vf = (
        "drawtext=text='PLACEHOLDER':fontsize=84:fontcolor=yellow:"
        "x=(w-text_w)/2:y=h*0.25,"
        f"drawtext=text='[3D] {safe_text}':fontsize=48:fontcolor=white"
    )
    vf += ":x=(w-text_w)/2:y=h*0.32"
    cmd = [
        _ffmpeg_path(),
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x2d2d44:s={WIDTH}x{HEIGHT}:d={duration_s}:r={FPS}",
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
        raise BlenderError(f"ffmpeg placeholder failed: {r.stderr.decode()[:200]}")

    # Mark as placeholder in filename
    placeholder_path = output_path.with_name(f"{output_path.stem}_placeholder.mp4")
    output_path.rename(placeholder_path)
    return placeholder_path


def render_blender_scene(
    scene_name: str,
    output_dir: Path,
    duration_s: float,
    *,
    blend_file: Path | None = None,
    script: str | None = None,
    script_file: Path | None = None,
    sim_data: Path | None = None,
    allow_placeholder: bool = False,
) -> Path:
    """Render a Blender scene to a video file.

    Currently a stub that always creates a placeholder.

    Args:
        scene_name: Name for the output file.
        output_dir: Directory to write output video.
        duration_s: Target duration.
        blend_file: Path to existing .blend file (not implemented).
        script: Blender Python script to execute (not implemented).
        script_file: Path to Blender Python script (not implemented).
        sim_data: Path to simulation data JSON (not implemented).
        allow_placeholder: If True, create placeholder video.

    Returns:
        Path to the placeholder video file.

    Raises:
        MissingToolError: When allow_placeholder is False.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{scene_name}.mp4"

    _log.info("Blender rendering not implemented; creating placeholder for %s", scene_name)
    return _create_placeholder_video(
        output_path, duration_s, scene_name, allow_placeholder=allow_placeholder
    )


# Register with the renderer registry
def _register():
    from .pipeline import register_renderer

    @register_renderer("blender")
    class BlenderRenderer:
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
            path = render_blender_scene(
                scene_name,
                output_dir,
                duration_s,
                script_file=scene_file,
                sim_data=sim_data,
                allow_placeholder=allow_placeholder,
            )
            return path, True  # Always a placeholder for now


_register()
