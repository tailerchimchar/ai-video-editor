"""Body chapter edits: trim, extend, split and drop the chapters of a joined
video (spec-clip-edits-phase2 §4.2-4.4). The web page mirrors these rules in
`web/src/lib/chapterEdits.ts`; both are tested against
`api/tests/fixtures/chapter_edits_golden.json`.

The edits live in the edits file's `chapters` (`hook_edits.EditChapter`, round
-> entries). Every chapter of a v3 map is a *piece*; an entry with the
chapter's id changes it, an entry with a new id, `split_from` and
`rec_split_s` is the right piece of a split. A piece's base window (recording
seconds) is its chapter's for the chapter's own piece, else
`[rec_split_s, chapter end]`; its window is base +- its offsets. Its *cut*
window is the part of the chapter the splits gave it (where it comes back on
restore, and what a dropped piece shows).

Rules:
- Per game the first chapter's start and the last chapter's end move outward
  only and those pieces are never dropped; after a split it is the outer piece
  that keeps the protection, the inner one is a normal chapter.
- Edges stop NEIGHBOUR_GAP_S before the next kept piece (pieces of the same
  chapter may touch), at the recording ([0, rec_duration_s]) and keep every
  piece at least CHAPTER_MIN_S long. Dropped pieces free their footage.
- A hook pick belongs to the piece of its chapter that holds its start: that
  piece cannot be trimmed into the pick, dropped, or split inside the pick.

Pure: no HTTP, no ffmpeg. Values are rounded to the millisecond, half up (the
web rounds the same way).
"""

from __future__ import annotations

import math
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from .bookends import HOOK_MIN_S
from .hook_edits import (
    NEIGHBOUR_GAP_S,
    EditChapter,
    HookEdits,
    base_digest,
    chapter_bases,
    chapter_id_of,
)
from .join_map import JoinChapter, JoinGame, JoinHook, JoinHookEvent, JoinMap

CHAPTER_MIN_S = HOOK_MIN_S
SIBLING_GAP_S = 0.0  # two pieces of one chapter may touch
_EPS = 1e-6

NOTE_OPENING = "the opening keeps its start"
NOTE_ENDING = "the ending keeps its end"
NOTE_HOOK_USES = "a hook clip uses this part"
NOTE_HOOK_SPANS = "a hook clip spans this point"
NOTE_REMOVE_FROM_HOOK = "remove it from the hook first"
NOTE_NO_FOOTAGE = "no more footage"
NOTE_READ_ONLY = "re-join on master to edit chapters"
ERR_TOO_CLOSE = "too close to the edge to split"
ERR_OUTSIDE = "the playhead is outside this chapter"


def _r3(x: float) -> float:
    return math.floor(x * 1000 + 0.5) / 1000


def _r1(x: float) -> float:
    return math.floor(x * 10 + 0.5) / 10


class ChapterPiece(BaseModel):
    id: str
    round: str
    game_index: int  # 0-based in the map's games
    parent_id: str  # the map chapter it belongs to (its own id when not split off)
    title: str
    kind: str
    base_rec_start_s: float
    base_rec_end_s: float
    rec_start_s: float  # after the offsets (a dropped piece: its cut window)
    rec_end_s: float
    cut_rec_start_s: float  # the part of the chapter the splits gave it
    cut_rec_end_s: float
    start_s: float
    end_s: float
    dropped: bool
    split_from: str | None
    protect_start: bool
    protect_end: bool
    limit_lo_rec_s: float
    limit_hi_rec_s: float | None  # None = no upper limit (JSON has no inf)
    video_start_s: float | None  # its rendered place; None for a new piece
    video_end_s: float | None
    # the parent chapter as rendered: its recording window and where it starts in the mp4
    rendered_rec_start_s: float
    rendered_rec_end_s: float
    rendered_video_start_s: float
    events: list[JoinHookEvent]
    pending: bool  # differs from the rendered map
    in_hook: bool
    gained: list[tuple[float, float]]  # recording ranges not in the mp4 (render on apply)


