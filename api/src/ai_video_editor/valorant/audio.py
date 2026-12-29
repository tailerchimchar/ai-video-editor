"""Comms-safe audio for Valorant Shorts.

The system track carries desktop audio and party comms, so it is never mixed in.
Only the game and mic tracks are used, mixed the way League story renders mix
them (`story.render.audio_filter`). Stretches where a teammate is audible on
either kept track are silenced with the same mute ranges League uses.

Fails closed: a recording whose tracks cannot be told apart renders silent
rather than falling back to the first track.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..candidates.mic_track import AudioStream
from ..profiles import AudioLayout
from ..story.render import _mute_filters, audio_filter, relative_mutes

_log = logging.getLogger(__name__)

Ranges = Sequence[tuple[float, float]]


@dataclass(frozen=True)
class Sfx:
    """One sound effect: a file, the recording second it starts, a gain in dB."""

    path: str
    at_s: float
    gain_db: float = 0.0


def check_sfx(sfx) -> list[Sfx]:
    """Validated `Sfx` items from `Sfx` or (path, at_s, gain_db) tuples.
    An item whose file is missing is skipped with a warning."""
    out = []
    for item in sfx or ():
        s = item if isinstance(item, Sfx) else Sfx(*item)
        if not -60 <= s.gain_db <= 12:
            raise ValueError(f"sfx gain {s.gain_db} dB is outside -60..12")
        if not Path(s.path).is_file():
            _log.warning("sfx file not found, skipping: %s", s.path)
            continue
        out.append(s)
    return out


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
    sfx: Sequence[Sfx] = (),
    first_input: int = 1,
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
    if sfx:
        return _with_sfx(graph, sfx, start, dur, first_input, out)
    return graph[: -len("[a]")] + f",aresample=48000[{out}]"


_STEREO = "aresample=48000,aformat=channel_layouts=stereo"
DUCK = "sidechaincompress=threshold=0.015:ratio=10:attack=5:release=300:makeup=1:level_sc=1"


def _with_sfx(graph: str, sfx, start: float, dur: float, first: int, out: str) -> str:
    """Lay the SFX over the mix, ducked while the mic is active."""
    pad = f"{_STEREO},apad,atrim=0:{dur}"
    graph = graph.replace("[m];", f",{_STEREO},asplit=2[m][sfxkey];", 1)
    parts = [graph[: -len("[a]")] + f",{pad}[sfxbase]", f"[sfxkey]{pad}[sfxk]"]
    for i, s in enumerate(sfx):
        ms = max(0, round((s.at_s - start) * 1000))
        parts.append(
            f"[{first + i}:a:0]{_STEREO},volume={s.gain_db:g}dB,adelay={ms}:all=1,"
            f"apad,atrim=0:{dur}[sfx{i}]"
        )
    bus = "".join(f"[sfx{i}]" for i in range(len(sfx)))
    parts.append(f"{bus}amix=inputs={len(sfx)}:duration=longest:normalize=0[sfxbus]")
    parts.append(f"[sfxbus][sfxk]{DUCK}[sfxduck]")
    parts.append(f"[sfxbase][sfxduck]amix=inputs=2:duration=first:normalize=0[{out}]")
    return ";".join(parts)
