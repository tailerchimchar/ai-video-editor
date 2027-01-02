"""The Valorant understanding pass: events -> rounds -> free ranker, frozen to
`WORKSPACE/plays/<asset_id>.json` like `league.understand`. Internal only; the
storyboard itself is never rendered. This pass is free: no model is called."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from .. import storage
from ..config import settings
from ..overwolf_log import events_for_video
from .models import RoundNote, Side, Storyboard
from .plays import rank_plays
from .rounds import build_ocr_rounds, build_rounds, checked_kda, parse_events

_log = logging.getLogger(__name__)
FLAG = "VALORANT_STORYBOARD_ENABLED"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class StoryboardError(ValueError):
    """The pass cannot run; the message says why."""


def _checked(asset_id: str) -> str:
    if not _SAFE_ID.match(asset_id or ""):
        raise StoryboardError(f"bad asset id {asset_id!r}")
    return asset_id


def storyboard_path(asset_id: str) -> Path:
    return Path(settings.workspace_dir) / "plays" / f"{_checked(asset_id)}.json"


def events_path(asset_id: str) -> Path:
    return Path(settings.workspace_dir) / "events" / f"{_checked(asset_id)}.json"


def _read_json(path: Path) -> dict | list | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _block(doc) -> dict | None:
    """The events block of a whole label, or the block itself."""
    if not isinstance(doc, dict):
        return None
    block = doc.get("events") if "events" in doc else doc
    return block if isinstance(block, dict) and block.get("items") else None


def keep_label_events(asset_id: str, key: str) -> None:
    """Cache a pulled VOD's label events (sanitised). Never fails the pull."""
    try:
        s3 = storage.client()
        label = storage.get_json(s3, settings.storage_outplayed_bucket, storage.meta_key(key))
        block = _block(label)
        if block is None:
            return
        items = [
            {"type": e.type, "t_s": e.t_s, "data": "" if e.n is None else str(e.n)}
            for e in parse_events(
                block["items"], include_defeat=settings.valorant_final_score_fix_enabled
            )
        ]
        path = events_path(asset_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = {"source": "outplayed_log", "items": items}
        path.write_text(json.dumps(doc), encoding="utf-8")
    except Exception as exc:
        _log.warning("events for %s not kept: %s", key, exc)


def find_events(asset_id: str, video_path: str | None, explicit: Path | None = None) -> dict:
    """The label-shaped document holding the events: the explicit file, the
    `<video>.meta.json` sidecar, a `meta.json` beside the video that names it,
    the cache kept at pull time, then the local Outplayed log."""
    if explicit is not None:
        doc = _read_json(explicit)
        if _block(doc) is None:
            raise StoryboardError(f"no events in {explicit}")
        return doc
    candidates: list[Path] = []
    if video_path:
        video = Path(video_path)
        candidates.append(video.with_name(video.name + storage.META_SUFFIX))
        beside = _read_json(video.with_name("meta.json"))
        if isinstance(beside, dict) and beside.get("filename") == video.name and _block(beside):
            return beside
    candidates.append(events_path(asset_id))
    for path in candidates:
        doc = _read_json(path)
        if _block(doc) is not None:
            return doc
    block = (
        storage.events_block(events_for_video(video_path), title="Valorant")
        if (video_path)
        else None
    )
    if block is None:
        raise StoryboardError(f"no recorder events for {asset_id}; pass --events <meta.json>")
    return {"events": block}


def load_storyboard(asset_id: str) -> Storyboard | None:
    """The frozen storyboard, or None when missing, unreadable or a League file."""
    try:
        doc = _read_json(storyboard_path(asset_id))
    except StoryboardError:
        return None
    if not isinstance(doc, dict) or doc.get("game") != "valorant":
        return None
    try:
        return Storyboard.model_validate(doc)
    except ValueError as exc:
        _log.warning("unreadable storyboard for %s: %s", asset_id, exc)
        return None


def save_storyboard(board: Storyboard) -> Path:
    path = storyboard_path(board.asset_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(board.model_dump_json(indent=2), encoding="utf-8")
    return path


def _notes(raw) -> list[RoundNote]:
    if isinstance(raw, dict):
        raw = raw.get("rounds")
    return [RoundNote.model_validate(n) for n in raw or []]


def understand_game(
    asset_id: str,
    video_path: str | None = None,
    *,
    events_file: Path | None = None,
    notes_file: Path | None = None,
    first_side: Side | None = None,
    duration_s: float | None = None,
    force: bool = False,
) -> Storyboard:
    if not settings.valorant_storyboard_enabled:
        raise StoryboardError(f"the Valorant storyboard requires {FLAG}=true")
    path = storyboard_path(asset_id)
    if path.is_file():
        frozen = load_storyboard(asset_id)
        if frozen is None:
            raise StoryboardError(f"{path} exists and is not a Valorant storyboard")
        if not force:
            return frozen
    doc = find_events(asset_id, video_path, events_file)
    events = parse_events(
        _block(doc)["items"], include_defeat=settings.valorant_final_score_fix_enabled
    )
    # Preserve the existing round construction and other uses of recorded events.
    defeat = next((e.t_s for e in events if e.type == "defeat"), None)
    events = [e for e in events if e.type != "defeat"]
    if not events:
        raise StoryboardError("the events file holds no usable events")
    raw_notes = doc.get("rounds")
    if notes_file is not None:
        raw_notes = _read_json(notes_file)
        if raw_notes is None:
            raise StoryboardError(f"cannot read {notes_file}")
        if first_side is None and isinstance(raw_notes, dict):
            first_side = raw_notes.get("first_side")
    if first_side not in (None, "attack", "defense"):
        raise StoryboardError(f"unknown side {first_side!r}")
    duration = float(duration_s or doc.get("duration_s") or events[-1].t_s + 10)
    notes = _notes(raw_notes)
    hud = None
    if not notes and video_path:  # explicit notes stay an override
        from .ocr import cached_hud

        hud = cached_hud(video_path, path.with_suffix(".ocr.json"))
    extra: dict = {}
    if hud is not None and hud.scores:
        rounds = build_ocr_rounds(
            events,
            duration,
            hud.scores,
            final=hud.final,
            end_s=hud.end_s,
            kda=hud.kda,
            first_side=first_side,
        )
        extra = {"ocr": True, "final_score": hud.final, "kda_reads": checked_kda(hud.kda, events)}
    else:
        if hud is not None:
            _log.warning("no round score read off %s; inferring rounds from events", asset_id)
        rounds = build_rounds(events, duration, notes=notes, first_side=first_side)
    rank_plays(rounds)
    board = Storyboard(
        asset_id=asset_id,
        duration_s=duration,
        won=any(e.type == "victory" for e in events),
        events=events,
        rounds=rounds,
        strip_defeat_s=defeat,
        **extra,
    )
    save_storyboard(board)
    return board
