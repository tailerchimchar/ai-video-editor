"""Hook picks and the storyboard of a joined video (use-cases behind the routes).

The picks are saved next to the joined video as `<stem>.edits.json`
(`story/hook_edits.py`); `story-join --apply-edits` applies them. The file
also holds the body chapter edits (`chapter_service.py`): every write here
keeps them, and the file goes away only when neither part differs from the
rendered video. The joined key IS the stem.
"""

from __future__ import annotations

from pydantic import BaseModel

from ..story.chapter_edits import ChaptersView, chapters_view, pieces
from ..story.hook_edits import (
    EditChapter,
    EditHook,
    EditPick,
    HookEdits,
    HookView,
    base_digest,
    base_len,
    chapter_bases,
    chapter_id_of,
    delete_edits,
    fresh_edits,
    hook_view,
    load_edits,
    save_edits,
    validate_picks,
)
from ..story.join_map import JoinMap
from ..story.rebase_edits import DroppedEdit, rebase_edits
from .targets import NarrationTarget


class HookUnavailable(LookupError):  # noqa: N818
    """The video has no join map, or an old one without a hook block."""


class StaleEdits(RuntimeError):  # noqa: N818
    """An edits file made against base windows a re-join has since replaced."""


class NoEdits(LookupError):  # noqa: N818
    """There is no edits file to rebase."""


ERR_PICK_DROPPED = "that chapter is dropped: restore it first"


def require_map(target: NarrationTarget, key: str) -> JoinMap:
    jm = target.join_map(key)
    if jm is None or jm.hook is None:
        raise HookUnavailable("no hook data for this video")
    return jm


def current_edits(jm: JoinMap, key: str) -> HookEdits | None:
    """The edits file, or StaleEdits when it was made against base windows
    this map no longer has."""
    assert jm.hook is not None
    existing = load_edits(key)
    if existing is not None and existing.base_digest != base_digest(jm.hook, jm):
        raise StaleEdits("the video was re-joined since these changes: discard or rebase")
    return existing


def store_edits(
    jm: JoinMap, key: str, hook: EditHook, chapters: dict[str, list[EditChapter]]
) -> None:
    """Write both parts (schema_version 2), or delete the file when the hook
    is the rendered one and there are no chapter edits."""
    assert jm.hook is not None
    if hook == fresh_edits(jm, key).hook and not chapters:
        delete_edits(key)
        return
    save_edits(
        HookEdits(video=key, base_digest=base_digest(jm.hook, jm), hook=hook, chapters=chapters)
    )


def get_hook(target: NarrationTarget, key: str) -> HookView:
    jm = require_map(target, key)
    return hook_view(jm, key, load_edits(key))


def set_hook_picks(
    target: NarrationTarget,
    key: str,
    picks: list[EditPick],
    *,
    mode: str | None = None,
    title: str | None = None,
) -> HookView:
    jm = require_map(target, key)
    assert jm.hook is not None
    existing = current_edits(jm, key)
    prev = existing.hook if existing else None
    chapters = existing.chapters if existing else {}
    new = HookEdits(
        video=key,
        base_digest=base_digest(jm.hook, jm),
        hook=EditHook(
            mode=mode or (prev.mode if prev else jm.hook.mode),
            title=title if title is not None else (prev.title if prev else jm.hook.title),
            picks=[],
        ),
        chapters=chapters,
    )
    new.hook.picks = validate_picks(jm, picks, edits=new)
    if chapters and any(
        p.dropped and p.in_hook for gm in pieces(jm, new).values() for p in gm
    ):  # a hook clip is cut from its chapter's footage
        raise ValueError(ERR_PICK_DROPPED)
    store_edits(jm, key, new.hook, chapters)
    return hook_view(jm, key, load_edits(key))


def reset_hook(target: NarrationTarget, key: str) -> HookView:
    """Back to the rendered hook; chapter edits stay. A stale or unreadable
    file is discarded whole (its chapter edits were made against the old join
    too)."""
    jm = require_map(target, key)
    try:
        existing = current_edits(jm, key)
    except (StaleEdits, ValueError):
        existing = None
        delete_edits(key)
    if existing is not None:
        store_edits(jm, key, fresh_edits(jm, key).hook, existing.chapters)
    return hook_view(jm, key, load_edits(key))


class RebaseResult(BaseModel):
    hook: HookView
    chapters: ChaptersView
    kept: int  # hook picks + chapter entries carried over
    dropped: list[DroppedEdit]  # the edits left out, with why


def rebase(target: NarrationTarget, key: str) -> RebaseResult:
    """Carry the edits file over to the current join (spec §4.9): keep what
    still resolves, clamp it, write it against the current digest and list
    the rest. NoEdits when there is no file; ValueError when it is unreadable."""
    jm = require_map(target, key)
    existing = load_edits(key)
    if existing is None:
        raise NoEdits("no edits file")
    new, dropped = rebase_edits(jm, existing)
    store_edits(jm, key, new.hook, new.chapters)
    edits = load_edits(key)
    return RebaseResult(
        hook=hook_view(jm, key, edits),
        chapters=chapters_view(jm, key, edits),
        kept=len(new.hook.picks) + sum(len(v) for v in new.chapters.values()),
        dropped=dropped,
    )


class StoryboardChapter(BaseModel):
    id: str
    title: str
    kind: str
    game_start_s: float
    game_end_s: float
    video_start_s: float
    kill_times_s: list[float]
    death_times_s: list[float]
    in_hook: bool
    has_hook_window: bool
    hook_len_s: float | None = None  # its base window's length in the hook (None = no window)


class StoryboardGame(BaseModel):
    round: str
    label: str
    offset_s: float
    chapters: list[StoryboardChapter]


class Storyboard(BaseModel):
    schema_version: int
    video: str
    title: str
    rendered_intro_s: float
    intro_after_s: float
    outro_s: float
    hook: HookView
    games: list[StoryboardGame]
    chapters: ChaptersView  # the body chapters with their edits (GET/PUT /chapters)


def storyboard(target: NarrationTarget, key: str) -> Storyboard:
    jm = require_map(target, key)
    edits = load_edits(key)
    view = hook_view(jm, key, edits)
    bases = chapter_bases(jm)
    in_hook = {p.chapter_id for p in view.picks}
    games = [
        StoryboardGame(
            round=g.round,
            label=g.label,
            offset_s=g.offset_s,
            chapters=[
                StoryboardChapter(
                    id=(cid := chapter_id_of(g, c)),
                    title=c.title,
                    kind=c.kind,
                    game_start_s=c.game_start_s,
                    game_end_s=c.game_end_s,
                    video_start_s=c.video_start_s,
                    kill_times_s=c.kill_times_s,
                    death_times_s=c.death_times_s,
                    in_hook=cid in in_hook,
                    has_hook_window=cid in bases,
                    hook_len_s=round(base_len(bases[cid], view.mode), 3) if cid in bases else None,
                )
                for c in g.chapters
            ],
        )
        for g in jm.games
    ]
    return Storyboard(
        schema_version=jm.schema_version,
        video=key,
        title=jm.title,
        rendered_intro_s=jm.intro_s,
        intro_after_s=view.intro_after_s,
        outro_s=jm.outro_s,
        hook=view,
        games=games,
        chapters=chapters_view(jm, key, edits),
    )
