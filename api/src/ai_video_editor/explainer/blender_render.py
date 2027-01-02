"""Blender integration for 3D scene rendering.

Renders Blender scenes to video clips for 3D visualizations like
spacetime curvature, gravitational waves, and particle interactions.

Blender must be installed with bpy scripting support. The module
detects whether Blender is available and raises an error when it's not
(unless allow_placeholder is True).

Scene templates live in `WORKSPACE/explainer/blender/`. Simulation data
from OCaml can be passed via environment variables or JSON files.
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


class BlenderError(RuntimeError):
    """Blender rendering failed."""


class MissingToolError(BlenderError):
    """Blender is not installed."""


def _blender_available() -> bool:
    """Check if Blender CLI is installed."""
    try:
        r = subprocess.run(
            ["blender", "--version"],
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
    """Create a placeholder video with text (when Blender is unavailable)."""
    if not allow_placeholder:
        raise MissingToolError(
            "Blender is not installed. Install it from https://www.blender.org/ "
            "or set EXPLAINER_ALLOW_PLACEHOLDER=true to use placeholder videos."
        )

    safe_text = text.replace("'", "'\\''")[:50]
    vf = f"drawtext=text='[3D] {safe_text}':fontsize=48:fontcolor=white"
    vf += ":x=(w-text_w)/2:y=(h-text_h)/2"
    cmd = [
        "ffmpeg",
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


def _generate_orbit_scene(data_path: str) -> str:
    """Generate a Blender Python script that animates orbit simulation data."""
    return dedent(f'''
        import bpy
        import json
        import math
        import os

        # Clear scene
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete()

        # Set render settings
        scene = bpy.context.scene
        scene.render.resolution_x = {WIDTH}
        scene.render.resolution_y = {HEIGHT}
        scene.render.fps = {FPS}

        # Load simulation data
        data_path = os.environ.get("EXPLAINER_SIM_DATA", "{data_path}")
        try:
            with open(data_path) as f:
                data = json.load(f)
        except FileNotFoundError:
            print(f"Simulation data not found: {{data_path}}")
            data = {{"frames": [], "bodies": []}}

        bodies = {{b["id"]: b for b in data.get("bodies", [])}}
        frames = data.get("frames", [])

        # Create spheres for bodies
        objects = {{}}
        for bid, body in bodies.items():
            mass = body.get("mass", 1.0)
            radius = max(0.1, math.log10(mass + 1) * 0.2)
            bpy.ops.mesh.primitive_uv_sphere_add(radius=radius)
            obj = bpy.context.active_object
            obj.name = bid
            objects[bid] = obj

            # Set color based on body properties
            mat = bpy.data.materials.new(name=f"mat_{{bid}}")
            mat.use_nodes = True
            color = body.get("color", [1.0, 0.8, 0.2, 1.0])
            if isinstance(color, str):
                color = [1.0, 0.8, 0.2, 1.0]  # default gold
            mat.node_tree.nodes["Principled BSDF"].inputs[0].default_value = color
            obj.data.materials.append(mat)

        # Animate through frames
        for frame_idx, frame in enumerate(frames):
            scene.frame_set(frame_idx + 1)
            positions = frame.get("positions", {{}})
            for bid, pos in positions.items():
                if bid in objects:
                    objects[bid].location = (pos[0], pos[1], pos[2] if len(pos) > 2 else 0)
                    objects[bid].keyframe_insert(data_path="location", frame=frame_idx + 1)

        # Set frame range
        scene.frame_start = 1
        scene.frame_end = len(frames) or 1

        # Add camera
        bpy.ops.object.camera_add(location=(0, -10, 5), rotation=(math.radians(60), 0, 0))
        scene.camera = bpy.context.active_object

        # Add light
        bpy.ops.object.light_add(type='SUN', location=(5, -5, 10))
    ''').strip()


def render_blender_scene(
    scene_name: str,
    output_dir: Path,
    duration_s: float,
    *,
    blend_file: Path | None = None,
    script: str | None = None,
    sim_data: Path | None = None,
    allow_placeholder: bool = False,
) -> Path:
    """Render a Blender scene to a video file.

    Args:
        scene_name: Name for the output file.
        output_dir: Directory to write output video.
        duration_s: Target duration (used for placeholder if Blender unavailable).
        blend_file: Path to existing .blend file.
        script: Blender Python script to execute.
        sim_data: Path to simulation data JSON for procedural animation.
        allow_placeholder: If True, create placeholder video when Blender is missing.

    Returns:
        Path to the rendered video file.

    Raises:
        MissingToolError: When Blender is not installed and allow_placeholder is False.
        BlenderError: When rendering fails.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{scene_name}.mp4"

    if not _blender_available():
        return _create_placeholder_video(
            output_path, duration_s, scene_name, allow_placeholder=allow_placeholder
        )

    # Set up environment with simulation data path
    env = os.environ.copy()
    if sim_data:
        if not sim_data.exists():
            if not allow_placeholder:
                raise BlenderError(f"Simulation data not found: {sim_data}")
            return _create_placeholder_video(
                output_path, duration_s, "Missing sim data", allow_placeholder=True
            )
        env["EXPLAINER_SIM_DATA"] = str(sim_data)

    # Generate script for simulation data if no explicit script
    if sim_data and not script and not blend_file:
        script = _generate_orbit_scene(str(sim_data))

    # Build Blender command
    temp_output = output_dir / f"{scene_name}_####.png"

    if blend_file and blend_file.exists():
        cmd = [
            "blender",
            "-b",  # background mode
            str(blend_file),
            "-o",
            str(temp_output),
            "-F",
            "PNG",
            "-a",  # render animation
        ]
        if script:
            script_file = output_dir / f"{scene_name}_script.py"
            script_file.write_text(script)
            cmd.extend(["--python", str(script_file)])
    elif script:
        script_file = output_dir / f"{scene_name}_script.py"
        script_file.write_text(script)
        cmd = [
            "blender",
            "-b",
            "--python",
            str(script_file),
            "-o",
            str(temp_output),
            "-F",
            "PNG",
            "-a",
        ]
    else:
        if not allow_placeholder:
            raise BlenderError("No blend_file, script, or sim_data provided")
        return _create_placeholder_video(
            output_path, duration_s, scene_name, allow_placeholder=True
        )

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,  # 10 min timeout for 3D rendering
            cwd=output_dir,
            env=env,
        )
        if proc.returncode != 0:
            _log.error("Blender render failed: %s", proc.stderr[-1000:])
            if allow_placeholder:
                return _create_placeholder_video(
                    output_path, duration_s, scene_name, allow_placeholder=True
                )
            raise BlenderError(f"Blender render failed: {proc.stderr[-500:]}")
    except subprocess.TimeoutExpired as e:
        _log.error("Blender render timed out for %s", scene_name)
        if allow_placeholder:
            return _create_placeholder_video(
                output_path, duration_s, scene_name, allow_placeholder=True
            )
        raise BlenderError(f"Blender render timed out for {scene_name}") from e

    # Combine rendered frames to video
    frames_pattern = str(output_dir / f"{scene_name}_%04d.png")
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(FPS),
        "-i",
        frames_pattern,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    r = subprocess.run(ffmpeg_cmd, capture_output=True, timeout=120)
    if r.returncode != 0:
        if allow_placeholder:
            _log.warning("ffmpeg frame combination failed; creating placeholder")
            return _create_placeholder_video(
                output_path, duration_s, scene_name, allow_placeholder=True
            )
        raise BlenderError(f"ffmpeg failed to combine frames: {r.stderr.decode()[:200]}")

    if not output_path.exists():
        if allow_placeholder:
            _log.warning("Blender output not found; creating placeholder")
            return _create_placeholder_video(
                output_path, duration_s, scene_name, allow_placeholder=True
            )
        raise BlenderError(f"Blender did not produce output: {output_path}")

    return output_path
