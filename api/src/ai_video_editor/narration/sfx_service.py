"""The SFX lane's server side (spec-narrate-sfx-lane §6.3): where the render
would have put each sound, seeded into the session as cues; relocking them
through anchors after a re-join; the sound library the page and the export
share. The maths is pure; `load_plans` and `library` touch the disk.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from pydantic import BaseModel

from ..config import settings
from ..sfx_library import death_path, kaching_path, sfx_hit_s
from ..story.join import SWIPE_S, _whoosh_peak, whoosh_asset
from ..story.join_map import JoinMap
from ..story.planner import Chapter, StoryPlan
from ..story.render import effect_time_map
from . import anchors
from .models import NarrationSession, SfxCue

# The volumes the story render used (render.py `_sfx_entries`, join.py whoosh).
SEED_VOLUMES: dict[str, float] = {"kill": 0.8, "death": 0.9, "whoosh": 1.0}
KINDS = frozenset(SEED_VOLUMES)
_EPS = 1e-6


class SfxSound(BaseModel):
    """One library sound the page can play and the export can mix."""

    kind: str
    label: str
    url: str  # /workspace/... (static mount)
    hit_s: float
    default_volume: float


def _url(path: Path) -> str:
    """The static-mount url of a workspace file."""
    try:
        rel = Path(path).resolve().relative_to(Path(settings.workspace_dir).resolve())
    except ValueError:
        return Path(path).as_posix()
    return "/workspace/" + rel.as_posix()


def library() -> list[SfxSound]:
    """The sounds the lane can place: ka-ching (kill), death, and the whoosh
    when WORKSPACE/sfx/whoosh.wav exists. The first two are synthesised on
    first use, as the story render does."""
    out: list[SfxSound] = []
    sounds = (
        ("kill", "ka-ching", kaching_path(), False),
        ("death", "death", death_path(), False),
        ("whoosh", "whoosh", whoosh_asset(), True),
    )
    for kind, label, path, peak in sounds:
        if not Path(path).is_file():
            continue
        hit = _whoosh_peak(Path(path)) if peak else sfx_hit_s(Path(path))
        out.append(
            SfxSound(
                kind=kind, label=label, url=_url(path), hit_s=hit, default_volume=SEED_VOLUMES[kind]
            )
        )
    return out


def new_cue_id() -> str:
    return uuid.uuid4().hex[:12]


def event_key(round_: str, kind: str, rec_s: float) -> str:
    """The identity of one render event: its round, kind and recording second."""
    return f"{round_}:{kind}:{rec_s:.3f}"


def _plan_chapter(plan: StoryPlan, rec_s: float) -> Chapter | None:
    """The plan chapter whose window holds `rec_s`; a piece starting exactly
    where a chapter ends belongs to the next one (chapters cut back to back)."""
    for ch in plan.chapters:
        if ch.start_s - _EPS <= rec_s < ch.end_s - _EPS:
            return ch
    return None


def piece_starts(jm: JoinMap) -> dict[str, float]:
    """Where each whoosh-able piece starts: every game by round, the outro."""
    out = {g.round: g.video_start_s for g in jm.games}
    for ins in jm.inserts:
        if ins.kind == "outro":
            out["outro"] = ins.at_s
    return out


def seed_cues(
    jm: JoinMap,
    plans: Mapping[str, StoryPlan],
    seen: Iterable[str],
    *,
    whoosh: bool,
    new_id: Callable[[], str] = new_cue_id,
) -> tuple[list[SfxCue], list[str]]:
    """Every sound the render would have added that `seen` does not hold:
    the cues (sorted by `at_s`) and their event keys. Chapter kills and deaths
    come from the story plans (unrounded, through the effect time map, so a
    slow-mo chapter lands them where the render did), hook-piece events from
    the map's picks, one whoosh per swipe (only with `whoosh`)."""
    seen_set = set(seen)
    out: list[SfxCue] = []
    keys: list[str] = []

    def add(kind: str, at: float, key: str, **extra) -> None:
        if key in seen_set or key in keys:
            return
        cue = SfxCue(id=new_id(), kind=kind, at_s=round(at, 3), volume=SEED_VOLUMES[kind], **extra)
        out.append(cue)
        keys.append(key)

    for g in jm.games:
        plan = plans.get(g.round)
        for c in g.chapters:
            if plan is None or c.rec_start_s is None or c.rec_end_s is None:
                continue
            if c.video_end_s is None:
                continue
            ch = _plan_chapter(plan, c.rec_start_s)
            if ch is None:
                continue
            tmap = effect_time_map([] if ch.broll else ch.effects, ch.start_s, ch.end_s)
            base = tmap(c.rec_start_s)
            for kind, times in (("kill", ch.kill_times_s), ("death", ch.death_times_s)):
                for t in times:
                    if not (c.rec_start_s - _EPS <= t < c.rec_end_s - _EPS):
                        continue
                    at = round(c.video_start_s + tmap(t) - base, 3)
                    if at >= c.video_end_s - _EPS:
                        continue
                    add(kind, at, event_key(g.round, kind, t), anchor=anchors.anchor_at(jm, at))
    picks = jm.hook.picks if jm.hook else []
    for p in picks:
        for ev in p.events:
            if ev.kind not in SEED_VOLUMES:
                continue
            at = round(p.video_start_s + ev.rec_s - (p.rec_start_s - p.start_s), 3)
            if not (p.video_start_s - _EPS <= at < p.video_end_s - _EPS):
                continue
            key = f"hook:{p.id}:{ev.kind}:{ev.rec_s:.3f}"
            add(ev.kind, at, key, anchor=anchors.anchor_at(jm, at))
    if whoosh:
        for p in picks[1:]:
            at = p.video_start_s + SWIPE_S / 2
            add("whoosh", at, f"whoosh:hook:{p.id}", anchor=anchors.anchor_at(jm, at))
        for g in jm.games:
            if g.video_start_s > _EPS:
                add("whoosh", g.video_start_s + SWIPE_S / 2, f"whoosh:{g.round}", at_game=g.round)
        for ins in jm.inserts:
            if ins.kind == "outro":
                add("whoosh", ins.at_s + SWIPE_S / 2, "whoosh:outro", at_game="outro")
    out.sort(key=lambda c: c.at_s)
    return out, keys