class ChaptersGame(BaseModel):
    round: str
    label: str
    offset_s: float
    rec_duration_s: float | None
    pieces: list[ChapterPiece]
    length_s: float  # footage of the kept pieces (cards not counted)


class ChaptersView(BaseModel):
    games: list[ChaptersGame]
    editable: bool
    note: str | None
    dirty: bool
    stale_edits: bool
    base_digest: str
    edits_digest: str | None
    change_count: int  # map chapters (by parent_id) with a pending piece: a split counts once


def editable(jm: JoinMap) -> bool:
    return jm.schema_version >= 3


def _require_editable(jm: JoinMap) -> None:
    if not editable(jm):
        raise ValueError(NOTE_READ_ONLY)


def map_chapter_window(g: JoinGame, c: JoinChapter) -> tuple[float, float]:
    """The map chapter's recording window (its game window + the game offset
    when the map has no recording window)."""
    rs = c.rec_start_s if c.rec_start_s is not None else round(c.game_start_s + g.offset_s, 3)
    re_ = c.rec_end_s if c.rec_end_s is not None else round(c.game_end_s + g.offset_s, 3)
    return rs, re_


def map_chapter_id(g: JoinGame, c: JoinChapter) -> str:
    """The map chapter's id (computed for a map without one)."""
    return c.id or chapter_id_of(g, c)


# (pick id, chapter id, recording start, recording end)
_Pick = tuple[str, str, float, float]


def _picks(jm: JoinMap, edits: HookEdits | None) -> list[_Pick]:
    """Every hook pick's recording window: its base +- its offsets (the edits
    file's picks when there is one, else the map's)."""
    bases = chapter_bases(jm)
    if edits is not None:
        src = [(p.id, p.chapter_id, p.start_s, p.end_s) for p in edits.hook.picks]
    elif jm.hook is not None:
        src = [(p.id, p.chapter_id, p.start_s, p.end_s) for p in jm.hook.picks]
    else:
        src = []
    out: list[_Pick] = []
    for pid, cid, s, e in src:
        b = bases.get(cid)
        if b is not None:
            out.append((pid, cid, b.rec_start_s - s, b.rec_end_s + e))
    return out


def _root_of(e: EditChapter, by_id: dict[str, EditChapter], root_ids: set[str]) -> str:
    seen: set[str] = set()
    cur = e
    while cur.split_from is not None and cur.split_from not in root_ids:
        if cur.id in seen or cur.split_from not in by_id:
            raise ValueError(f"unknown split_from: {cur.split_from}")
        seen.add(cur.id)
        cur = by_id[cur.split_from]
    if cur.split_from is None:
        raise ValueError(f"unknown split_from: {e.split_from}")
    return cur.split_from


def _gap(a: ChapterPiece, b: ChapterPiece) -> float:
    return SIBLING_GAP_S if a.parent_id == b.parent_id else NEIGHBOUR_GAP_S


def _limits(g: JoinGame, ps: list[ChapterPiece], i: int) -> tuple[float, float, bool, bool]:
    """(lo, hi, lo is the footage, hi is the footage) for piece `i`."""
    p = ps[i]
    prev = next((q for q in reversed(ps[:i]) if not q.dropped), None)
    nxt = next((q for q in ps[i + 1 :] if not q.dropped), None)
    lo, lo_foot = 0.0, True
    if prev is not None and prev.rec_end_s + _gap(prev, p) > 0:
        lo, lo_foot = prev.rec_end_s + _gap(prev, p), False
    dur = g.rec_duration_s
    hi, hi_foot = (dur, True) if dur is not None else (math.inf, False)
    if nxt is not None and nxt.rec_start_s - _gap(p, nxt) < hi:
        hi, hi_foot = nxt.rec_start_s - _gap(p, nxt), False
    return lo, hi, lo_foot, hi_foot


