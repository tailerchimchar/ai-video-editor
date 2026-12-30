"""Parity steps: register the asset and transcribe the owner's mic track.

Both write only to a database and a workspace that were named explicitly, in
the environment (WORKSPACE_DIR, DATABASE_PATH) or as an explicit Storage passed
by the caller. The global settings defaults and .env values are never a fallback.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .understand import StoryboardError, _checked

_log = logging.getLogger(__name__)

FALLBACK_MODELS = ("small.en", "base.en", "small", "medium.en", "medium", "tiny.en", "base", "tiny")


@dataclass(frozen=True)
class Storage:
    workspace: Path
    database: Path


def resolve_storage(explicit: Storage | None = None) -> Storage:
    """The explicitly configured storage, or an error. Never creates anything."""
    if explicit is not None:
        ws, db = str(explicit.workspace), str(explicit.database)
    else:
        ws = os.environ.get("WORKSPACE_DIR", "")
        db = os.environ.get("DATABASE_PATH", "")
    missing = [
        name
        for name, value in (("WORKSPACE_DIR", ws), ("DATABASE_PATH", db))
        if not value.strip() or value in (".", ":memory:")
    ]
    if missing:
        raise StoryboardError(
            "Valorant parity pipeline needs an explicit "
            + " and ".join(missing)
            + "; refusing to fall back to a default database or workspace"
        )
    return Storage(Path(ws).expanduser().resolve(), Path(db).expanduser().resolve())


def _connect(target: Storage) -> sqlite3.Connection:
    conn = sqlite3.connect(target.database.as_uri() + "?mode=rw", uri=True, timeout=30)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def _transaction(target: Storage) -> Iterator[sqlite3.Connection]:
    with closing(_connect(target)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_db(target: Storage) -> None:
    """Create the project schema only in a brand-new database. An existing
    database is never altered: if it lacks the tables, stop."""
    target.workspace.mkdir(parents=True, exist_ok=True)
    if not target.database.exists():
        from ..database import _SCHEMA

        target.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(target.database)) as conn:
            for table in ("assets", "transcripts"):
                found = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", _SCHEMA, re.S)
                if found is None:
                    raise StoryboardError(f"project schema has no {table} table")
                conn.executescript(found.group(0))
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_transcripts_video ON transcripts(video_id)"
            )
    with closing(_connect(target)) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"assets", "transcripts"} <= names:
        raise StoryboardError(
            f"{target.database} has no assets and transcripts tables; refusing to change its schema"
        )


def stored_source(asset_id: str, storage: Storage | None = None) -> str | None:
    """Read-only lookup of the asset's recording in the explicit database."""
    target = resolve_storage(storage)
    if not target.database.is_file():
        return None
    uri = target.database.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        try:
            row = conn.execute("SELECT path FROM assets WHERE id = ?", (asset_id,)).fetchone()
        except sqlite3.Error:
            return None
    return row[0] if row else None


def register_asset(
    asset_id: str,
    video: str,
    *,
    storage: Storage | None = None,
    probe: Callable[[str], float] | None = None,
) -> str:
    """Add the recording as a Valorant asset if it is not there. Idempotent and
    additive: existing rows are left as they are. Returns the stored asset id."""
    target = resolve_storage(storage)
    _checked(asset_id)
    path = Path(video).expanduser().resolve()
    if not path.is_file():
        raise StoryboardError(f"no recording at {path}")
    if probe is None:
        from ..candidates.mic_track import _probe_duration as probe
    _ensure_db(target)
    duration = probe(str(path))
    with _transaction(target) as conn:
        by_id = conn.execute("SELECT id, path FROM assets WHERE id = ?", (asset_id,)).fetchone()
        rows = conn.execute("SELECT id, path FROM assets").fetchall()
        same = [r for r in rows if Path(r[1]).expanduser().resolve() == path]
        if by_id is not None:
            if Path(by_id[1]).expanduser().resolve() != path:
                raise StoryboardError(
                    f"asset {asset_id} is already registered with another recording"
                )
            return asset_id
        if same:
            raise StoryboardError(
                f"this recording is already registered as asset {same[0][0]}; use that id"
            )
        now = _now()
        conn.execute(
            "INSERT INTO assets (id, filename, path, game, created_at, indexed_at, "
            "source_origin, duration_seconds) VALUES (?, ?, ?, 'Valorant', ?, ?, 'imported', ?)",
            (asset_id, path.name, str(path), now, now, duration or None),
        )
    return asset_id


