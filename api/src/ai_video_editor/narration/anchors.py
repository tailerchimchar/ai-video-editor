"""Take anchors (spec-clip-edits-phase2 §4.8): pure maths between a joined
video's v3 map and the footage a take starts over. No I/O.

`anchor_at(jm, t)`: the anchor of video second `t` (a chapter, a hook pick, or
None over a card, the outro or a swipe). `resolve(anchor, jm)`: where that
footage sits in a (possibly re-joined) map, or None when it is gone (the take
is then "over removed").
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .models import TakeAnchor

if TYPE_CHECKING:
    from ..story.join_map import JoinChapter, JoinGame, JoinMap

MIN_ANCHOR_VERSION = 3  # chapter ids and windows arrived with map v3
_EPS = 1e-6


def anchors_supported(jm: JoinMap | None) -> bool:
    """Only v3 maps carry chapter ids, footage ends and recording windows."""
    return jm is not None and jm.schema_version >= MIN_ANCHOR_VERSION


def _footage_len(c: JoinChapter) -> float | None:
    if c.video_end_s is None:
        return None
    return c.video_end_s - c.video_start_s


def anchor_at(jm: JoinMap, t: float) -> TakeAnchor | None:
    """The anchor of video second `t`: the hook pick whose piece holds it
    (`hook=True`), else the chapter whose `[video_start_s, video_end_s)`
    holds it, else None."""
    for p in jm.hook.picks if jm.hook else []:
        if p.video_start_s <= t < p.video_end_s:
            return TakeAnchor(
                chapter_id=p.id, offset_s=round(t - p.video_start_s, 3), hook=True, round=p.round
            )
    for g in jm.games:
        for c in g.chapters:
            length = _footage_len(c)
            if c.id is None or length is None or not (0 <= t - c.video_start_s < length):
                continue
            offset = round(t - c.video_start_s, 3)
            rec = None if c.rec_start_s is None else round(c.rec_start_s + offset, 3)
            return TakeAnchor(chapter_id=c.id, offset_s=offset, round=g.round, rec_s=rec)
    return None


def _place(c: JoinChapter, offset: float) -> float | None:
    """`c.video_start_s + offset` when it lies inside the chapter's footage."""
    length = _footage_len(c)
    if length is None or not (-_EPS <= offset < length - _EPS):
        return None
    return round(c.video_start_s + max(offset, 0.0), 3)


def _by_id(jm: JoinMap, chapter_id: str) -> tuple[JoinGame, JoinChapter] | None:
    for g in jm.games:
        for c in g.chapters:
            if c.id == chapter_id:
                return g, c
    return None


def resolve(anchor: TakeAnchor, jm: JoinMap) -> float | None:
    """The video second of `anchor` in `jm`, or None (over removed).

    Hook anchors: the pick with that id, same offset into its piece. Chapter
    anchors, first match wins: the chapter with that id (offset recomputed
    from `rec_s` when known, so a moved start keeps the same footage) → the
    chapter of the same round whose recording window holds `rec_s` (a split
    piece, or a chapter whose id changed) → None (dropped or trimmed away)."""
    if anchor.hook:
        for p in jm.hook.picks if jm.hook else []:
            if p.id == anchor.chapter_id:
                off = anchor.offset_s
                if -_EPS <= off < p.video_end_s - p.video_start_s - _EPS:
                    return round(p.video_start_s + max(off, 0.0), 3)
                return None
        return None
    hit = _by_id(jm, anchor.chapter_id)
    if hit is not None:
        _, c = hit
        off = anchor.offset_s
        if anchor.rec_s is not None and c.rec_start_s is not None:
            off = anchor.rec_s - c.rec_start_s
        if (at := _place(c, off)) is not None:
            return at
    if anchor.rec_s is None:
        return None
    rec = anchor.rec_s
    for g in jm.games:
        if anchor.round is not None and g.round != anchor.round:
            continue
        for c in g.chapters:
            if c.rec_start_s is None or c.rec_end_s is None:
                continue
            inside = c.rec_start_s - _EPS <= rec < c.rec_end_s - _EPS
            if inside and (at := _place(c, rec - c.rec_start_s)) is not None:
                return at
    return None