def _hooks_of(ps: list[ChapterPiece], picks: list[_Pick]) -> dict[str, list[tuple[float, float]]]:
    """Piece id -> the windows of the hook picks it holds: a pick belongs to
    the piece of its chapter whose window holds the pick's start (else the
    nearest one)."""
    out: dict[str, list[tuple[float, float]]] = {p.id: [] for p in ps}
    for _pid, cid, s, e in picks:
        cands = [p for p in ps if p.parent_id == cid]
        if not cands:
            continue
        holding = [p for p in cands if p.rec_start_s - _EPS <= s < p.rec_end_s]
        best = (
            holding[0]
            if holding
            else min(cands, key=lambda p: max(p.rec_start_s - s, s - p.rec_end_s, 0.0))
        )
        out[best.id].append((s, e))
    return out


def _game_pieces(
    jm: JoinMap, gi: int, entries: list[EditChapter], picks: list[_Pick]
) -> list[ChapterPiece]:
    g = jm.games[gi]
    roots = {map_chapter_id(g, c): (c, *map_chapter_window(g, c)) for c in g.chapters}
    root_ids = set(roots)
    by_id = {e.id: e for e in entries}
    # per root: [(piece id, base start, entry or None)]
    parts: dict[str, list[tuple[str, float, EditChapter | None]]] = {
        cid: [(cid, rs, by_id.get(cid))] for cid, (_c, rs, _re) in roots.items()
    }
    for e in entries:
        # a stale file may name pieces the map no longer has: skipped here,
        # `validate_chapters` refuses them on write
        if e.id in root_ids or e.rec_split_s is None:
            continue
        try:
            root = _root_of(e, by_id, root_ids)
        except ValueError:
            continue
        rs, re_ = roots[root][1], roots[root][2]
        if rs < e.rec_split_s < re_:
            parts[root].append((e.id, e.rec_split_s, e))
    first, last = map_chapter_id(g, g.chapters[0]), map_chapter_id(g, g.chapters[-1])
    out: list[ChapterPiece] = []
    for cid, (c, rs, re_) in roots.items():
        sibs = sorted(parts[cid], key=lambda t: t[1])
        events = [JoinHookEvent(rec_s=_r3(t + g.offset_s), kind="kill") for t in c.kill_times_s]
        events += [JoinHookEvent(rec_s=_r3(t + g.offset_s), kind="death") for t in c.death_times_s]
        events.sort(key=lambda ev: ev.rec_s)
        for n, (pid, base_s, e) in enumerate(sibs):
            cut_e = sibs[n + 1][1] if n + 1 < len(sibs) else re_
            start_s = e.start_s if e else 0.0
            end_s = e.end_s if e else 0.0
            dropped = bool(e and e.dropped)
            ws, we = (base_s, cut_e) if dropped else (base_s - start_s, re_ + end_s)
            ws, we = _r3(ws), _r3(we)
            is_root = pid == cid
            gained: list[tuple[float, float]] = []
            if not dropped:
                if ws < rs - _EPS:
                    gained.append((ws, _r3(min(we, rs))))
                if we > re_ + _EPS:
                    gained.append((_r3(max(ws, re_)), we))
            out.append(
                ChapterPiece(
                    id=pid,
                    round=g.round,
                    game_index=gi,
                    parent_id=cid,
                    title=c.title if n == 0 else f"{c.title} · {n + 1}",
                    kind=c.kind,
                    base_rec_start_s=base_s,
                    base_rec_end_s=re_,
                    rec_start_s=ws,
                    rec_end_s=we,
                    cut_rec_start_s=base_s,
                    cut_rec_end_s=cut_e,
                    start_s=start_s,
                    end_s=end_s,
                    dropped=dropped,
                    split_from=None if is_root else (e.split_from if e else None),
                    protect_start=cid == first and n == 0,
                    protect_end=cid == last and n == len(sibs) - 1,
                    limit_lo_rec_s=0.0,
                    limit_hi_rec_s=None,
                    video_start_s=c.video_start_s if is_root else None,
                    video_end_s=c.video_end_s if is_root else None,
                    rendered_rec_start_s=rs,
                    rendered_rec_end_s=re_,
                    rendered_video_start_s=c.video_start_s,
                    events=[ev for ev in events if ws - _EPS <= ev.rec_s <= we + _EPS],
                    pending=not is_root or dropped or bool(start_s) or bool(end_s),
                    in_hook=False,
                    gained=gained,
                )
            )
    out.sort(key=lambda p: (p.rec_start_s, p.cut_rec_start_s))
    hooks = _hooks_of(out, picks)
    for i, p in enumerate(out):
        lo, hi, _, _ = _limits(g, out, i)
        p.limit_lo_rec_s = _r3(lo)
        p.limit_hi_rec_s = None if math.isinf(hi) else _r3(hi)
        p.in_hook = bool(hooks[p.id])
    return out


