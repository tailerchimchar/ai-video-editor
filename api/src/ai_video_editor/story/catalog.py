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
    """The month pool index with `asset_id` swapped for the recording stem;
    entries for recordings not in `stem_of` are dropped (unknown here)."""
    out = []
    for entry in index:
        stem = stem_of.get(str(entry.get("asset_id")))
        if stem is None:
            continue
        rest = {k: v for k, v in entry.items() if k != "asset_id"}
        out.append({"recording": stem, **rest})
    return out
