"""Items → one full-frame RGBA PNG per distinct visible set ("states"), an
ffconcat list that plays them for the right durations, and the ffmpeg
commands that turn that into a qtrle layer with the zoom clips overlaid.

Why states and not drawtext: drawtext segfaults on the laptop, and a layer
rendered once is cheap to overlay in the final pass."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from PIL import Image

from .ops import Wasted, ZoomHold
from .overlays import FRAME_H, FRAME_W, Item

MIN_SEGMENT_S = 0.001
TEXT_MOV = "text.mov"
LAYER_MOV = "layer.mov"


@dataclass(frozen=True)
class State:
    path: Path
    start: float
    end: float


def states_for(items: list[Item], duration_s: float, work: Path) -> list[State]:
    """Cut the timeline at every item start/end; one PNG per distinct set of
    visible items, reused wherever the same set shows again."""
    work.mkdir(parents=True, exist_ok=True)
    # one rounding for the cuts and the visibility test, or a bound with a 4th
    # decimal (a probed duration, a Whisper word time) misses its own segment
    bounds = [(round(i.start, 3), round(i.end, 3)) for i in items]
    cuts = sorted({0.0, round(duration_s, 3)} | {s for s, _ in bounds} | {e for _, e in bounds})
    cache: dict[tuple[int, ...], Path] = {}
    states: list[State] = []
    for a, b in pairwise(cuts):
        if b - a < MIN_SEGMENT_S:
            continue
        visible = tuple(k for k, (s, e) in enumerate(bounds) if s <= a + 1e-6 and e >= b - 1e-6)
        if visible not in cache:
            canvas = Image.new("RGBA", (FRAME_W, FRAME_H), (0, 0, 0, 0))
            for k in visible:
                it = items[k]
                x = (FRAME_W - it.image.width) // 2 if it.x is None else it.x
                canvas.alpha_composite(it.image, (x, it.y))
            fp = work / f"state{len(cache):03d}.png"
            canvas.save(fp)
            cache[visible] = fp
        states.append(State(cache[visible], a, b))
    return states


def write_ffconcat(states: list[State], path: Path) -> Path:
    lines = ["ffconcat version 1.0"]
    for s in states:
        lines += [f"file '{s.path.as_posix()}'", f"duration {s.end - s.start:.3f}"]
    lines.append(f"file '{states[-1].path.as_posix()}'")  # the demuxer needs the last file twice
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _ffmpeg(*args: str | Path) -> list[str | Path]:
    return ["ffmpeg", "-v", "error", "-y", *args]


def clip_filter(op: ZoomHold | Wasted) -> str:
    """The video filter that turns a source window into the clip overlaid
    under the text: a punch-in, or the grey WASTED look."""
    if isinstance(op, ZoomHold):
        w, h, x, y = op.crop
        return f"crop={w}:{h}:{x}:{y},scale={FRAME_W}:{FRAME_H}"
    g = f"{op.grey_after_s:.2f}"
    return (
        f"setpts={op.slow:.1f}*PTS,"
        f"hue=s=0:enable='gte(t,{g})',"
        f"eq=brightness=-0.05:contrast=1.1:enable='gte(t,{g})',"
        f"noise=alls=12:allf=t:enable='gte(t,{g})'"
    )


def layer_cmds(
    concat: Path,
    zooms: list[ZoomHold | Wasted],
    src: Path,
    duration_s: float,
    work: Path,
) -> tuple[list[list[str | Path]], Path]:
    """The commands, in order: states → text.mov; one clip per zoom or wasted
    window; text + clips → layer.mov. Clips past the end are clamped."""
    text = work / TEXT_MOV
    layer = work / LAYER_MOV
    cmds: list[list[str | Path]] = [
        _ffmpeg(
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat,
            "-vf",
            "fps=30,format=argb",
            "-t",
            f"{duration_s:.3f}",
            "-c:v",
            "qtrle",
            text,
        )
    ]
    clips: list[tuple[ZoomHold | Wasted, Path]] = []
    for i, z in enumerate(zooms):
        length = min(z.until_s, duration_s) - z.at_s
        if length <= 0:
            continue
        clip = work / f"zoom{i}.mp4"
        cmds.append(
            _ffmpeg(
                "-ss",
                f"{z.at_s:.3f}",
                "-i",
                src,
                "-t",
                f"{length:.3f}",
                "-an",
                "-vf",
                clip_filter(z),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                clip,
            )
        )
        clips.append((z, clip))
    inputs: list[str | Path] = ["-i", text]
    if not clips:
        graph = ["[0:v]format=argb[layer]"]
    else:
        # The text is split: once as the base the zooms land on, once overlaid
        # last so captions stay visible during a zoom.
        graph = ["[0:v]split[t0][t1]"]
        prev = "[t0]"
        for i, (z, clip) in enumerate(clips, start=1):
            inputs += ["-itsoffset", f"{z.at_s:.3f}", "-i", clip]
            graph.append(f"[{i}:v]format=argb[z{i}]")
            graph.append(f"{prev}[z{i}]overlay=0:0:eof_action=pass:format=auto[o{i}]")
            prev = f"[o{i}]"
        graph.append(f"{prev}[t1]overlay=0:0:eof_action=pass:format=auto,format=argb[layer]")
    cmds.append(
        _ffmpeg(
            *inputs, "-filter_complex", ";".join(graph), "-map", "[layer]", "-c:v", "qtrle", layer
        )
    )
    return cmds, layer