def _chapters_of(jm: JoinMap, edits: HookEdits | None) -> dict[str, list[EditChapter]]:
    return dict(edits.chapters) if edits is not None and editable(jm) else {}


def _all_pieces(
    jm: JoinMap, chapters: dict[str, list[EditChapter]], picks: list[_Pick]
) -> dict[str, list[ChapterPiece]]:
    return {
        g.round: _game_pieces(jm, gi, chapters.get(g.round, []), picks)
        for gi, g in enumerate(jm.games)
    }


def pieces(jm: JoinMap, edits: HookEdits | None = None) -> dict[str, list[ChapterPiece]]:
    """Every game's pieces (round -> chronological by `rec_start_s`), with the
    edits applied (a v2 map: the map's chapters as they are)."""
    return _all_pieces(jm, _chapters_of(jm, edits), _picks(jm, edits))


def _game(jm: JoinMap, round_name: str) -> tuple[int, JoinGame]:
    for gi, g in enumerate(jm.games):
        if g.round == round_name:
            return gi, g
    raise ValueError(f"unknown round: {round_name}")


def _find(ps: list[ChapterPiece], piece_id: str) -> int:
    for i, p in enumerate(ps):
        if p.id == piece_id:
            return i
    raise ValueError(f"unknown chapter id: {piece_id}")


class _Ctx:
    """One game of the edits being worked on."""

    def __init__(self, jm: JoinMap, chapters: dict[str, list[EditChapter]], picks, round_name):
        _require_editable(jm)
        self.jm, self.picks, self.round = jm, picks, round_name
        self.gi, self.g = _game(jm, round_name)
        self.entries = [e.model_copy() for e in chapters.get(round_name, [])]
        self.refresh()

    def refresh(self) -> None:
        self.ps = _game_pieces(self.jm, self.gi, self.entries, self.picks)
        self.hooks = _hooks_of(self.ps, self.picks)

    def entry(self, piece_id: str) -> EditChapter:
        for e in self.entries:
            if e.id == piece_id:
                return e
        e = EditChapter(id=piece_id)
        self.entries.append(e)
        return e

    def clamp(
        self, i: int, start_s: float, end_s: float, keep: Literal["start", "end"]
    ) -> tuple[float, float, list[str]]:
        p = self.ps[i]
        notes: list[str] = []

        def note(n: str) -> None:
            if n not in notes:
                notes.append(n)

        bs, be = p.base_rec_start_s, p.base_rec_end_s
        if p.protect_start and start_s < 0:
            start_s = 0.0
            note(NOTE_OPENING)
        if p.protect_end and end_s < 0:
            end_s = 0.0
            note(NOTE_ENDING)
        lo, hi, lo_foot, hi_foot = _limits(self.g, self.ps, i)
        if bs - start_s < lo - _EPS:
            start_s = bs - lo
            if lo_foot:
                note(NOTE_NO_FOOTAGE)
        if be + end_s > hi + _EPS:
            end_s = hi - be
            if hi_foot:
                note(NOTE_NO_FOOTAGE)
        for ps_, pe_ in self.hooks[p.id]:
            ts, te = max(ps_, p.cut_rec_start_s, lo), min(pe_, p.cut_rec_end_s, hi)
            if ts >= te:
                continue
            if bs - start_s > ts + _EPS:
                start_s = bs - ts
                note(NOTE_HOOK_USES)
            if be + end_s < te - _EPS:
                end_s = te - be
                note(NOTE_HOOK_USES)
        if (be + end_s) - (bs - start_s) < CHAPTER_MIN_S - _EPS:
            if keep == "start":
                end_s = (bs - start_s + CHAPTER_MIN_S) - be
            else:
                start_s = bs - (be + end_s - CHAPTER_MIN_S)
        return _r3(start_s), _r3(end_s), notes

    def result(self, edits: HookEdits) -> HookEdits:
        chapters = dict(edits.chapters)
        chapters[self.round] = self.entries
        return edits.model_copy(
            update={"schema_version": 2, "chapters": _normalised(self.jm, chapters, self.picks)}
        )


