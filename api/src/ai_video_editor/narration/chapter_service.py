"""Body chapter edits of a joined video (use-cases behind the /chapters routes).

The edits live in the same `<stem>.edits.json` as the hook picks (`chapters`
part, `story/hook_edits.EditChapter`); the rules are `story/chapter_edits.py`.
Every write keeps the file's hook part. `story-join --apply-edits <stem>`
applies them on the PC. A v2 map is read only: the view says
"re-join on master to edit chapters" and a write is refused with that note.
"""

from __future__ import annotations

from ..story.chapter_edits import ChaptersView, chapters_view, validate_chapters
from ..story.hook_edits import EditChapter, HookEdits, base_digest, fresh_edits, load_edits
from .hook_service import StaleEdits, current_edits, require_map, store_edits
from .targets import NarrationTarget


def get_chapters(target: NarrationTarget, key: str) -> ChaptersView:
    jm = require_map(target, key)
    return chapters_view(jm, key, load_edits(key))


def set_chapters(
    target: NarrationTarget, key: str, chapters: dict[str, list[EditChapter]]
) -> ChaptersView:
    """Replace the per-round chapter edits (clamped; ValueError naming what is
    wrong, StaleEdits when the file predates the current join)."""
    jm = require_map(target, key)
    assert jm.hook is not None
    existing = current_edits(jm, key)
    hook = existing.hook if existing else fresh_edits(jm, key).hook
    context = HookEdits(video=key, base_digest=base_digest(jm.hook, jm), hook=hook)
    clean = validate_chapters(jm, chapters, edits=context)
    store_edits(jm, key, hook, clean)
    return chapters_view(jm, key, load_edits(key))


def reset_chapters(target: NarrationTarget, key: str) -> ChaptersView:
    """Discard the chapter edits; the hook edits stay (a stale file: 409)."""
    jm = require_map(target, key)
    existing = current_edits(jm, key)
    if existing is not None:
        store_edits(jm, key, existing.hook, {})
    return chapters_view(jm, key, load_edits(key))


__all__ = ["StaleEdits", "get_chapters", "reset_chapters", "set_chapters"]
