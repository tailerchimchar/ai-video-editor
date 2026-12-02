"""`story-join --apply-edits <stem>`: re-join from the owner's hook and chapter edits.

The narrate page writes `WORKSPACE/story/<stem>.edits.json` (`hook_edits`).
Here every pick's window is checked against its chapter's footage; a window
that runs past it becomes ONE managed `Extend` request (`source="clip_edit"`)
in that round's `requests.json`.

Chapter edits (v3 maps only) become ONE managed `Cut` per planner chapter:
"the chapter at `at` becomes exactly these windows" (`chapter_edits.pieces`:
kept pieces, chronological; all dropped = no windows). A chapter an earlier
apply already cut (the map shows its pieces) gets that Cut's windows
rewritten, never a second Cut; a chapter whose wanted windows equal the map's
gets nothing, so applying unchanged edits writes nothing and renders nothing.
A hook pick that runs past a cut piece widens that piece's window instead of
adding an Extend.

Refused before any render: chapter edits on a v2 map, a round the map lacks,
a dropped chapter a hook pick uses. Each touched round re-renders once, the
picks resolve again (a split chapter: the piece holding the pick's start) and
the join runs with the picks in track order. The edits file is deleted after a
successful join.

Limitation: the chapter's bounds before our managed extend are rebuilt by
subtracting the previous extend in full. `requests.apply_requests` can clamp an
extend at the ends of the video or at a neighbouring chapter, so after such a
clamp the rebuilt bounds are a little wider than the real ones. The next run
then asks for slightly less than it needs; fix it by editing requests.json.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..config import settings
from .bookends import HookPick, hook_window_rec
from .chapter_edits import (
    NOTE_READ_ONLY,
    NOTE_REMOVE_FROM_HOOK,
    ChapterPiece,
    map_chapter_id,
    map_chapter_window,
    pieces,
)
from .hook_edits import (
    ChapterBase,
    EditPick,
    HookEdits,
    base_digest,
    chapter_bases,
    delete_edits,
    load_edits,
)
from .join_map import JoinGame, JoinMap, chapter_id
from .planner import Chapter, StoryPlan
from .render import StoryRenderError
from .requests import Cut, Extend, game_clock_s, load_requests, save_requests

CLIP_EDIT = "clip_edit"
_WIN_EPS = 1e-3

Window = tuple[float, float]


def _load_map(stem: str) -> JoinMap:
    path = Path(settings.workspace_dir) / "story" / f"{stem}.join.json"
    if not path.is_file():
        raise StoryRenderError(f"no join map for {stem}: {path}")
    jm = JoinMap.model_validate_json(path.read_text(encoding="utf-8"))
    if jm.schema_version < 2 or jm.hook is None:
        raise StoryRenderError(f"{stem} has no hook block (join map version {jm.schema_version})")
    return jm


def _resolve(plan: StoryPlan, round_name: str, cid: str, base: ChapterBase) -> int | None:
    """The chapter by id; else the chapter that holds the map chapter's midpoint
    (a non-play id and its start both move when the chapter is extended or
    merged), the nearest centre when several do."""
    for i, c in enumerate(plan.chapters):
        if chapter_id(round_name, c) == cid:
            return i
    mid = (base.chapter_rec_start_s + base.chapter_rec_end_s) / 2
    holding = [(i, c) for i, c in enumerate(plan.chapters) if c.start_s <= mid <= c.end_s]
    if not holding:
        return None
    return min(holding, key=lambda ic: abs((ic[1].start_s + ic[1].end_s) / 2 - mid))[0]


def _managed(reqs, ch: Chapter, offset: float) -> list[Extend]:
    return [
        r
        for r in reqs.requests
        if isinstance(r, Extend)
        and r.source == CLIP_EDIT
        and ch.start_s <= game_clock_s(r.at) + offset <= ch.end_s
    ]


def _rebased(
    plan: StoryPlan, idx: int, mode: str, b: ChapterBase, p: EditPick
) -> tuple[float, float]:
    """The pick's offsets from the CURRENT plan's base window. The edits are
    net from the map's base, and a re-render (an extended chapter) moves the
    base, so the wanted window (map base +- offsets, clamped to the chapter's
    footage) is re-expressed against the new base: the next map's base +-
    offsets is then exactly what was rendered, and a second apply with the
    same offsets asks for no further extend."""
    ch = plan.chapters[idx]
    base_s, base_e = hook_window_rec(plan, idx, mode)  # type: ignore[arg-type]
    lo = max(b.rec_start_s - p.start_s, min(ch.start_s, base_s))
    hi = min(b.rec_end_s + p.end_s, ch.end_s)
    return round(base_s - lo, 3), round(hi - base_e, 3)


def _render_plan(render, rnd: str, plan: StoryPlan, *, sfx: bool = True) -> None:
    # stories cut from plays keep their play ids only when re-rendered from plays
    plays = True if any(c.play_id for c in plan.chapters) else None
    render(asset_id=plan.asset_id, round=rnd, plays=plays, sfx=sfx)


def _check_chapter_edits(jm: JoinMap, edits: HookEdits) -> dict[str, list[ChapterPiece]]:
    """The pieces of every round the edits change; refuses (before any render)
    chapter edits on a v2 map, rounds the map lacks and dropped chapters a
    hook pick uses."""
    rounds = {rnd for rnd, entries in edits.chapters.items() if entries}
    if not rounds:
        return {}
    if jm.schema_version < 3:
        raise StoryRenderError(
            f"this video's join map is version {jm.schema_version}: {NOTE_READ_ONLY}"
        )
    unknown = sorted(rounds - {g.round for g in jm.games})
    if unknown:
        raise StoryRenderError(
            f"the chapter edits name rounds this video lacks: {', '.join(unknown)}"
        )
    by_round = pieces(jm, edits)
    for rnd in sorted(rounds):
        for p in by_round[rnd]:
            if p.dropped and p.in_hook:
                raise StoryRenderError(
                    f"{p.title} ({p.id}) is dropped but a hook clip uses it: "
                    f"{NOTE_REMOVE_FROM_HOOK}"
                )
    return {rnd: by_round[rnd] for rnd in rounds}


def _rec_windows(cut: Cut, off: float) -> list[Window]:
    return [(game_clock_s(a) + off, game_clock_s(b) + off) for a, b in cut.windows]


def _clock(rec: float, off: float) -> float:
    return round(max(rec - off, 0.0), 3)


def _same_windows(a: list[Window], b: list[Window]) -> bool:
    return len(a) == len(b) and all(
        abs(x[0] - y[0]) <= _WIN_EPS and abs(x[1] - y[1]) <= _WIN_EPS
        for x, y in zip(a, b, strict=True)
    )


def _owner(cut_wins: list[list[Window]], w: Window) -> tuple[int, int] | None:
    """(cut, window) of the managed Cut window that overlaps `w` most."""
    best, best_ov = None, 0.0
    for ci, wins in enumerate(cut_wins):
        for k, cw in enumerate(wins):
            ov = min(cw[1], w[1]) - max(cw[0], w[0])
            if ov > best_ov:
                best, best_ov = (ci, k), ov
    return best


def _plan_index(plan: StoryPlan, rnd: str, cid: str, w: Window) -> int | None:
    """The plan chapter of a map chapter: by id, else the one holding its midpoint."""
    for i, c in enumerate(plan.chapters):
        if chapter_id(rnd, c) == cid:
            return i
    mid = (w[0] + w[1]) / 2
    for i, c in enumerate(plan.chapters):
        if c.start_s <= mid <= c.end_s:
            return i
    return None


def _chapter_cuts(
    g: JoinGame,
    ps: list[ChapterPiece],
    plan: StoryPlan,
    cuts: list[Cut],
    say: Callable[[str], None],
) -> list[Cut]:
    """The round's managed Cuts after its chapter edits: a chapter an earlier
    Cut made gets that Cut's window replaced by its wanted windows (the Cut
    keeps its `at`, so it still finds the planner's chapter); any other
    changed chapter gets a new Cut at its current plan window's midpoint."""
    off = g.offset_s
    cut_wins = [_rec_windows(c, off) for c in cuts]
    replace: dict[tuple[int, int], list[Window]] = {}
    new: list[Cut] = []
    for c in g.chapters:
        cid, cur = map_chapter_id(g, c), map_chapter_window(g, c)
        wanted = [(p.rec_start_s, p.rec_end_s) for p in ps if p.parent_id == cid and not p.dropped]
        if _same_windows(wanted, [cur]):
            continue
        owner = _owner(cut_wins, cur)
        if owner is not None:
            replace[owner] = wanted
            continue
        idx = _plan_index(plan, g.round, cid, cur)
        if idx is None:
            say(f"skipped {cid}: no such chapter in {g.round} any more")
            continue
        pc = plan.chapters[idx]
        new.append(
            Cut(
                at=_clock((pc.start_s + pc.end_s) / 2, off),
                windows=[(_clock(a, off), _clock(b, off)) for a, b in wanted],
                split_from=cid,
                source=CLIP_EDIT,
            )
        )
    out: list[Cut] = []
    for ci, cut in enumerate(cuts):
        if not any(key[0] == ci for key in replace):
            out.append(cut)
            continue
        windows: list = []
        for k, w in enumerate(cut.windows):
            if (ci, k) in replace:
                windows += [(_clock(a, off), _clock(b, off)) for a, b in replace[(ci, k)]]
            else:
                windows.append(w)
        out.append(cut.model_copy(update={"windows": windows}))
    return out + new


