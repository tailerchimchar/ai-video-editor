"""The per-game catalog that travels with `story-push` so a later montage can
find every game and moment without the laptop (spec-finished-archive F4).

Pure builders: dicts in, JSON-ready dicts out. What never leaves: a puuid,
a Riot ID, other players, and anything with speech in it (`digest_ok`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from ..storage import vod_label

SPEECH_KEYS = frozenset({"transcript", "text", "words", "paraphrase", "quote"})
_MATCH_FIELDS = (
    "match_id",
    "champion",
    "kills",
    "deaths",
    "assists",
    "win",
    "game_duration_s",
    "game_version",
    "queue_id",
)


def match_summary(riot_dir: Path, asset: dict) -> dict | None:
    """Champion, K/D/A, result, length and match id for the owner's game, from
    the local Riot cache; None without one. The same fields `vod_label` puts
    in the Supabase sidecar, so no puuid, no Riot ID, no other players."""
    label = vod_label(asset, riot_dir=riot_dir)
    game = label.get("game")
    if not game or not game.get("champion"):
        return None
    out = {k: game.get(k) for k in _MATCH_FIELDS}
    out["recorded_at"] = label.get("recorded_at")
    out["duration_s"] = label.get("duration_s")
    return out


# What of a digest travels. `voice` is an LLM paraphrase of the owner's speech
# when the publish ran with paraphrase, `critic` is VLM prose, `copy` is
# written hook text, `drive` a bot file id, `asset_id` per machine: none of
# them (the data repo holds no prose, root CLAUDE.md).
DIGEST_FIELDS = ("version", "game", "round", "built_at", "lane")
DIGEST_CLIP_FIELDS = (
    "ref",
    "event",
    "start_s",
    "end_s",
    "panel",
    "events",
    "game_state",
    "energy",
    "match_confidence",
    "play_id",
)


def digest_catalog(data: dict) -> dict:
    """The digest with only the fields above: moments, their timestamps and
    verdict scalars. Commentary and every prose field are left out."""
    out = {k: data[k] for k in DIGEST_FIELDS if k in data}
    out["clips"] = [
        {k: clip[k] for k in DIGEST_CLIP_FIELDS if k in clip}
        for clip in data.get("clips", [])
        if isinstance(clip, dict)
    ]
    return out


def digest_ok(data: object, path: str = "") -> list[str]:
    """Paths of keys that may hold speech, anywhere in the digest; [] is a pass."""
    found: list[str] = []
    if isinstance(data, Mapping):
        for key, value in data.items():
            here = f"{path}.{key}" if path else str(key)
            if key in SPEECH_KEYS:
                found.append(here)
            found.extend(digest_ok(value, here))
    elif isinstance(data, list):
        for i, value in enumerate(data):
            found.extend(digest_ok(value, f"{path}[{i}]"))
    return found


def highlights_index(index: dict) -> list[dict]:
    """The clips of a highlights `index.json`, five fields each; failed cuts
    (no file) and the ranker's prose are left out."""
    out = []
    for clip in index.get("clips", []):
        if not clip.get("file"):
            continue
        out.append(
            {
                "file": clip["file"],
                "event": clip.get("event"),
                "start_s": clip.get("start_seconds"),
                "end_s": clip.get("end_seconds"),
                "hype": clip.get("hype_score"),
            }
        )
    return out


def find_highlights_index(workspace: Path, filename: str) -> Path | None:
    """The `highlights/<game>/<session>/index.json` cut from `filename`, if any."""
    root = workspace / "highlights"
    if not root.is_dir():
        return None
    for path in sorted(root.glob("*/*/index.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("source_recording") == filename:
            return path
    return None


def pool_index_with_stems(index: list[dict], stem_of: Mapping[str, str]) -> list[dict]:
    """The month pool index with `asset_id` swapped for the recording stem and
    the clip file name dropped (it carries the asset id too; the clips stay
    local). Entries for recordings not in `stem_of` are dropped (unknown here)."""
    out = []
    for entry in index:
        stem = stem_of.get(str(entry.get("asset_id")))
        if stem is None:
            continue
        rest = {k: v for k, v in entry.items() if k not in ("asset_id", "file")}
        out.append({"recording": stem, **rest})
    return out


def merge_pool(repo_entries: list[dict], mine: list[dict]) -> list[dict]:
    """The repo's pool index with this machine's entries added or refreshed,
    keyed by (recording, play_id); nothing is ever removed, so two machines
    pushing in turn only add."""
    key = lambda e: (e.get("recording"), e.get("play_id"))  # noqa: E731
    merged = {key(e): e for e in repo_entries if isinstance(e, dict)}
    for e in mine:
        merged[key(e)] = e
    return list(merged.values())
