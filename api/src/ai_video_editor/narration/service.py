"""Session use-cases: what the HTTP API (and any future surface) asks for.

SRP: no HTTP and no file paths here. Everything goes through the
`NarrationTarget` / `NarrationStore` protocols, so a new kind of video or a
new store needs no edit.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel

from ..config import settings
from . import anchors, sfx_service, targets
from .edits import (
    TakeTooShortError,
    apply_edit,
    check_no_overlap,
    media_refcount,
    punch_in,
    shift_session,
)
from .edits import split_take as split_take_pure
from .layout import camera_box
from .models import (
    MIN_TAKE_S,
    AudioMix,
    CameraBox,
    CameraRegion,
    GameAudioRegion,
    Marker,
    NarrationSession,
    PixelBox,
    SfxCue,
    Take,
    TakeEdit,
    TargetRef,
)
from .store import NarrationStore
from .targets import NarrationTarget

# Frame the browser lays the camera box out against; the page scales it.
REFERENCE_FRAME = (1920, 1080)


class TakeNotFoundError(LookupError):
    """No take with that id in the session."""


class SessionView(BaseModel):
    """The session plus what the page needs to draw it."""

    session: NarrationSession
    video_url: str
    game: str
    stale: bool
    camera_px: PixelBox  # the owner's box resolved for a 1920x1080 frame
    default_camera_px: PixelBox  # the game profile's box, ignoring overrides
    export_url: str | None = None  # narrated.mp4, once an export exists
    # The narration folder (takes/, narrated.mp4) under /workspace. Not always
    # next to the video: joined videos keep theirs in story/_joined/<key>/.
    narration_url: str | None = None
    # Shift that would re-align takes after the intro length changed.
    suggested_shift_s: float | None = None
    markers: list[Marker] = []  # chapters/games/inserts + owner cues, by time
    # Ids of takes whose anchor no longer resolves in the current join map
    # (their chapter was dropped or that footage trimmed away): drawn red.
    over_removed: list[str] = []
    # Who owns the sound effects: "baked" (in the video; the SFX row is read
    # only) or "narration" (the session's `sfx` lane, mixed at export).
    sfx_mode: str = "baked"
    # Sfx cue ids whose footage or piece the current join map no longer has.
    sfx_over_removed: list[str] = []


def _current_fingerprint(ref: TargetRef, target: NarrationTarget) -> str:
    return targets.fingerprint(target.video_path(ref.key))


def _join_map(ref: TargetRef, target: NarrationTarget):
    getter = getattr(target, "join_map", None)
    return getter(ref.key) if getter is not None else None


def _anchor_map(ref: TargetRef, target: NarrationTarget):
    """The target's join map when it supports take anchors (v3), else None.
    Targets without `join_map` (or story rounds) never anchor."""
    jm = _join_map(ref, target)
    return jm if anchors.anchors_supported(jm) else None


def sfx_mode(ref: TargetRef, target: NarrationTarget) -> str:
    """ "narration" when the join map hands the sounds to the page, else "baked"."""
    jm = _join_map(ref, target)
    return jm.options.sfx if jm is not None else "baked"


def _seed_sfx(ref: TargetRef, target: NarrationTarget, session: NarrationSession) -> bool:
    """In narration mode, add every render event the lane has not seen."""
    if sfx_mode(ref, target) != "narration":
        return False
    jm = _anchor_map(ref, target)
    if jm is None:
        return False
    from ..story.join import whoosh_asset

    plans = sfx_service.load_plans(jm)
    return sfx_service.seed_session(session, jm, plans, whoosh=whoosh_asset().is_file())


def _reanchor(takes: list[Take], jm, before: list[Take] | None = None) -> list[Take]:
    """Give a take an anchor from `jm` when it has none or, given `before`,
    when it is new or its `start_s` moved (a move, punch-in trim or split)."""
    old = {t.id: t for t in before or []}
    out = []
    for t in takes:
        prior = old.get(t.id)
        moved = before is not None and (prior is None or abs(prior.start_s - t.start_s) > 1e-6)
        if t.anchor is None or moved:
            t = t.model_copy(update={"anchor": anchors.anchor_at(jm, t.start_s)})
        out.append(t)
    return out


def _anchor_changed(
    ref: TargetRef, target: NarrationTarget, session: NarrationSession, before: list[Take]
) -> None:
    """After a take change: (re)anchor the new and moved takes against the
    current map, only while the takes line up with it (not stale)."""
    if is_stale(ref, target, session):
        return
    jm = _anchor_map(ref, target)
    if jm is not None:
        session.takes = _reanchor(session.takes, jm, before)


def load_or_create(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore
) -> NarrationSession:
    """The saved session; the first call saves an empty one pinned to the
    video as it is now. On a joined video with a v3 map, takes without an
    anchor get one from the current map (only while not stale; saved once)."""
    session = store.load(ref)
    if session is None:
        session = _new_session(ref, target)
        store.save(session)
    elif any(t.anchor is None for t in session.takes) and not is_stale(ref, target, session):
        jm = _anchor_map(ref, target)
        if jm is not None:
            takes = _reanchor(session.takes, jm)
            if takes != session.takes:
                session.takes = takes
                store.save(session)
    if _seed_sfx(ref, target, session):
        store.save(session)
    return session


def _new_session(ref: TargetRef, target: NarrationTarget) -> NarrationSession:
    return NarrationSession(
        target=ref, game=target.game(ref.key), video_fingerprint=_current_fingerprint(ref, target)
    )


def is_stale(ref: TargetRef, target: NarrationTarget, session: NarrationSession) -> bool:
    """Takes were recorded over an older version of the video. A session
    with no takes is never stale (nothing can be out of line)."""
    return bool(session.takes) and session.video_fingerprint != _current_fingerprint(ref, target)


def _narration_url(ref: TargetRef, target: NarrationTarget, store: NarrationStore) -> str:
    """URL of the narration folder: from the store's folder when it is under
    the workspace, else the `narration/` folder next to the video."""
    folder = store.export_path(ref).parent
    try:
        rel = folder.resolve().relative_to(settings.workspace_dir.resolve())
    except ValueError:
        return target.video_url(ref.key).rsplit("/", 1)[0] + "/narration"
    return "/workspace/" + rel.as_posix()


def load_cues(store: NarrationStore, ref: TargetRef) -> list[Marker]:
    """Owner cue markers from `cues.json`; a missing or invalid file is `[]`."""
    try:
        raw = json.loads(store.cues_path(ref).read_text(encoding="utf-8"))
        return [
            Marker(at_s=float(c["at_s"]), label=str(c.get("label", ""))[:80], kind="cue")
            for c in raw
        ]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def _export_url(ref: TargetRef, target: NarrationTarget, store: NarrationStore) -> str | None:
    """URL of `narrated.mp4` if it exists."""
    if not store.export_path(ref).is_file():
        return None
    return f"{_narration_url(ref, target, store)}/narrated.mp4"


def _suggested_shift(
    ref: TargetRef, target: NarrationTarget, session: NarrationSession
) -> float | None:
    current = target.intro_s(ref.key)
    pinned = session.pinned_intro_s
    if pinned is None or current is None or abs(current - pinned) <= 0.01:
        return None
    return round(current - pinned, 3)


def build_view(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, session: NarrationSession
) -> SessionView:
    w, h = REFERENCE_FRAME
    game = target.game(ref.key)
    return SessionView(
        session=session,
        # versioned like narrated.mp4: a re-join rewrites the file under the same name
        video_url=f"{target.video_url(ref.key)}?v={_current_fingerprint(ref, target)}",
        game=game,
        stale=is_stale(ref, target, session),
        camera_px=camera_box(session.camera, game, w, h),
        default_camera_px=camera_box(CameraBox(), game, w, h),
        export_url=_export_url(ref, target, store),
        narration_url=_narration_url(ref, target, store),
        suggested_shift_s=_suggested_shift(ref, target, session),
        markers=sorted(target.markers(ref.key) + load_cues(store, ref), key=lambda m: m.at_s),
        over_removed=_over_removed(ref, target, session),
        sfx_mode=sfx_mode(ref, target),
        sfx_over_removed=_sfx_over_removed(ref, target, session),
    )


def _sfx_over_removed(
    ref: TargetRef, target: NarrationTarget, session: NarrationSession
) -> list[str]:
    if not session.sfx:
        return []
    jm = _anchor_map(ref, target)
    return [] if jm is None else sfx_service.over_removed(session.sfx, jm)


def _over_removed(ref: TargetRef, target: NarrationTarget, session: NarrationSession) -> list[str]:
    """Takes whose anchor does not resolve in the current map. Before a
    relock this previews which takes the re-join removed."""
    if not any(t.anchor for t in session.takes):
        return []
    jm = _anchor_map(ref, target)
    if jm is None:
        return []
    return [t.id for t in session.takes if t.anchor and anchors.resolve(t.anchor, jm) is None]


def add_take(
    ref: TargetRef,
    target: NarrationTarget,
    store: NarrationStore,
    *,
    data: bytes,
    suffix: str,
    start_s: float,
    duration_s: float,
    has_camera: bool,
    replace: bool = True,
) -> Take:
    if duration_s < MIN_TAKE_S:
        raise TakeTooShortError(f"take must be at least {MIN_TAKE_S}s")
    session = load_or_create(ref, target, store)
    if not session.takes:  # the first take pins the video as it is now
        session.video_fingerprint = _current_fingerprint(ref, target)
        session.pinned_intro_s = target.intro_s(ref.key)
    take_id = uuid.uuid4().hex[:12]
    media = store.write_take(ref, take_id, data, suffix)
    take = Take(
        id=take_id,
        start_s=start_s,
        duration_s=duration_s,
        media=media,
        has_camera=has_camera,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    before = session.takes
    if replace:
        session.takes = punch_in(before, take, new_id=lambda: uuid.uuid4().hex[:12])
    else:
        session.takes = [*before, take]
    _anchor_changed(ref, target, session, before)
    store.save(session)
    _delete_orphans(ref, store, before, session.takes)
    return next(t for t in session.takes if t.id == take_id)


def _delete_orphans(
    ref: TargetRef, store: NarrationStore, before: list[Take], after: list[Take]
) -> None:
    """Delete media files that no remaining take plays from."""
    for media in {t.media for t in before}:
        if media_refcount(after, media) == 0:
            store.delete_take(ref, media)


def remove_take(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, take_id: str
) -> NarrationSession:
    session = load_or_create(ref, target, store)
    take = next((t for t in session.takes if t.id == take_id), None)
    if take is None:
        raise TakeNotFoundError(take_id)
    before = session.takes
    session.takes = [t for t in before if t.id != take_id]
    store.save(session)  # forget the take first; a leftover file is harmless
    _delete_orphans(ref, store, before, session.takes)
    return session


def set_camera(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, camera: CameraBox
) -> NarrationSession:
    session = load_or_create(ref, target, store)
    session.camera = camera
    store.save(session)
    return session


def _find(session: NarrationSession, take_id: str) -> int:
    for i, t in enumerate(session.takes):
        if t.id == take_id:
            return i
    raise TakeNotFoundError(take_id)


def edit_take(
    ref: TargetRef,
    target: NarrationTarget,
    store: NarrationStore,
    take_id: str,
    edit: TakeEdit,
) -> NarrationSession:
    session = load_or_create(ref, target, store)
    idx = _find(session, take_id)
    edited = apply_edit(session.takes[idx], edit)
    if edited.start_effective_s < 0:
        raise ValueError("offset would start the take before 0:00")
    before = list(session.takes)
    session.takes[idx] = edited
    _anchor_changed(ref, target, session, before)
    store.save(session)
    return session


def split_take(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, take_id: str, at_s: float
) -> NarrationSession:
    session = load_or_create(ref, target, store)
    idx = _find(session, take_id)
    first, second = split_take_pure(session.takes[idx], at_s, new_id=uuid.uuid4().hex[:12])
    before = list(session.takes)
    session.takes[idx : idx + 1] = [first, second]
    _anchor_changed(ref, target, session, before)
    store.save(session)
    return session


def set_mix(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, mix: AudioMix
) -> NarrationSession:
    session = load_or_create(ref, target, store)
    session.mix = mix
    store.save(session)
    return session


def set_game_regions(
    ref: TargetRef,
    target: NarrationTarget,
    store: NarrationStore,
    regions: list[GameAudioRegion],
) -> NarrationSession:
    check_no_overlap(regions)
    session = load_or_create(ref, target, store)
    session.game_regions = sorted(regions, key=lambda r: r.start_s)
    store.save(session)
    return session


def set_sfx(
    ref: TargetRef,
    target: NarrationTarget,
    store: NarrationStore,
    cues: list[SfxCue],
) -> NarrationSession:
    """Replace the SFX lane (narration mode only). New or moved cues get the
    anchor of their second; render events the lane has not seen yet are
    added on top (a re-join the page has not refetched). Raises ValueError
    in baked mode or on a kind the library has no sound for."""
    if sfx_mode(ref, target) != "narration":
        raise ValueError("the sounds are baked into this video: re-join with --sfx narration")
    unknown = sorted({c.kind for c in cues} - sfx_service.KINDS)
    if unknown:
        raise ValueError(f"unknown sfx kind(s): {', '.join(unknown)}")
    # load without seeding: a cue seeded here and then replaced would burn its key
    session = store.load(ref) or _new_session(ref, target)
    cues = sorted(cues, key=lambda c: c.at_s)
    jm = _anchor_map(ref, target)
    session.sfx = sfx_service.reanchor(cues, jm, session.sfx) if jm is not None else cues
    _seed_sfx(ref, target, session)
    store.save(session)
    return session


def reset_sfx(ref: TargetRef, target: NarrationTarget, store: NarrationStore) -> NarrationSession:
    """Back to the render's sounds: forget every cue and every seen event, then
    seed again (narration mode)."""
    session = load_or_create(ref, target, store)
    session.sfx = []
    session.sfx_seen = []
    _seed_sfx(ref, target, session)
    store.save(session)
    return session


def set_camera_regions(
    ref: TargetRef,
    target: NarrationTarget,
    store: NarrationStore,
    regions: list[CameraRegion],
) -> NarrationSession:
    check_no_overlap(regions)
    session = load_or_create(ref, target, store)
    session.camera_regions = sorted(regions, key=lambda r: r.start_s)
    store.save(session)
    return session


def relock(
    ref: TargetRef, target: NarrationTarget, store: NarrationStore, shift_s: float = 0.0
) -> NarrationSession:
    """Keep the takes and pin them to the video as it is now.

    Regions and takes without an anchor move by `shift_s` (the uniform
    shift). On a joined video with a v3 map, an anchored take goes to its
    anchor's second in the current map instead and is re-anchored there; a
    take whose anchor no longer resolves keeps its `start_s` and its old
    anchor (the view lists it in `over_removed`). Afterwards takes without an
    anchor get one from the current map."""
    session = load_or_create(ref, target, store)
    original = {t.id: t for t in session.takes}
    if shift_s != 0:
        session = shift_session(session, shift_s)
    jm = _anchor_map(ref, target)
    if jm is not None:
        takes = []
        for t in session.takes:
            if t.anchor is None:
                takes.append(t)
                continue
            at = anchors.resolve(t.anchor, jm)
            if at is None:  # over removed: stays where it was, unshifted
                takes.append(original[t.id])
                continue
            start = max(0.0, at, -t.offset_s)
            takes.append(
                t.model_copy(update={"start_s": start, "anchor": anchors.anchor_at(jm, start)})
            )
        session.takes = _reanchor(takes, jm)
        # cues: anchored ones follow their footage, whooshes their game; the
        # rest already moved with `shift_session`
        session.sfx, _ = sfx_service.relock_cues(session.sfx, jm, 0.0)
    session.video_fingerprint = _current_fingerprint(ref, target)
    session.pinned_intro_s = target.intro_s(ref.key)
    _seed_sfx(ref, target, session)  # events new to this join get their cue
    store.save(session)
    return session
