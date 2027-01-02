"""Manim integration for equation and graph rendering.

Renders Manim (Community Edition) scenes to video clips. Each beat with
`visual.type == "manim"` gets its scene rendered at 1080x1920 (9:16).

Manim must be installed separately: `pip install manim`. The module
detects whether Manim is available and raises an error when it's not
(unless allow_placeholder is True).

Scene files live in the bundled explainer/scenes folder or a custom path.
The pipeline passes equation LaTeX and simulation data via environment
variables so scenes can be written generically.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path
from textwrap import dedent

from ..config import settings

_log = logging.getLogger(__name__)

# Vertical Short resolution (9:16)
WIDTH, HEIGHT = 1080, 1920
FPS = 30

# Manim quality presets
QUALITY_MAP = {
    "low": "-ql",  # 480p, fast iteration
    "medium": "-qm",  # 720p
    "high": "-qh",  # 1080p
    "production": "-qp",  # 1440p
}

# Valid scene name pattern (I4 - validate to prevent code injection)
SCENE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ManimError(RuntimeError):
    """Manim rendering failed."""


class MissingToolError(ManimError):
    """Manim is not installed."""


def _validate_scene_name(name: str) -> str:
    """Validate scene name is a valid Python identifier (I4).

    Raises ManimError if invalid.
    """
    if not SCENE_NAME_PATTERN.match(name):
        raise ManimError(
            f"Invalid scene name {name!r}: must be a valid Python identifier "
            "(letters, numbers, underscores, starting with letter or underscore)"
        )
    return name


def _ffmpeg_path() -> str:
    """Get configured ffmpeg path."""
    return str(settings.ffmpeg_path) if settings.ffmpeg_path else "ffmpeg"


def _manim_available() -> bool:
    """Check if Manim CLI is installed."""
    try:
        r = subprocess.run(
            ["manim", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _create_placeholder_video(
    output_path: Path, duration_s: float, text: str, *, allow_placeholder: bool
) -> Path:
    """Create a placeholder video with text (when Manim is unavailable)."""
    if not allow_placeholder:
        raise MissingToolError(
            "Manim is not installed. Install it with 'pip install manim' or set "
            "EXPLAINER_ALLOW_PLACEHOLDER=true to use placeholder videos."
        )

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
        raise ManimError(f"ffmpeg placeholder failed: {r.stderr.decode()[:200]}")

    # Mark as placeholder in filename
    placeholder_path = output_path.with_name(f"{output_path.stem}_placeholder.mp4")
    output_path.rename(placeholder_path)
    return placeholder_path


def _generate_equation_scene(equation: str, scene_name: str, duration_s: float) -> str:
    """Generate a Manim scene file that displays an equation.

    Uses repr() for the equation string to avoid escaping issues (C3).
    The scene times itself to the narration duration (I2).
    """
    _validate_scene_name(scene_name)
    # Use repr() for safe string embedding (C3 - no double escaping)
    return dedent(f"""
        from manim import *

        class {scene_name}(Scene):
            def construct(self):
                # Vertical Short aspect ratio
                self.camera.frame_width = 9
                self.camera.frame_height = 16

                eq = MathTex({equation!r})
                eq.scale(1.5)
                eq.set_color(WHITE)
                # Keep the equation above the lower band used for equation-beat captions.
                if eq.width > 8.2:
                    eq.scale_to_fit_width(8.2)
                if eq.height > 7.0:
                    eq.scale_to_fit_height(7.0)
                eq.move_to([0, 1.25, 0])

                duration = {duration_s}
                fade_time = min(0.5, duration * 0.1)
                hold_time = duration - 2 * fade_time

                self.play(FadeIn(eq), run_time=fade_time)
                self.wait(hold_time)
                self.play(FadeOut(eq), run_time=fade_time)
    """).strip()


def _generate_sim_scene(data_path: Path, scene_name: str, duration_s: float) -> str:
    """Generate a Manim scene that animates simulation data.

    Uses environment variable for data path to avoid escaping issues (I4).
    """
    _validate_scene_name(scene_name)
    # Use environment variable for path to avoid escaping issues (I4)
    return dedent(f"""
        from manim import *
        import json
        import os

        class {scene_name}(Scene):
            def construct(self):
                self.camera.frame_width = 9
                self.camera.frame_height = 16

                data_path = os.environ.get("EXPLAINER_SIM_DATA")
                if not data_path:
                    self.add(Text("No simulation data", font_size=36))
                    self.wait({duration_s})
                    return

                try:
                    with open(data_path) as f:
                        data = json.load(f)
                except FileNotFoundError:
                    self.add(Text("Simulation data not found", font_size=36))
                    self.wait({duration_s})
                    return

                bodies = {{b["id"]: b for b in data.get("bodies", [])}}
                frames = data.get("frames", [])
                if not frames:
                    self.add(Text("No simulation frames", font_size=36))
                    self.wait({duration_s})
                    return

                # Create dots for each body
                dots = {{}}
                for bid, body in bodies.items():
                    color = body.get("color", "#FFFFFF")
                    dots[bid] = Dot(color=color, radius=0.1)
                    self.add(dots[bid])

                # Frame duration from meta or calculate
                meta_dt = data.get("meta", {{}}).get("frame_dt", 0.033)  # ~30fps default
                target_duration = {duration_s}
                actual_frames = len(frames)
                frame_time = target_duration / actual_frames if actual_frames else meta_dt

                # Animate through frames
                for frame in frames:
                    positions = frame.get("positions", {{}})
                    for bid, pos in positions.items():
                        if bid in dots:
                            # Scale positions to fit frame
                            x, y = pos[0] * 2, pos[1] * 2
                            dots[bid].move_to([x, y, 0])
                    self.wait(frame_time)
    """).strip()


def render_manim_scene(
    scene_name: str,
    output_dir: Path,
    duration_s: float,
    *,
    equation: str | None = None,
    scene_file: Path | None = None,
    sim_data: Path | None = None,
    quality: str = "medium",
    allow_placeholder: bool = False,
) -> Path:
    """Render a Manim scene to a video file.

    Args:
        scene_name: Name of the Manim Scene class.
        output_dir: Directory to write output video.
        duration_s: Target duration for the scene.
        equation: LaTeX equation to display (generates a scene if no scene_file).
        scene_file: Path to existing .py file with the scene.
        sim_data: Path to simulation data JSON for animation.
        quality: Render quality ("low", "medium", "high", "production").
        allow_placeholder: If True, create placeholder video when Manim is missing.

    Returns:
        Path to the rendered video file.

    Raises:
        MissingToolError: When Manim is not installed and allow_placeholder is False.
        ManimError: When rendering fails.
    """
    _validate_scene_name(scene_name)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{scene_name}.mp4"

    if not _manim_available():
        label = equation[:30] if equation else scene_name
        return _create_placeholder_video(
            output_path, duration_s, label, allow_placeholder=allow_placeholder
        )

    # Generate or use existing scene file
    if scene_file and scene_file.exists():
        py_file = scene_file
    elif equation:
        py_file = output_dir / f"{scene_name}.py"
        py_file.write_text(_generate_equation_scene(equation, scene_name, duration_s))
    elif sim_data:
        if not sim_data.exists():
            if not allow_placeholder:
                raise ManimError(f"Simulation data not found: {sim_data}")
            return _create_placeholder_video(
                output_path, duration_s, "Missing sim data", allow_placeholder=True
            )
        py_file = output_dir / f"{scene_name}.py"
        py_file.write_text(_generate_sim_scene(sim_data, scene_name, duration_s))
    else:
        if not allow_placeholder:
            raise ManimError(
                f"No scene_file, equation, or sim_data provided for scene {scene_name}"
            )
        return _create_placeholder_video(
            output_path, duration_s, scene_name, allow_placeholder=True
        )

    # Build Manim command - use -r for resolution (Manim 0.22+ syntax) (C2)
    quality_flag = QUALITY_MAP.get(quality, "-qm")
    cmd = [
        "manim",
        "render",
        quality_flag,
        "--fps",
        str(FPS),
        "-r",
        f"{WIDTH},{HEIGHT}",
        "-o",
        output_path.name,
        str(py_file),
        scene_name,
    ]

    env = os.environ.copy()
    if sim_data:
        env["EXPLAINER_SIM_DATA"] = str(sim_data)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,  # 5 min timeout
            cwd=output_dir,
            env=env,
        )
        if proc.returncode != 0:
            _log.error("Manim render failed: %s", proc.stderr[-1000:])
            if allow_placeholder:
                return _create_placeholder_video(
                    output_path, duration_s, scene_name, allow_placeholder=True
                )
            raise ManimError(f"Manim render failed: {proc.stderr[-500:]}")
    except subprocess.TimeoutExpired as e:
        _log.error("Manim render timed out for %s", scene_name)
        if allow_placeholder:
            return _create_placeholder_video(
                output_path, duration_s, scene_name, allow_placeholder=True
            )
        raise ManimError(f"Manim render timed out for {scene_name}") from e

    # Manim outputs to media/videos/... — find and move the file
    media_dir = output_dir / "media" / "videos"
    if media_dir.exists():
        for video in media_dir.rglob("*.mp4"):
            if scene_name in video.name:
                video.rename(output_path)
                break

    if not output_path.exists():
        if allow_placeholder:
            _log.warning("Manim output not found; creating placeholder")
            return _create_placeholder_video(
                output_path, duration_s, scene_name, allow_placeholder=True
            )
        raise ManimError(f"Manim did not produce output: {output_path}")

    return output_path


# Register with the renderer registry
def _register():
    from .pipeline import register_renderer

    @register_renderer("manim")
    class ManimRenderer:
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
            path = render_manim_scene(
                scene_name,
                output_dir,
                duration_s,
                equation=equation,
                scene_file=scene_file,
                sim_data=sim_data,
                allow_placeholder=allow_placeholder,
            )
            is_placeholder = "_placeholder" in path.name
            return path, is_placeholder


_register()
