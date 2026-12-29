"""Glue between `edits.apply_short_overlays` and the Valorant overlays and audio."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..kda_bar import HudStrip
from .models import Storyboard


@dataclass
class ValorantShort:
    """What one Valorant Short render adds. Built by `plan_short`."""

    board: Storyboard | None = None
    strip: bool = False
    callouts: bool = False
    safe_audio: bool = False
    mutes: list[tuple[float, float]] = field(default_factory=list)
    height: int = 1280  # 1280 or 1920


def plan_short(
    asset_id: str,
    *,
    strip: bool,
    callouts: bool,
    safe_audio: bool,
    mutes: list[tuple[float, float]] | None = None,
) -> ValorantShort:
    """ValueError (a 400) when overlays are asked for without a storyboard."""
    board = None
    if strip or callouts:
        from .understand import load_storyboard

        board = load_storyboard(asset_id)
        if board is None:
            raise ValueError("no Valorant storyboard for this asset; run valorant-understand first")
    for a, b in mutes or []:
        if not 0 <= a < b:
            raise ValueError(f"bad mute range {a}-{b}")
    return ValorantShort(board, strip, callouts, safe_audio, list(mutes or []))


def _sidecar(out_path: str, suffix: str, doc: str, folder: str) -> str:
    from ..caption_ass_wire import ass_filter

    out = Path(out_path)
    path = out.with_name(out.stem + suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")
    return ass_filter(path.as_posix(), folder)


def _regions():
    """The measured regions when VALORANT_CALIBRATED_PROFILE_ENABLED, else the guesses."""
    from ..profiles import load_profile

    return load_profile("valorant").regions


def draws_strip(short: ValorantShort) -> bool:
    """Whether `add_overlays` draws the strip. The crop below follows the same answer."""
    return short.board is not None and short.strip


def scoreboard_cut(short: ValorantShort) -> float:
    """Fraction of the source height to drop from the top so the game's own
    scoreboard is not shown under the strip. 0 when no strip is drawn."""
    if not draws_strip(short):
        return 0.0
    r = _regions().get("scoreboard")
    return round(r.y + r.h, 4) if r else 0.0


def add_overlays(graph: str, short: ValorantShort, start: float, end: float, out_path: str) -> str:
    """Append the overlays to a graph that ends in [out]."""
    if short.board is None or not (short.strip or short.callouts):
        return graph
    from ..caption_ass_wire import fonts_dir_and_family
    from . import overlays

    folder, font = fonts_dir_and_family()
    strip_vf = calls_vf = ""
    live = None
    if draws_strip(short):
        doc = overlays.strip_ass(short.board, start, end, font=font)
        strip_vf = _sidecar(out_path, ".score.ass", doc, folder)
        if overlays.needs_live_score(short.board, start, end):
            regions = _regions()
            r = regions.get("round_score") or regions["scoreboard"]
            live = HudStrip(r.x, r.y, r.w, r.h)
            graph = "[0:v]split=2[valhud][valsrc];" + graph.replace("[0:v]", "[valhud]", 1)
    if short.callouts:
        items = overlays.callouts(short.board, start, end)
        if items:
            doc = overlays.callouts_ass(items, start, font=font)
            calls_vf = _sidecar(out_path, ".callouts.ass", doc, folder)
    tail = overlays.overlay_graph(
        "valbase", "out", strip_vf=strip_vf, callouts_vf=calls_vf, live=live
    )
    return graph[: -len("[out]")] + "[valbase];" + tail


def scale_out(graph: str, short: ValorantShort) -> str:
    if short.height == 1280:
        return graph
    if short.height != 1920:
        raise ValueError("height must be 1280 or 1920")
    return graph[: -len("[out]")] + "[valsmall];[valsmall]scale=1080:1920:flags=lanczos[out]"


def audio_graph(asset_path: str, short: ValorantShort, start: float, end: float) -> str:
    from ..candidates.mic_track import probe_audio_streams
    from ..profiles import load_profile
    from .audio import comms_safe_filter, pick_tracks

    layout = load_profile("valorant").audio
    tracks = pick_tracks(probe_audio_streams(asset_path), layout) if layout else None
    return comms_safe_filter(tracks, start, end, mutes=short.mutes)
