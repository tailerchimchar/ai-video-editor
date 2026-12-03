"""`polish()`: a plan onto `narrated.mp4` → `polished.mp4`, in three ffmpeg
passes (caption layer with zooms, audio with cues, final overlay at CFR 30),
every one of them through an injectable runner so the flow is unit-tested
with fakes. Mixing video and audio filters in one graph froze the intro on
the laptop; three passes is deliberate."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

from ...config import settings
from ...edits import _run_ffmpeg
from ...league.items import icon_path
from ..finished import work_dir
from .audio import audio_cmd, cues_for
from .layer import layer_cmds, states_for, write_ffconcat
from .ops import CaptionWords, PolishError, PolishPlan, Wasted, ZoomHold, save_plan
from .overlays import Fonts, fonts_from_settings, items_for, load_transcript

Runner = Callable[[list], tuple[bool, str | None]]
Probe = Callable[[Path], float]

WORK_DIR = "polish_work"
AUDIO_FILE = "audio.m4a"
OUT_FILE = "polished.mp4"
OPS_FILE = "ops.json"


def probe_duration(video: Path) -> float:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            video.as_posix(),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(r.stdout.strip())
    except ValueError as exc:
        raise PolishError(f"ffprobe could not read the duration of {video}") from exc


def narration_dir(ws: Path, stem: str) -> Path:
    return work_dir(ws, stem) / "narration"


def _run(cmd: list, run: Runner) -> None:
    ok, err = run(cmd)
    if not ok:
        raise PolishError(err or "ffmpeg failed")


def final_cmd(src: Path, layer: Path, audio: Path, out: Path) -> list:
    return [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-i",
        src,
        "-i",
        layer,
        "-i",
        audio,
        "-filter_complex",
        "[0:v][1:v]overlay=0:0:eof_action=pass:format=auto[v]",
        "-map",
        "[v]",
        "-map",
        "2:a",
        "-fps_mode",
        "cfr",
        "-r",
        "30",
        "-c:v",
        settings.ffmpeg_video_codec,
        *settings.ffmpeg_video_codec_opts.split(),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        out,
    ]


def prepare(
    stem: str,
    plan: PolishPlan,
    *,
    ws: Path,
    probe: Probe | None = None,
    fonts: Fonts | None = None,
) -> dict:
    """Everything up to the ffmpeg calls: source, duration, items, states,
    cues, zooms. Shared by the render and the CLI's dry-run."""
    nar = narration_dir(ws, stem)
    src = nar / "narrated.mp4"
    if not src.is_file():
        raise PolishError(f"{src}: no narrated.mp4; export the narration first")
    duration = (probe or probe_duration)(src)  # late-bound: tests patch the module attr
    records = (
        load_transcript(nar / "transcript.json")
        if any(isinstance(op, CaptionWords) for op in plan.ops)
        else []
    )
    work = nar / WORK_DIR
    work.mkdir(parents=True, exist_ok=True)
    items = items_for(
        plan, records, fonts=fonts or fonts_from_settings(), icon_for=icon_path, duration_s=duration
    )
    states = states_for(items, duration, work)
    return {
        "src": src,
        "nar": nar,
        "work": work,
        "duration": duration,
        "items": items,
        "states": states,
        "cues": cues_for(plan),
        "zooms": [op for op in plan.ops if isinstance(op, ZoomHold | Wasted)],
    }


def polish(
    stem: str,
    plan: PolishPlan,
    *,
    ws: Path,
    run: Runner = _run_ffmpeg,
    probe: Probe = probe_duration,
    out: Path | None = None,
) -> Path:
    """Render the plan onto the stem's narrated export; returns the output path
    and leaves the plan next to it as `ops.json`."""
    p = prepare(stem, plan, ws=ws, probe=probe)
    work: Path = p["work"]
    out = out or p["nar"] / OUT_FILE
    concat = write_ffconcat(p["states"], work / "layer.ffconcat")
    cmds, layer = layer_cmds(concat, p["zooms"], p["src"], p["duration"], work)
    for cmd in cmds:
        _run(cmd, run)
    audio = work / AUDIO_FILE
    _run(audio_cmd(p["src"], p["cues"], audio), run)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(final_cmd(p["src"], layer, audio, out), run)
    save_plan(plan, p["nar"] / OPS_FILE)
    return out
