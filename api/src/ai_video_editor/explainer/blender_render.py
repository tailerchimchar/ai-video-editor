"""Blender integration stub for 3D scene rendering.

Renders Blender scenes via bpy scripting. Each beat with
`visual.type == "blender"` gets its scene rendered at 1080x1920 (9:16).

Blender must be installed separately. The module detects whether Blender
is available and falls back to placeholder frames when it's not.

Scene scripts live in `WORKSPACE/explainer/blender/` or a custom path.
Simulation data is passed via environment variable `EXPLAINER_SIM_DATA`.

This is a stub implementation. Full Blender support requires:
1. Pre-made .blend templates for common scenes (orbits, waves, etc.)
2. bpy scripting to modify scenes with data
3. Cycles CPU rendering with denoiser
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


def _create_placeholder_video(output_path: Path, duration_s: float, text: str) -> None:
    """Create a placeholder video with text (when Blender is unavailable)."""
    safe_text = text.replace("'", "'\\''")[:50]
    vf = f"drawtext=text='[Blender] {safe_text}':fontsize=48:fontcolor=white"
    vf += ":x=(w-text_w)/2:y=(h-text_h)/2"
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x16213e:s={WIDTH}x{HEIGHT}:d={duration_s}:r={FPS}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    subprocess.run(cmd, capture_output=True, timeout=60)


def _generate_orbit_script(data_path: str) -> str:
    """Generate a Blender Python script for orbital animation.

    This is a simple example script that creates spheres and animates
    them along trajectories from simulation data.
    """
    return dedent(f'''
        import bpy
        import json
        import os
        import math

        # Clear default scene
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete()

        # Set render resolution (9:16 vertical)
        bpy.context.scene.render.resolution_x = {WIDTH}
        bpy.context.scene.render.resolution_y = {HEIGHT}
        bpy.context.scene.render.fps = {FPS}

        # Load simulation data
        data_path = os.environ.get("EXPLAINER_SIM_DATA", "{data_path}")
        try:
            with open(data_path) as f:
                data = json.load(f)
        except FileNotFoundError:
            print(f"Simulation data not found: {{data_path}}")
            data = {{"bodies": [], "frames": []}}

        bodies = {{b["id"]: b for b in data.get("bodies", [])}}
        frames = data.get("frames", [])

        # Create spheres for each body
        objects = {{}}
        for bid, body in bodies.items():
            bpy.ops.mesh.primitive_uv_sphere_add(radius=0.1)
            obj = bpy.context.active_object
            obj.name = bid

            # Set color from body data
            mat = bpy.data.materials.new(name=f"{{bid}}_mat")
            color_hex = body.get("color", "#FFFFFF").lstrip("#")
            r, g, b = (int(color_hex[i:i+2], 16) / 255 for i in (0, 2, 4))
            mat.diffuse_color = (r, g, b, 1)
            obj.data.materials.append(mat)

            objects[bid] = obj

        # Set frame range
        if frames:
            bpy.context.scene.frame_start = 0
            bpy.context.scene.frame_end = len(frames) - 1

            # Animate positions
            for frame_idx, frame in enumerate(frames):
                bpy.context.scene.frame_set(frame_idx)
                positions = frame.get("positions", {{}})
                for bid, pos in positions.items():
                    if bid in objects:
                        obj = objects[bid]
                        obj.location = (pos[0], pos[1], pos[2] if len(pos) > 2 else 0)
                        obj.keyframe_insert(data_path="location")

        # Add camera
        bpy.ops.object.camera_add(location=(0, -5, 0))
        cam = bpy.context.active_object
        cam.rotation_euler = (math.radians(90), 0, 0)
        bpy.context.scene.camera = cam

        # Add light
        bpy.ops.object.light_add(type='SUN', location=(5, -5, 5))

        # Use Eevee for fast CPU rendering
        bpy.context.scene.render.engine = 'BLENDER_EEVEE'
    ''').strip()


def render_blender_scene(
    scene_name: str,
    output_dir: Path,
    duration_s: float,
    *,
    blend_file: Path | None = None,
    script_file: Path | None = None,
    sim_data: Path | None = None,
    samples: int = 64,
) -> Path:
    """Render a Blender scene to a video file.

    Args:
        scene_name: Name for output file.
        output_dir: Directory to write output video.
        duration_s: Target duration in seconds.
        blend_file: Path to existing .blend file.
        script_file: Path to Python script to run in Blender.
        sim_data: Path to simulation data JSON.
        samples: Render samples (lower = faster, noisier).

    Returns:
        Path to the rendered video file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{scene_name}.mp4"

    if not _blender_available():
        _log.warning("Blender not installed; creating placeholder video")
        _create_placeholder_video(output_path, duration_s, scene_name)
        return output_path

    env = os.environ.copy()
    if sim_data:
        env["EXPLAINER_SIM_DATA"] = str(sim_data)

    # Generate script if needed
    if script_file and script_file.exists():
        py_script = script_file
    elif sim_data:
        py_script = output_dir / f"{scene_name}_gen.py"
        py_script.write_text(_generate_orbit_script(str(sim_data)))
    else:
        _log.warning("No blend_file, script_file, or sim_data; creating placeholder")
        _create_placeholder_video(output_path, duration_s, scene_name)
        return output_path

    # Build Blender command
    cmd = [
        "blender",
        "--background",
        "--python",
        str(py_script),
        "--render-output",
        str(output_dir / f"{scene_name}_"),
        "--render-format",
        "FFMPEG",
        "--render-anim",
    ]

    if blend_file and blend_file.exists():
        cmd.insert(2, str(blend_file))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,  # 10 min timeout
            env=env,
        )
        if proc.returncode != 0:
            _log.error("Blender render failed: %s", proc.stderr[-1000:])
            _create_placeholder_video(output_path, duration_s, scene_name)
    except subprocess.TimeoutExpired:
        _log.error("Blender render timed out for %s", scene_name)
        _create_placeholder_video(output_path, duration_s, scene_name)

    # Blender outputs to render output path — find and rename
    for video in output_dir.glob(f"{scene_name}_*.mp4"):
        video.rename(output_path)
        break

    if not output_path.exists():
        _create_placeholder_video(output_path, duration_s, scene_name)

    return output_path