def _normalised(
    jm: JoinMap, chapters: dict[str, list[EditChapter]], picks: list[_Pick]
) -> dict[str, list[EditChapter]]:
    """Entries chronological, no-op entries of map chapters and empty rounds
    left out."""
    out: dict[str, list[EditChapter]] = {}
    for gi, g in enumerate(jm.games):
        entries = chapters.get(g.round, [])
        if not entries:
            continue
        roots = {map_chapter_id(g, c) for c in g.chapters}
        order = {p.id: n for n, p in enumerate(_game_pieces(jm, gi, entries, picks))}
        kept = [
            e
            for e in entries
            if not (e.id in roots and not e.dropped and not e.start_s and not e.end_s)
        ]
        if kept:
            out[g.round] = sorted(kept, key=lambda e: order[e.id])
    return out


def limits(
    jm: JoinMap, edits: HookEdits | None, round_name: str, piece_id: str
) -> tuple[float, float]:
    """(lo, hi) recording seconds the piece's edges may reach (hi = inf when the
    recording's length is unknown and nothing follows)."""
    ctx = _Ctx(jm, _chapters_of(jm, edits), _picks(jm, edits), round_name)
    lo, hi, _, _ = _limits(ctx.g, ctx.ps, _find(ctx.ps, piece_id))
    return _r3(lo), (hi if math.isinf(hi) else _r3(hi))


def clamp_chapter(
    jm: JoinMap,
    edits: HookEdits | None,
    round_name: str,
    piece_id: str,
    start_s: float,
    end_s: float,
    keep: Literal["start", "end"] = "start",
) -> tuple[float, float, list[str]]:
    """The offsets the piece may have (protected edges, neighbours, footage,
    hook picks, minimum length; `keep` stays put when it is too short) and the
    notes that say why they were changed."""
    ctx = _Ctx(jm, _chapters_of(jm, edits), _picks(jm, edits), round_name)
    return ctx.clamp(_find(ctx.ps, piece_id), start_s, end_s, keep)


