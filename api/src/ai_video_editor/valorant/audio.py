"""Comms-safe audio for Valorant Shorts.

The system track carries desktop audio and party comms, so it is never mixed in.
Only the game and mic tracks are used, mixed the way League story renders mix
them (`story.render.audio_filter`). Stretches where a teammate is audible on
either kept track are silenced with the same mute ranges League uses.

Fails closed: a recording whose tracks cannot be told apart renders silent
rather than falling back to the first track.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..candidates.mic_track import AudioStream
from ..profiles import AudioLayout
from ..story.render import _mute_filters, audio_filter, relative_mutes

Ranges = Sequence[tuple[float, float]]


def _label(s: AudioStream) -> str:
    return f"{s.title or ''} {s.handler or ''}".lower()


def pick_tracks(streams: list[AudioStream], layout: AudioLayout) -> tuple[int, int] | None:
    """(game, mic) as 0-based audio indices, or None when they can't be trusted.

    Labels win over positions. Positions are used only for an unlabelled file
    with exactly the layout's tracks."""
    by = {}
    for role in ("system", "game", "mic"):
        hits = [s.index for s in streams if role in _label(s)]
        if len(hits) == 1:
            by[role] = hits[0]
    if "game" in by and "mic" in by:
        game, mic = by["game"], by["mic"]
        if game == mic or by.get("system") in (game, mic):
            return None
        return game, mic
    if by:  # partly labelled: the positions can't be assumed
        return None
    tracks = (layout.system_track, layout.game_track, layout.mic_track)
    if len(set(tracks)) != 3 or len(streams) != max(tracks):
        return None
    return layout.game_track - 1, layout.mic_track - 1


def comms_safe_filter(
    tracks: tuple[int, int] | None,
    start: float,
    end: float,
    *,
    mutes: Ranges = (),
    out: str = "aout",
) -> str:
    """filter_complex fragment ending in [out]. `mutes` are recording seconds
    where a teammate is heard; both kept tracks go silent there."""
    dur = round(max(0.0, end - start), 3)
    if tracks is None:
        return f"anullsrc=r=48000:cl=stereo,atrim=0:{dur}[{out}]"
    game, mic = tracks
    rel = relative_mutes(mutes, start, end)
    # The game input follows the mic chain; replacing the first "[0:a:0]" would
    # hit the mic when the mic is track 0.
    mic_chain, game_chain = audio_filter(mic, mic_mutes=rel).split("[m];[0:a:0]", 1)
    graph = f"{mic_chain}[m];[0:a:{game}]{game_chain}"
    graph = graph.replace("[g];", f"{_mute_filters(rel)}[g];", 1)
    return graph[: -len("[a]")] + f",aresample=48000[{out}]"