def owner_segments(asset_id: str, storage: Storage | None = None) -> list[dict]:
    """Only the owner's mic rows."""
    target = resolve_storage(storage)
    uri = target.database.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        rows = conn.execute(
            "SELECT start_seconds, end_seconds, text, words FROM transcripts "
            "WHERE video_id = ? AND speaker = 'owner' ORDER BY start_seconds",
            (asset_id,),
        ).fetchall()
    out = []
    for a, b, text, words in rows:
        try:
            parsed = json.loads(words) if words else []
        except ValueError:
            parsed = []
        out.append(
            {
                "start_seconds": a,
                "end_seconds": b,
                "text": text,
                "words": parsed if isinstance(parsed, list) else [],
                "speaker": "owner",
            }
        )
    return out


def _cached(name: str) -> str | None:
    if Path(name).is_dir():
        return name
    try:
        from faster_whisper.utils import download_model

        path = Path(download_model(name, local_files_only=True))
    except Exception:
        return None
    return str(path) if (path / "model.bin").is_file() else None


def choose_model() -> tuple[str, str]:
    """(model name, local path). VALORANT_PARITY_WHISPER_MODEL, else the repo's
    WHISPER_MODEL, else a model already in the local cache. Never downloads."""
    from ..config import settings

    wanted = settings.valorant_parity_whisper_model or settings.whisper_model
    found = _cached(wanted)
    if found:
        return wanted, found
    for name in FALLBACK_MODELS:
        if name == wanted:
            continue
        found = _cached(name)
        if found:
            _log.warning("whisper model %s is not cached; using cached %s", wanted, name)
            return name, found
    raise StoryboardError(
        f"whisper model {wanted} is not cached and no other cached model was found; "
        "download a faster-whisper model or set VALORANT_PARITY_WHISPER_MODEL"
    )


def local_transcribe(video: str, storage: Storage | None = None) -> list[dict]:
    """Local faster-whisper on the labelled mic track (track 3 by layout)."""
    from ..candidates.mic_track import probe_audio_streams
    from ..candidates.sentiment import score_sentiment
    from ..candidates.transcribe_backends import _extract_audio
    from ..config import settings
    from ..profiles import load_profile
    from .audio import pick_tracks

    layout = load_profile("valorant").audio
    streams = probe_audio_streams(video)
    tracks = pick_tracks(streams, layout) if layout else None
    if tracks is None:
        raise StoryboardError("cannot tell the owner mic track apart; not transcribing")
    _, path = choose_model()
    from faster_whisper import WhisperModel

    with nullcontext(
        tempfile.mkdtemp(prefix="parity_mic_", dir=resolve_storage(storage).workspace)
    ) as tmp:
        wav = Path(tmp) / "mic.wav"
        if not _extract_audio(video, wav, stream_index=tracks[1]):
            raise StoryboardError("could not extract the mic track")
        model = WhisperModel(
            path,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            local_files_only=True,
        )
        segments, _ = model.transcribe(str(wav), vad_filter=True, word_timestamps=True)
        out = []
        for s in segments:
            text = (s.text or "").strip()
            if not text:
                continue
            out.append(
                {
                    "start_seconds": round(float(s.start), 2),
                    "end_seconds": round(float(s.end), 2),
                    "text": text,
                    "sentiment_score": score_sentiment(text),
                    "words": [
                        {
                            "word": w.word.strip(),
                            "start": round(float(w.start), 3),
                            "end": round(float(w.end), 3),
                        }
                        for w in (s.words or [])
                        if w.word.strip()
                    ],
                }
            )
    return out


def ensure_transcript(
    asset_id: str,
    video: str,
    *,
    storage: Storage | None = None,
    transcribe: Callable[[str], list[dict]] | None = None,
) -> bool:
    """Transcribe and store the owner mic rows unless some exist. True when it
    transcribed. Transcript text is only written to the configured database."""
    target = resolve_storage(storage)

    def exists(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT 1 FROM transcripts WHERE video_id = ? AND speaker = 'owner' LIMIT 1",
            (asset_id,),
        ).fetchone()
        return row is not None

    with closing(_connect(target)) as conn:
        if exists(conn):
            return False
    rows = transcribe(video) if transcribe else local_transcribe(video, storage=target)
    with _transaction(target) as conn:
        if exists(conn):
            return False
        now = _now()
        conn.executemany(
            "INSERT INTO transcripts (id, video_id, start_seconds, end_seconds, text, "
            "sentiment_score, words, created_at, speaker) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'owner')",
            [
                (
                    str(uuid.uuid4()),
                    asset_id,
                    r["start_seconds"],
                    r["end_seconds"],
                    r["text"],
                    r.get("sentiment_score"),
                    json.dumps(r.get("words") or []),
                    now,
                )
                for r in rows
                if (r.get("text") or "").strip()
            ],
        )
    return True