def split_chapter(
    jm: JoinMap,
    edits: HookEdits,
    round_name: str,
    piece_id: str,
    rec_t: float,
    *,
    new_id: str | None = None,
) -> HookEdits:
    """Cut the piece at recording second `rec_t`: it keeps its id and ends
    there; the right piece gets `new_id` (default a fresh 8-hex id) and the
    old end (and with it any end protection)."""
    ctx = _Ctx(jm, _chapters_of(jm, edits), _picks(jm, edits), round_name)
    p = ctx.ps[_find(ctx.ps, piece_id)]
    if p.dropped:
        raise ValueError("this chapter is dropped: restore it first")
    rec_t = _r1(rec_t)
    if not p.rec_start_s < rec_t < p.rec_end_s:
        raise ValueError(ERR_OUTSIDE)
    if rec_t - p.rec_start_s < CHAPTER_MIN_S - _EPS or p.rec_end_s - rec_t < CHAPTER_MIN_S - _EPS:
        raise ValueError(ERR_TOO_CLOSE)
    if any(a + _EPS < rec_t < b - _EPS for a, b in ctx.hooks[p.id]):
        raise ValueError(NOTE_HOOK_SPANS)
    new_id = new_id or uuid4().hex[:8]
    taken = {q.id for gm in pieces(jm, edits).values() for q in gm}
    if new_id in taken:
        raise ValueError(f"chapter id already used: {new_id}")
    left = ctx.entry(piece_id)
    old_end = left.end_s
    left.end_s = _r3(rec_t - p.base_rec_end_s)
    ctx.entries.append(
        EditChapter(id=new_id, split_from=piece_id, rec_split_s=rec_t, end_s=old_end)
    )
    return ctx.result(edits)


def drop_chapter(jm: JoinMap, edits: HookEdits, round_name: str, piece_id: str) -> HookEdits:
    """Remove the piece from the story (refused for a protected piece and for a
    piece a hook pick uses)."""
    ctx = _Ctx(jm, _chapters_of(jm, edits), _picks(jm, edits), round_name)
    p = ctx.ps[_find(ctx.ps, piece_id)]
    _check_droppable(p, ctx.hooks)
    e = ctx.entry(piece_id)
    e.dropped, e.start_s, e.end_s = True, 0.0, 0.0
    return ctx.result(edits)


def _check_droppable(p: ChapterPiece, hooks: dict[str, list[tuple[float, float]]]) -> None:
    if p.protect_start:
        raise ValueError(NOTE_OPENING)
    if p.protect_end:
        raise ValueError(NOTE_ENDING)
    if hooks[p.id]:
        raise ValueError(NOTE_REMOVE_FROM_HOOK)


def restore_chapter(jm: JoinMap, edits: HookEdits, round_name: str, piece_id: str) -> HookEdits:
    """Bring a dropped piece back at its cut window, clamped to the kept
    neighbours (who may have grown into its footage)."""
    ctx = _Ctx(jm, _chapters_of(jm, edits), _picks(jm, edits), round_name)
    i = _find(ctx.ps, piece_id)
    p = ctx.ps[i]
    if not p.dropped:
        raise ValueError("this chapter is not dropped")
    lo, hi, _, _ = _limits(ctx.g, ctx.ps, i)
    if min(hi, p.cut_rec_end_s) - max(lo, p.cut_rec_start_s) < CHAPTER_MIN_S - _EPS:
        raise ValueError("no room to restore this chapter: shorten a neighbour first")
    e = ctx.entry(piece_id)
    e.dropped = False
    ctx.refresh()
    s, en, _ = ctx.clamp(
        _find(ctx.ps, piece_id),
        p.base_rec_start_s - p.cut_rec_start_s,
        p.cut_rec_end_s - p.base_rec_end_s,
        "start",
    )
    e.start_s, e.end_s = s, en
    return ctx.result(edits)