def seed_session(
    session: NarrationSession,
    jm: JoinMap,
    plans: Mapping[str, StoryPlan],
    *,
    whoosh: bool,
    new_id: Callable[[], str] = new_cue_id,
) -> bool:
    """Add every unseen render event to the session's lane; True when any was."""
    cues, keys = seed_cues(jm, plans, session.sfx_seen, whoosh=whoosh, new_id=new_id)
    if not cues:
        return False
    session.sfx = sorted([*session.sfx, *cues], key=lambda c: c.at_s)
    session.sfx_seen = [*session.sfx_seen, *keys]
    return True


def relock_cues(cues: list[SfxCue], jm: JoinMap, shift_s: float) -> tuple[list[SfxCue], list[str]]:
    """The cues on the current map: an anchored cue goes to its anchor's second
    (re-anchored there), a whoosh to its game's (or the outro's) new start +
    half a swipe, anything else moves by `shift_s` (never before 0). Cues
    whose anchor or game is gone keep their second and are listed second."""
    starts = piece_starts(jm)
    out: list[SfxCue] = []
    gone: list[str] = []
    for c in cues:
        if c.anchor is not None:
            at = anchors.resolve(c.anchor, jm)
            if at is None:
                out.append(c)
                gone.append(c.id)
                continue
            moved = {"at_s": round(at, 3), "anchor": anchors.anchor_at(jm, at)}
            out.append(c.model_copy(update=moved))
        elif c.at_game is not None:
            start = starts.get(c.at_game)
            if start is None:
                out.append(c)
                gone.append(c.id)
                continue
            out.append(c.model_copy(update={"at_s": round(start + SWIPE_S / 2, 3)}))
        else:
            out.append(c.model_copy(update={"at_s": round(max(0.0, c.at_s + shift_s), 3)}))
    return out, gone


def over_removed(cues: list[SfxCue], jm: JoinMap) -> list[str]:
    """Cue ids whose footage (anchor) or piece (game) is not in `jm` any more."""
    return relock_cues(cues, jm, 0.0)[1]


def reanchor(cues: list[SfxCue], jm: JoinMap, before: list[SfxCue]) -> list[SfxCue]:
    """A new or moved cue (vs `before`) gets the anchor of its second and
    loses its game pin; the rest keep theirs."""
    old = {c.id: c for c in before}
    out = []
    for c in cues:
        prior = old.get(c.id)
        if prior is None or abs(prior.at_s - c.at_s) > _EPS:
            c = c.model_copy(update={"anchor": anchors.anchor_at(jm, c.at_s), "at_game": None})
        out.append(c)
    return out


def load_plans(jm: JoinMap) -> dict[str, StoryPlan]:
    """Each game's story plan (`JoinGame.story_json`, relative to
    WORKSPACE/story when not absolute; falling back to the round folder).
    Unreadable plans are left out: their chapters seed nothing."""
    root = Path(settings.workspace_dir) / "story"
    out: dict[str, StoryPlan] = {}
    for g in jm.games:
        candidates = []
        if g.story_json:
            p = Path(g.story_json)
            candidates.append(p if p.is_absolute() else root / p)
        candidates.append(root / g.round / "story.json")
        for path in candidates:
            try:
                out[g.round] = StoryPlan.model_validate_json(path.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
    return out