def _widen(cuts: list[Cut], ch: Chapter, picks: list[Window], off: float) -> bool:
    """Widen the cut piece each hook pick sits in so it holds the pick's
    window (in place); False when no managed Cut makes this chapter."""
    cut_wins = [_rec_windows(c, off) for c in cuts]
    if _owner(cut_wins, (ch.start_s, ch.end_s)) is None:
        return False
    for lo, hi in picks:
        owner = _owner(cut_wins, (lo, max(hi, lo + _WIN_EPS)))
        if owner is None:
            continue
        ci, k = owner
        ws, we = cut_wins[ci][k]
        if lo < ws - _WIN_EPS or hi > we + _WIN_EPS:
            ns, ne = min(ws, lo), max(we, hi)
            cut_wins[ci][k] = (ns, ne)
            windows = list(cuts[ci].windows)
            windows[k] = (_clock(ns, off), _clock(ne, off))
            cuts[ci] = cuts[ci].model_copy(update={"windows": windows})
    return True


def _resolve_pick(
    plan: StoryPlan, rnd: str, cid: str, base: ChapterBase, rec_start: float, family: set[str]
) -> int | None:
    """After the re-render: the chapter, or the piece of it (same id, or
    `split_from` in its family) that holds the pick's start; else `_resolve`."""
    for i, c in enumerate(plan.chapters):
        related = chapter_id(rnd, c) == cid or (c.split_from is not None and c.split_from in family)
        if related and c.start_s - _WIN_EPS <= rec_start < c.end_s:
            return i
    return _resolve(plan, rnd, cid, base)