def validate_chapters(
    jm: JoinMap, chapters: dict[str, list[EditChapter]], edits: HookEdits | None = None
) -> dict[str, list[EditChapter]]:
    """Check a whole `chapters` part (rounds, ids, splits, drops) and clamp
    every piece; the hook picks are the edits file's (else the map's).
    Raises ValueError naming what is wrong."""
    _require_editable(jm)
    picks = _picks(jm, edits)
    rounds = {g.round: g for g in jm.games}
    for rnd, entries in chapters.items():
        if rnd not in rounds:
            raise ValueError(f"unknown round: {rnd}")
        g = rounds[rnd]
        roots = {map_chapter_id(g, c): map_chapter_window(g, c) for c in g.chapters}
        seen: set[str] = set()
        by_id = {e.id: e for e in entries}
        for e in entries:
            if e.id in seen:
                raise ValueError(f"duplicate chapter id: {e.id}")
            seen.add(e.id)
            if e.id in roots:
                if e.split_from is not None:
                    raise ValueError(f"chapter {e.id} is in the map: it has no split_from")
                continue
            if e.split_from is None:
                raise ValueError(f"unknown chapter id: {e.id}")
            if e.rec_split_s is None:
                raise ValueError(f"split piece {e.id} needs rec_split_s")
            root = _root_of(e, by_id, set(roots))
            rs, re_ = roots[root]
            if not rs < e.rec_split_s < re_:
                raise ValueError(f"split point of {e.id} is outside {root}")
    out = dict(chapters)
    for rnd in chapters:
        ctx = _Ctx(jm, out, picks, rnd)
        for p in ctx.ps:
            if p.cut_rec_end_s - p.cut_rec_start_s < CHAPTER_MIN_S - _EPS:
                raise ValueError(ERR_TOO_CLOSE)
            if p.dropped:
                _check_droppable(p, ctx.hooks)
        for e in ctx.entries:
            if e.split_from is None or e.rec_split_s is None:
                continue
            root = _root_of(e, {x.id: x for x in ctx.entries}, {q.parent_id for q in ctx.ps})
            for _pid, cid, a, b in picks:
                if cid == root and a + _EPS < e.rec_split_s < b - _EPS:
                    raise ValueError(NOTE_HOOK_SPANS)
        # the pieces the edits moved yield first, so an extend never trims an
        # untouched neighbour (sorted is stable: chronological within each group)
        moved_first = sorted(ctx.ps, key=lambda q: not (q.start_s or q.end_s))
        for pid in [p.id for p in moved_first]:
            i = _find(ctx.ps, pid)
            p = ctx.ps[i]
            if p.dropped:
                continue
            s, en, _ = ctx.clamp(i, p.start_s, p.end_s, "start")
            if (s, en) != (p.start_s, p.end_s):
                e = ctx.entry(pid)
                e.start_s, e.end_s = s, en
                ctx.refresh()
        out[rnd] = ctx.entries
    return _normalised(jm, out, picks)


def chapters_view(jm: JoinMap, video_stem: str, edits: HookEdits | None) -> ChaptersView:
    """What the page shows: every game's pieces with the edits applied, their
    limits, protection, hook use and footage that renders on apply."""
    del video_stem  # the view does not name files; kept for the callers' symmetry
    digest = base_digest(jm.hook or JoinHook(), jm)
    by_round = pieces(jm, edits)
    games = [
        ChaptersGame(
            round=g.round,
            label=g.label,
            offset_s=g.offset_s,
            rec_duration_s=g.rec_duration_s,
            pieces=by_round[g.round],
            length_s=_r3(
                sum(p.rec_end_s - p.rec_start_s for p in by_round[g.round] if not p.dropped)
            ),
        )
        for g in jm.games
    ]
    changes = len({(gm.round, p.parent_id) for gm in games for p in gm.pieces if p.pending})
    return ChaptersView(
        games=games,
        editable=editable(jm),
        note=None if editable(jm) else NOTE_READ_ONLY,
        dirty=changes > 0,
        stale_edits=edits is not None and edits.base_digest != digest,
        base_digest=digest,
        edits_digest=edits.base_digest if edits else None,
        change_count=changes,
    )


__all__ = [
    "CHAPTER_MIN_S",
    "ChapterPiece",
    "ChaptersGame",
    "ChaptersView",
    "chapters_view",
    "clamp_chapter",
    "drop_chapter",
    "limits",
    "map_chapter_id",
    "map_chapter_window",
    "pieces",
    "restore_chapter",
    "split_chapter",
    "validate_chapters",
]
