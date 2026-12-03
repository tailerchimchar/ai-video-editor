"""`narration-transcribe <stem>`: the narration takes -> `narration/transcript.json`
(docs/specs/spec-every-stage-travels.md, T3 and D1).

The narration transcript is the words the owner recorded to publish, so it
travels with the narration stage. It is not the in-game mic transcript
(`transcripts` table), which stays on its machine.

Local faster-whisper only (word timestamps, VAD; GPU when WHISPER_DEVICE=cuda),
never a cloud backend. One record per whisper segment, words mapped from take
media seconds onto the timeline (`start_s + offset_s + (w - media_in_s)`);
words outside the take's trimmed window are dropped, muted takes are
skipped. Shape (what story-polish's `caption_words` reads):

    [{"take": id, "s": float, "e": float, "text": str, "words": [{"w", "s", "e"}]}]
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..config import settings
from .models import NarrationSession

# Steers whisper toward the words the owner actually says over a League video.
PROMPT = (
    "League of Legends narration. ADC, bot lane, jungle, gank, recall, wave, "
    "Grandmaster, Challenger, LP, Xayah, Kai'Sa, Yunara, Sett, Nami, Leona, "
    "Cho'Gath, Ezreal, Braum, Cull, Doran's, Sun Tzu."
)
_EPS = 1e-3


def transcribe_takes(
    session: NarrationSession,
    take_path: Callable[[str], Path],
    backend,
) -> list[dict]:
    """Every unmuted take, in timeline order, as transcript records."""
    out: list[dict] = []
    live = sorted((t for t in session.takes if not t.muted), key=lambda t: t.start_effective_s)
    for take in live:
        lo, hi = take.media_in_s, take.media_in_s + take.duration_s
        shift = take.start_effective_s - take.media_in_s
        segments = backend.transcribe_raw(str(take_path(take.media)), initial_prompt=PROMPT)
        for seg in segments:
            words = [
                {
                    "w": str(w["word"]).strip(),
                    "s": round(max(0.0, float(w["start"]) + shift), 3),
                    "e": round(max(0.0, min(float(w["end"]), hi) + shift), 3),
                }
                for w in seg.get("words") or []
                if str(w.get("word", "")).strip() and lo - _EPS <= float(w["start"]) < hi
            ]
            if not words:
                continue
            out.append(
                {
                    "take": take.id,
                    "s": words[0]["s"],
                    "e": words[-1]["e"],
                    "text": " ".join(w["w"] for w in words),
                    "words": words,
                }
            )
    return out


def _local_backend():
    from ..candidates.transcribe_backends import LocalWhisperBackend

    return LocalWhisperBackend()


def transcript_path(ws: Path, stem: str) -> Path:
    from ..story.finished import session_file

    return session_file(ws, stem).parent / "transcript.json"


def transcribe_stem(stem: str, *, backend=None) -> tuple[Path, int]:
    """Write `narration/transcript.json` for `stem`; returns (path, words).
    Raises FileNotFoundError without a session."""
    from ..story.finished import session_file

    ws = Path(settings.workspace_dir)
    session_json = session_file(ws, stem)
    if not session_json.is_file():
        raise FileNotFoundError(f"no narration session for {stem} at {session_json}")
    session = NarrationSession.model_validate_json(session_json.read_text(encoding="utf-8"))
    takes = session_json.parent / "takes"
    records = transcribe_takes(session, lambda media: takes / media, backend or _local_backend())
    dest = session_json.parent / "transcript.json"
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".transcript-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(records, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return dest, sum(len(r["words"]) for r in records)


def main(
    argv: list[str] | None = None,
    *,
    backend_factory: Callable = _local_backend,
    out: Callable[[str], None] = print,
) -> int:
    ap = argparse.ArgumentParser(
        prog="narration-transcribe",
        description="transcribe a video's narration takes into narration/transcript.json",
    )
    ap.add_argument("stem", help="a joined_<series> stem or a round name")
    args = ap.parse_args(argv)
    try:
        path, n = transcribe_stem(args.stem, backend=backend_factory())
    except (FileNotFoundError, ValueError, OSError) as e:
        out(str(e))
        return 1
    out(f"{path}: {n} word{'s' if n != 1 else ''}")
    return 0
