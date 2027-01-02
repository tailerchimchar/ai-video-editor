"""Manim integration for equation and graph rendering.

Renders Manim (Community Edition) scenes to video clips. Each beat with
`visual.type == "manim"` gets its scene rendered at 1080x1920 (9:16).

Manim must be installed separately: `pip install manim`. The module
detects whether Manim is available and falls back to placeholder frames
when it's not (so tests can run without the heavy dependency).

Scene files live in `WORKSPACE/explainer/scenes/` or a custom path.
The pipeline passes equation LaTeX and simulation data via environment
variables so scenes can be written generically.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from textwrap import dedent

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


def _create_placeholder_video(output_path: Path, duration_s: float, text: str) -> None:
    """Create a placeholder video with text (when Manim is unavailable)."""
    # Use ffmpeg to create a solid color video with centered text
    safe_text = text.replace("'", "'\\''")[:50]  # escape and truncate
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x1a1a2e:s={WIDTH}x{HEIGHT}:d={duration_s}:r={FPS}",
        "-vf",
        f"drawtext=text='{safe_text}':fontsize=48:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    subprocess.run(cmd, capture_output=True, timeout=60)


def _generate_equation_scene(equation: str, scene_name: str) -> str:
    """Generate a Manim scene file that displays an equation.

    Returns the Python source code for a scene that:
    1. Fades in the equation
    2. Holds for a moment
    3. Fades out
    """
    # Escape backslashes for Python string
    escaped_eq = equation.replace("\\", "\\\\")
    return dedent(f'''
        from manim import *

        class {scene_name}(Scene):
            def construct(self):
                # Vertical Short aspect ratio
                self.camera.frame_width = 9
                self.camera.frame_height = 16

                eq = MathTex(r"{escaped_eq}")
                eq.scale(1.5)
                eq.set_color(WHITE)

                self.play(FadeIn(eq), run_time=0.5)
                self.wait(2)
                self.play(FadeOut(eq), run_time=0.5)
    ''').strip()


def _generate_sim_scene(data_path: str, scene_name: str) -> str:
    """Generate a Manim scene that animates simulation data.

    The scene reads trajectory data from JSON and animates body positions.
    """
    return dedent(f'''
        from manim import *
        import json
        import os

        class {scene_name}(Scene):
            def construct(self):
                self.camera.frame_width = 9
                self.camera.frame_height = 16

                data_path = os.environ.get("EXPLAINER_SIM_DATA", "{data_path}")
                try:
                    with open(data_path) as f:
                        data = json.load(f)
                except FileNotFoundError:
                    self.add(Text("Simulation data not found", font_size=36))
                    self.wait(3)
                    return

                bodies = {{b["id"]: b for b in data.get("bodies", [])}}
                frames = data.get("frames", [])
                if not frames:
                    self.add(Text("No simulation frames", font_size=36))
                    self.wait(3)
                    return

                # Create dots for each body
                dots = {{}}
                for bid, body in bodies.items():
                    color = body.get("color", "#FFFFFF")
                    dots[bid] = Dot(color=color, radius=0.1)
                    self.add(dots[bid])

                # Animate through frames
                dt = data.get("meta", {{}}).get("dt", 0.01)
                for frame in frames:
                    positions = frame.get("positions", {{}})
                    for bid, pos in positions.items():
                        if bid in dots:
                            # Scale positions to fit frame
                            x, y = pos[0] * 2, pos[1] * 2
                            dots[bid].move_to([x, y, 0])
                    self.wait(dt)
    ''').strip()


def render_manim_scene(
    scene_name: str,
    output_dir: Path,
    duration_s: float,
    *,
    equation: str | None = None,
    scene_file: Path | None = None,
    sim_data: Path | None = None,
    quality: str = "medium",
) -> Path:
    """Render a Manim scene to a video file.

    Args:
        scene_name: Name of the Manim Scene class.
        output_dir: Directory to write output video.
        duration_s: Target duration (used for placeholder if Manim unavailable).
        equation: LaTeX equation to display (generates a scene if no scene_file).
        scene_file: Path to existing .py file with the scene.
        sim_data: Path to simulation data JSON for animation.
        quality: Render quality ("low", "medium", "high", "production").

    Returns:
        Path to the rendered video file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{scene_name}.mp4"

    if not _manim_available():
        _log.warning("Manim not installed; creating placeholder video")
        label = equation[:30] if equation else scene_name
        _create_placeholder_video(output_path, duration_s, label)
        return output_path

    # Generate or use existing scene file
    if scene_file and scene_file.exists():
        py_file = scene_file
    elif equation:
        # Generate a temporary scene file for the equation
        py_file = output_dir / f"{scene_name}.py"
        py_file.write_text(_generate_equation_scene(equation, scene_name))
    elif sim_data:
        py_file = output_dir / f"{scene_name}.py"
        py_file.write_text(_generate_sim_scene(str(sim_data), scene_name))
    else:
        _log.error("No scene_file, equation, or sim_data provided")
        _create_placeholder_video(output_path, duration_s, scene_name)
        return output_path

    # Build Manim command
    quality_flag = QUALITY_MAP.get(quality, "-qm")
    cmd = [
        "manim",
        "render",
        quality_flag,
        "--fps",
        str(FPS),
        "--pixel_width",
        str(WIDTH),
        "--pixel_height",
        str(HEIGHT),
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
            _create_placeholder_video(output_path, duration_s, scene_name)
    except subprocess.TimeoutExpired:
        _log.error("Manim render timed out for %s", scene_name)
        _create_placeholder_video(output_path, duration_s, scene_name)

    # Manim outputs to media/videos/... — find and move the file
    media_dir = output_dir / "media" / "videos"
    if media_dir.exists():
        for video in media_dir.rglob("*.mp4"):
            if scene_name in video.name:
                video.rename(output_path)
                break

    if not output_path.exists():
        _log.warning("Manim output not found; creating placeholder")
        _create_placeholder_video(output_path, duration_s, scene_name)

    return output_path
