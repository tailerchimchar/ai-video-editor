"""Rebase a stale edits file onto the current join map (spec-clip-edits-phase2
§4.9): the laptop re-joined for another reason, so the file's `base_digest` no
longer matches. Keep every hook pick whose chapter still has a base window and
every chapter edit whose id (or `split_from` chain) still resolves in the map,
clamp them through the same rules a save uses, and list what was left out and
why. No silent merge: the caller shows the list.

Pure: no HTTP, no files.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from .chapter_edits import (
    NOTE_READ_ONLY,
    editable,
    map_chapter_id,
    map_chapter_window,
    validate_chapters,
)
from .hook_edits import (
    EditChapter,
    EditPick,
    HookEdits,
    base_digest,
    chapter_bases,
    validate_picks,
)
from .join_map import JoinHook, JoinMap

REASON_CHAPTER_GONE = "its chapter is not in the video any more"
REASON_ROUND_GONE = "its round is not in the video any more"
REASON_PARENT_GONE = "the chapter it was split from is not in the video any more"
REASON_SPLIT_OUTSIDE = "its split point is outside its chapter now"
REASON_DUPLICATE = "duplicate id"


class DroppedEdit(BaseModel):
    kind: Literal["hook", "chapter"]
    id: str
    round: str | None = None  # the chapter edit's round (None for a hook pick)
    reason: str


def _rebase_picks(jm: JoinMap, edits: HookEdits) -> tuple[list[EditPick], list[DroppedEdit]]:
    bases = chapter_bases(jm)
    kept: list[EditPick] = []
    dropped: list[DroppedEdit] = []
    seen: set[str] = set()
    for p in edits.hook.picks:
        if p.chapter_id not in bases:
            dropped.append(DroppedEdit(kind="hook", id=p.id, reason=REASON_CHAPTER_GONE))
        elif p.id in seen:
            dropped.append(DroppedEdit(kind="hook", id=p.id, reason=REASON_DUPLICATE))
        else:
            seen.add(p.id)
            kept.append(p)
    return kept, dropped


def _resolving(
    roots: dict[str, tuple[float, float]], entries: list[EditChapter], rnd: str
) -> tuple[list[EditChapter], list[DroppedEdit]]:
    """The entries whose id is a map chapter, or whose split chain reaches one
    with the split point inside it (a piece cut from a left-out piece goes too)."""
    by_id = {e.id: e for e in entries}
    kept: list[EditChapter] = []
    dropped: list[DroppedEdit] = []
    seen: set[str] = set()

    def drop(e: EditChapter, reason: str) -> None:
        dropped.append(DroppedEdit(kind="chapter", id=e.id, round=rnd, reason=reason))

    for e in entries:
        if e.id in seen:
            drop(e, REASON_DUPLICATE)
            continue
        seen.add(e.id)
        if e.id in roots:
            if e.split_from is None:
                kept.append(e)
            else:
                drop(e, REASON_CHAPTER_GONE)
            continue
        if e.split_from is None or e.rec_split_s is None:
            drop(e, REASON_CHAPTER_GONE)
            continue
        cur, chain = e, {e.id}
        while cur.split_from is not None and cur.split_from not in roots:
            nxt = by_id.get(cur.split_from)
            if nxt is None or nxt.id in chain:
                break
            chain.add(nxt.id)
            cur = nxt
        root = cur.split_from
        if root is None or root not in roots:
            drop(e, REASON_PARENT_GONE)
            continue
        rs, re_ = roots[root]
        if not rs < e.rec_split_s < re_:
            drop(e, REASON_SPLIT_OUTSIDE)
            continue
        kept.append(e)
    # a piece whose parent piece was left out above goes too (the file lists
    # pieces chronologically, so one pass in order catches whole chains)
    gone = {d.id for d in dropped}
    out: list[EditChapter] = []
    for e in kept:
        if e.split_from is not None and e.split_from in gone:
            drop(e, REASON_PARENT_GONE)
            gone.add(e.id)
        else:
            out.append(e)
    return out, dropped


def rebase_edits(jm: JoinMap, edits: HookEdits) -> tuple[HookEdits, list[DroppedEdit]]:
    """The edits carried over to `jm` with its current `base_digest`, and the
    edits left out (in file order: hook picks first, then chapters by round)."""
    picks, dropped = _rebase_picks(jm, edits)
    digest = base_digest(jm.hook or JoinHook(), jm)
    out = HookEdits(
        video=edits.video, base_digest=digest, hook=edits.hook.model_copy(update={"picks": []})
    )
    out.hook.picks = validate_picks(jm, picks, edits=out) if jm.hook is not None else picks

    rounds = {g.round: g for g in jm.games}
    candidates: dict[str, list[EditChapter]] = {}
    for rnd, entries in edits.chapters.items():
        if not entries:
            continue
        if not editable(jm):
            dropped += [
                DroppedEdit(kind="chapter", id=e.id, round=rnd, reason=NOTE_READ_ONLY)
                for e in entries
            ]
            continue
        g = rounds.get(rnd)
        if g is None:
            dropped += [
                DroppedEdit(kind="chapter", id=e.id, round=rnd, reason=REASON_ROUND_GONE)
                for e in entries
            ]
            continue
        roots = {map_chapter_id(g, c): map_chapter_window(g, c) for c in g.chapters}
        kept, gone = _resolving(roots, entries, rnd)
        dropped += gone
        if kept:
            candidates[rnd] = kept

    chapters: dict[str, list[EditChapter]] = {}
    for rnd, entries in candidates.items():
        # one entry at a time, so an entry today's rules refuse (a drop the
        # hook now uses, a split too close to an edge) is left out alone;
        # a split piece always follows the piece it was cut from
        accepted: list[EditChapter] = []
        rejected: set[str] = set()
        for e in entries:
            if e.split_from is not None and e.split_from in rejected:
                dropped.append(
                    DroppedEdit(kind="chapter", id=e.id, round=rnd, reason=REASON_PARENT_GONE)
                )
                rejected.add(e.id)
                continue
            trial = {**chapters, rnd: [*accepted, e]}
            try:
                validate_chapters(jm, trial, edits=out)
            except ValueError as exc:
                dropped.append(DroppedEdit(kind="chapter", id=e.id, round=rnd, reason=str(exc)))
                rejected.add(e.id)
                continue
            accepted.append(e)
        if accepted:
            chapters[rnd] = accepted
    out.chapters = validate_chapters(jm, chapters, edits=out) if chapters else {}
    return out, dropped


__all__ = ["DroppedEdit", "rebase_edits"]