def apply_edits(
    video_stem: str,
    *,
    force: bool = False,
    say: Callable[[str], None] = print,
    render=None,
    join=None,
    sfx: str | None = None,
) -> Path:
    """`sfx` ("baked" | "narration") switches the join's sound ownership for
    this apply (the new map records it); None keeps the map's. Given without
    an edits file, the map's own picks are re-joined as they are."""
    from .cli import render_round
    from .hook_edits import fresh_edits
    from .join import _load_plan, default_out, intro_path, join_stories, story_path

    render = render or render_round
    join = join or join_stories

    jm = _load_map(video_stem)
    assert jm.hook is not None
    edits = load_edits(video_stem)
    if edits is None and sfx is not None:
        edits = fresh_edits(jm, video_stem)
    if edits is None:
        raise StoryRenderError("no edits file")
    wanted_sfx = sfx or jm.options.sfx
    wanted_baked = wanted_sfx == "baked"
    digest = base_digest(jm.hook, jm)
    if edits.base_digest != digest and not force:
        raise StoryRenderError(
            f"edits were made on {edits.base_digest}, the map is {digest}; "
            "re-join first or pass --force-edits"
        )

    chapter_pieces = _check_chapter_edits(jm, edits)
    intro = intro_path(jm.options.intro) if jm.options.intro else None
    if intro is not None:
        if edits.hook.picks:  # the intro replaces the hook: clip edits have nothing to land on
            say(f"ignored {len(edits.hook.picks)} hook clip(s): this join opens on {intro.name}")
            edits = edits.model_copy(update={"hook": edits.hook.model_copy(update={"picks": []})})
        if not intro.is_file():
            raise StoryRenderError(f"intro video missing on this machine: {intro}")

    rounds = [g.round for g in jm.games]
    games = {g.round: g for g in jm.games}
    offsets = {g.round: g.offset_s for g in jm.games}
    bases = chapter_bases(jm)
    plans: dict[str, StoryPlan] = {}
    # (round, chapter index in the current plan) -> wanted recording window
    wanted: dict[tuple[str, int], tuple[float, float]] = {}
    # the same, per pick (a cut piece widens to each pick it holds)
    pick_wins: dict[tuple[str, int], list[Window]] = {}
    resolved: list[tuple[EditPick, ChapterBase]] = []
    for p in sorted(edits.hook.picks, key=lambda x: x.at_s):
        b = bases.get(p.chapter_id)
        if b is None or b.round not in rounds:
            say(f"skipped {p.chapter_id}: no such chapter in {b.round if b else '?'} any more")
            continue
        plan = plans.setdefault(b.round, _load_plan(b.round))
        idx = _resolve(plan, b.round, p.chapter_id, b)
        if idx is None:
            say(f"skipped {p.chapter_id}: no such chapter in {b.round} any more")
            continue
        resolved.append((p, b))
        lo, hi = b.rec_start_s - p.start_s, b.rec_end_s + p.end_s
        old = wanted.get((b.round, idx))
        wanted[(b.round, idx)] = (lo, hi) if old is None else (min(old[0], lo), max(old[1], hi))
        pick_wins.setdefault((b.round, idx), []).append((lo, hi))

    touched: list[str] = []
    by_round: dict[str, list[int]] = {}
    for rnd, idx in wanted:
        by_round.setdefault(rnd, []).append(idx)
    for rnd in rounds:
        if rnd not in by_round and rnd not in chapter_pieces:
            continue
        story_dir = Path(settings.workspace_dir) / "story" / rnd
        reqs = load_requests(story_dir)
        before = reqs.model_dump(mode="json")
        off = offsets[rnd]
        plan = plans.setdefault(rnd, _load_plan(rnd))
        old_cuts = [r for r in reqs.requests if isinstance(r, Cut) and r.source == CLIP_EDIT]
        cuts = list(old_cuts)
        if rnd in chapter_pieces:
            cuts = _chapter_cuts(games[rnd], chapter_pieces[rnd], plan, cuts, say)
        for idx in by_round.get(rnd, []):
            ch = plan.chapters[idx]
            if _widen(cuts, ch, pick_wins[(rnd, idx)], off):
                continue  # the cut decides this chapter's footage
            old = _managed(reqs, ch, off)
            reqs.requests = [r for r in reqs.requests if r not in old]
            # the chapter as it was before our managed extend(s)
            base_s = ch.start_s + sum(r.before_s for r in old)
            base_e = ch.end_s - sum(r.after_s for r in old)
            lo, hi = wanted[(rnd, idx)]
            before_s, after_s = max(0.0, base_s - lo), max(0.0, hi - base_e)
            if before_s > 0 or after_s > 0:
                mid = (base_s + base_e) / 2 - off
                reqs.requests.append(
                    Extend(
                        at=round(max(mid, 0.0), 3),
                        before_s=round(before_s, 3),
                        after_s=round(after_s, 3),
                        source=CLIP_EDIT,
                    )
                )
        if cuts != old_cuts:  # replaced as a set, never stacked
            reqs.requests = [r for r in reqs.requests if r not in old_cuts] + cuts
        if reqs.model_dump(mode="json") != before:
            save_requests(story_dir, reqs)
            touched.append(rnd)
    for rnd in rounds:  # a machine that has the plan but never rendered the story
        marker = story_path(rnd).parent / "story.stale"
        if rnd in touched:
            continue
        if not story_path(rnd).is_file():
            say(f"rendering {rnd} (no story.mp4 on this machine)")
        elif marker.is_file():
            say(f"rendering {rnd} (plan changed since the last render on this machine)")
        elif plans.setdefault(rnd, _load_plan(rnd)).sfx_baked != wanted_baked:
            how = "with" if wanted_baked else "without"
            say(f"re-rendering {rnd} ({how} the baked sounds)")
        else:
            continue
        _render_plan(render, rnd, _load_plan(rnd), sfx=wanted_baked)
        marker.unlink(missing_ok=True)
        plans[rnd] = _load_plan(rnd)  # the render rewrote story.json
    for rnd in touched:
        say(f"re-rendering {rnd} for the edited clips and chapters")
        _render_plan(render, rnd, plans[rnd], sfx=wanted_baked)
        (story_path(rnd).parent / "story.stale").unlink(missing_ok=True)
        plans[rnd] = _load_plan(rnd)

    # the re-render can shift, merge, split or reorder chapters: resolve again
    split_of = {
        map_chapter_id(g, c): c.split_from for g in jm.games for c in g.chapters if c.split_from
    }
    final: list[tuple[EditPick, str, int]] = []
    for p, b in resolved:
        family = {p.chapter_id} | ({split_of[p.chapter_id]} if p.chapter_id in split_of else set())
        idx = _resolve_pick(
            plans[b.round], b.round, p.chapter_id, b, b.rec_start_s - p.start_s, family
        )
        if idx is None:
            say(f"skipped {p.chapter_id}: no such chapter in {b.round} any more")
            continue
        final.append((p, b.round, idx))
    if edits.hook.picks and not final:  # never join an empty hook by accident
        n = len(edits.hook.picks)
        raise StoryRenderError(f"none of the {n} hook picks could be resolved; nothing re-joined")

    mode = edits.hook.mode
    picks = []
    for p, rnd, idx in final:
        start_s, end_s = _rebased(plans[rnd], idx, mode, bases[p.chapter_id], p)
        picks.append(
            HookPick(
                game=rounds.index(rnd) + 1,
                chapter=idx + 1,
                text=next((x.text for x in jm.hook.picks if x.id == p.id), ""),
                mode=mode,  # type: ignore[arg-type]
                start_s=start_s,
                end_s=end_s,
                id=p.id,
            )
        )
    out = join(
        rounds,
        default_out(rounds),
        subscribe_after=jm.options.subscribe_after,
        title=jm.title,
        hook=picks,
        hook_title=edits.hook.title if edits.hook.title is not None else jm.hook.title,
        outro=jm.options.outro,
        music_start_s=jm.options.music_start_s,
        sfx=wanted_sfx,
        **({"intro": intro} if intro is not None else {}),
    )
    delete_edits(video_stem)
    return Path(out)
