"""Paid Jev and trim answers, frozen per asset and round in
`WORKSPACE/plays/<asset_id>.valorant-ai.json`, beside the storyboard. A rerun,
even one that rebuilds the storyboard, reuses them; delete the file to ask again.
Only numbers and flags are stored."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from pydantic import BaseModel, Field

from .models import Round, Verdict, Window
from .understand import storyboard_path

_log = logging.getLogger(__name__)


class AiCache(BaseModel):
    version: int = 1
    asset_id: str
    verdicts: dict[str, Verdict] = Field(default_factory=dict)
    trims: dict[str, Window] = Field(default_factory=dict)


def cache_path(asset_id: str) -> Path:
    return storyboard_path(asset_id).with_suffix(".valorant-ai.json")


def fingerprint(*parts) -> str:
    """A short digest of everything that shapes an answer: model, prompt,
    examples and flags."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def round_key(r: Round, fp: str = "") -> str:
    """The round's id and bounds, so a rebuilt storyboard that numbers its
    rounds differently can't pick up another round's answer, plus the
    fingerprint of the setup that produced it."""
    return f"{r.id}@{r.start_s:.2f}-{r.end_s:.2f}#{fp}"


def load_cache(asset_id: str) -> AiCache:
    path = cache_path(asset_id)
    if not path.is_file():
        return AiCache(asset_id=asset_id)
    try:
        return AiCache.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        _log.warning("unreadable AI cache for %s: %s", asset_id, exc)
        return AiCache(asset_id=asset_id)


def save_cache(cache: AiCache) -> None:
    path = cache_path(cache.asset_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(cache.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)
