"""The narration export as a finished stage (spec-every-stage-travels T3, D4):
export with stems, transcribe the takes, push stage `narration`.

`export_and_publish` is the API's exporter (`routers/narration.get_exporter`).
Only the export itself can fail the job; the transcript and the upload are
best effort and say what went wrong in the log, so a network hiccup never
costs the owner his `narrated.mp4`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from ..config import settings
from .export import export_narration
from .models import TargetRef

_log = logging.getLogger(__name__)

# Target kinds whose key is a video stem with stages (round or joined stem).
STAGED_KINDS = frozenset({"story", "joined"})


def _transcribe(stem: str) -> str:
    from .transcribe import transcribe_stem

    path, n = transcribe_stem(stem)
    return f"{path.name}: {n} words"


def _publish(stem: str, stages: list[str]) -> str:
    from ..story.stages import auto_publish

    return auto_publish(stem, stages)


def after_export(
    ref: TargetRef,
    *,
    transcribe: Callable[[str], str] = _transcribe,
    publish: Callable[[str, list[str]], str] = _publish,
) -> list[str]:
    """Transcript, then the stage push. Returns one line per step."""
    if ref.kind not in STAGED_KINDS:
        return [f"{ref.kind}/{ref.key}: no stages for this kind, nothing published"]
    lines: list[str] = []
    if settings.narration_auto_transcribe:
        try:
            lines.append(transcribe(ref.key))
        except Exception as e:  # whisper missing, a bad take: the export still stands
            _log.warning("narration transcript for %s failed: %s", ref.key, e)
            lines.append(f"transcript failed: {e} (run narration-transcribe {ref.key})")
    lines.append(publish(ref.key, ["narration"]))
    for line in lines:
        _log.info("narration %s: %s", ref.key, line)
    return lines


def export_and_publish(ref: TargetRef, **kw) -> Path:
    out = export_narration(ref, stems=settings.narration_stems, **kw)
    after_export(ref)
    return out
