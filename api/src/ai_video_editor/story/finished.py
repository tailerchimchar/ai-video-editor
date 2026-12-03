"""The finished-video archive (spec-finished-archive): `finished-publish`
copies a narrated export into the private Supabase `finished` bucket, one
folder per video, and writes a manifest into the data repo next to the
narration session; `finished-list` reads the manifests back.

CLI only, like `story-push`: no route, no MCP tool, so neither the API's
callers nor the bots can reach the archive. Nothing here deletes: an older
Drive copy is listed, the owner decides.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import httpx
from botocore.exceptions import ClientError

from .. import storage
from ..config import settings
from ..grokbot.drive import DriveError, OwnerRecsMusicError
from .data_sync import (
    Copy,
    DataRepo,
    SyncError,
    _dump,
    apply,
    asset_row,
    data_dir,
    recording_stem,
    rounds_of,
    session_path,
)
from .join_map import JoinMap

DRIVE_SUBFOLDER = "renders/story-join"
_JOINED_PREFIX = "joined_"


# --- paths and pure helpers --------------------------------------------------


def export_path(ws: Path, stem: str) -> Path:
    """Where the narrated export of `stem` lives: a joined video's work folder
    or a single round's."""
    return _work_dir(ws, stem) / "narration" / "narrated.mp4"


def polished_path(ws: Path, stem: str) -> Path:
    """The `story-polish` output next to the narrated export."""
    return _work_dir(ws, stem) / "narration" / "polished.mp4"


def session_file(ws: Path, stem: str) -> Path:
    if stem.startswith(_JOINED_PREFIX):
        return session_path(ws, stem)
    return _work_dir(ws, stem) / "narration" / "session.json"


def work_dir(ws: Path, stem: str) -> Path:
    """A joined video's work folder or a single round's."""
    if stem.startswith(_JOINED_PREFIX):
        return ws / "story" / "_joined" / stem
    return ws / "story" / stem


_work_dir = work_dir


def check_fresh(export: Path, session: Path) -> None:
    """The archive must hold what the owner last heard."""
    if session.is_file() and export.stat().st_mtime < session.stat().st_mtime:
        raise SyncError("narrated.mp4 is older than the session: export first")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(
    stem: str,
    *,
    size_bytes: int,
    duration_s: float | None,
    rounds: list[str],
    recordings: list[str],
    sha256: str,
    supabase_key: str,
    drive: dict | None,
    sfx: str,
    narration: str | None,
    published_at: str,
    title: str | None = None,
    youtube_url: str | None = None,
    source: str = "narrated",
) -> dict:
    return {
        "stem": stem,
        "source": source,
        "kind": "joined" if stem.startswith(_JOINED_PREFIX) else "round",
        "title": title,
        "published_at": published_at,
        "duration_s": duration_s,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "rounds": rounds,
        "recordings": recordings,
        "supabase": {"bucket": settings.storage_finished_bucket, "key": supabase_key},
        "drive": drive,
        "youtube_url": youtube_url,
        "narration": narration,
        "sfx": sfx,
    }


def _games(ws: Path, stem: str) -> tuple[list[str], list[str], float | None, str]:
    """(rounds, recording stems, duration, sfx mode) of a joined stem or a round."""
    rounds, joined = rounds_of(stem)
    recordings = []
    for rnd in rounds:
        story = ws / "story" / rnd / "story.json"
        if not story.is_file():
            raise SyncError(f"no story.json for round {rnd}")
        asset_id = json.loads(story.read_text(encoding="utf-8")).get("asset_id", "")
        recordings.append(recording_stem(asset_row(asset_id)["path"]))
    duration: float | None = None
    sfx = "baked"
    if joined is not None:
        jm = JoinMap.model_validate_json(
            (ws / "story" / f"{joined}.join.json").read_text(encoding="utf-8")
        )
        duration, sfx = jm.duration_s, jm.options.sfx
    else:
        data = json.loads((ws / "story" / stem / "story.json").read_text(encoding="utf-8"))
        duration = data.get("total_s")
    return rounds, recordings, duration, sfx


def _mb(n: int) -> str:
    return f"{n / 2**20:.0f} MB"


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- publish -------------------------------------------------------------


def publish(
    stem: str,
    *,
    s3,
    repo: DataRepo,
    uploader=None,
    dry_run: bool = False,
    replace: bool = False,
    drive: bool = False,
    drive_id: str | None = None,
    title: str | None = None,
    youtube: str | None = None,
    polished: bool = False,
    confirm: Callable[[str], bool] = lambda q: False,
    out: Callable[[str], None] = print,
    hostname: str | None = None,
    now: Callable[[], str] = _utcnow,
) -> int:
    """`polished=True` archives `narration/polished.mp4` (the `story-polish`
    output) instead of the plain narrated export; the manifest says which."""
    ws = Path(settings.workspace_dir)
    repo_dir = data_dir()
    try:
        repo.ensure_clean()
        if dry_run:
            repo.fetch()
        else:
            repo.pull_ff()
        export = polished_path(ws, stem) if polished else export_path(ws, stem)
        if not export.is_file():
            if polished:
                raise SyncError(f"no polished.mp4 for {stem}: run story-polish first")
            raise SyncError(f"no narrated export for {stem}: export first")
        source = "polished" if polished else "narrated"
        session = session_file(ws, stem)
        rounds, recordings, duration, sfx = _games(ws, stem)

        bucket = settings.storage_finished_bucket
        key = storage.finished_key(stem, f"{stem}.mp4")
        meta_key = storage.finished_meta_key(stem)
        size = export.stat().st_size
        digest = sha256_of(export)
        man_path = repo_dir / "finished" / f"{stem}.json"
        existing = storage.remote_size(s3, bucket, key)
        # The repo manifest, or the remote sidecar when an earlier run died
        # after the upload: either one proves these bytes are already up.
        previous = _read_manifest(man_path)
        if previous is None and existing is not None:
            previous = storage.get_json(s3, bucket, meta_key)
        archived = (
            previous is not None and previous.get("sha256") == digest and existing is not None
        )
        if archived:
            out(f"finished/{key} already archived ({_mb(size)}): manifest only")
        else:
            check_fresh(export, session)
            if existing is not None and not replace:
                stamp = (previous or {}).get("published_at", "unknown date")
                if dry_run:
                    out(f"would ask: finished/{stem} exists ({_mb(existing)}, {stamp}): replace?")
                elif not confirm(f"finished/{stem} exists ({_mb(existing)}, {stamp}): replace?"):
                    out("kept the existing copy")
                    return 1
            if not dry_run:
                storage.ensure_bucket(s3, bucket)
            after = storage.projected_total(storage.stored_bytes(s3), existing or 0, size)
            if storage.over_budget(after, settings.storage_max_total_gb):
                raise SyncError(
                    f"would exceed the {settings.storage_max_total_gb:g} GB cloud budget "
                    f"({after / 1024**3:.1f} GB after upload); remove something first"
                )

        drive_block = (previous or {}).get("drive")
        drive_upload = False
        if drive_id:
            drive_block = {"file_id": drive_id, "path": None}
        elif drive:
            if uploader is None:
                raise SyncError("Drive is not configured: set the GROKBOT_DRIVE_* keys in .env")
            if archived and (drive_block or {}).get("file_id") and not replace:
                out(f"Drive copy already recorded: {drive_block['file_id']} (--replace to redo)")
            else:
                drive_upload = True

        copies = [Copy(export, man_path, "")]  # text filled below, once the Drive id is known
        narration_rel: str | None = None
        if session.is_file():
            narration_rel = f"joined/{stem}.session.json"
            copies.append(Copy(session, repo_dir / "joined" / f"{stem}.session.json"))

        def build(drive_now: dict | None) -> dict:
            return manifest(
                stem,
                size_bytes=size,
                duration_s=duration,
                rounds=rounds,
                recordings=recordings,
                sha256=digest,
                supabase_key=key,
                drive=drive_now,
                sfx=sfx,
                narration=narration_rel,
                published_at=(previous or {}).get("published_at") if archived else now(),
                title=title if title is not None else (previous or {}).get("title"),
                youtube_url=youtube if youtube is not None else (previous or {}).get("youtube_url"),
                source=source,
            )

        if dry_run:
            if not archived:
                out(f"upload finished/{key}  {size} B")
                out(f"upload finished/{meta_key}")
            if drive_upload:
                out(f"upload drive {DRIVE_SUBFOLDER}/{stem}.narrated.mp4  {size} B")
            for c in copies:
                out(f"write {c.dst.relative_to(repo_dir).as_posix()}")
            return 0

        if not archived:
            storage.upload_file(s3, bucket, key, export)
            out(f"uploaded finished/{key}  {size} B")
            # the sidecar goes up at once: a later failure must not cost a re-upload
            storage.put_json(s3, bucket, meta_key, build(drive_block))
        if drive_upload:
            file_id = uploader.upload(
                export, name=f"{stem}.narrated.mp4", subfolder=DRIVE_SUBFOLDER
            )
            drive_block = {"file_id": file_id, "path": f"{DRIVE_SUBFOLDER}/{stem}.narrated.mp4"}
            out(f"uploaded drive {drive_block['path']}  {size} B")
            for f in uploader.list_files(subfolder=DRIVE_SUBFOLDER, prefix=stem):
                if f["id"] != file_id:
                    note = f"{f['name']}  {_mb(f['size'])}  {f['id']}"
                    out(f"older copy on Drive, not deleted: {note}")

        man = build(drive_block)
        copies[0] = Copy(export, man_path, _dump(man))
        if archived or drive_upload:
            storage.put_json(s3, bucket, meta_key, man)
        apply(copies)
        for c in copies:
            out(f"wrote {c.dst.relative_to(repo_dir).as_posix()}")
        host = hostname or socket.gethostname()
        h = repo.commit_push([c.dst for c in copies], f"publish {stem} from {host}")
        out(f"pushed {h}" if h else "nothing to push")
    except (SyncError, DriveError, OwnerRecsMusicError, OSError, ClientError, httpx.HTTPError) as e:
        out(str(e))
        return 1
    return 0


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# --- list ----------------------------------------------------------------


def list_finished(repo_dir: Path) -> list[str]:
    """One line per manifest: date, stem, the games (champion K/D/A from the
    recordings' match.json), length, size, YouTube link or `unpublished`."""
    lines = []
    for path in sorted((repo_dir / "finished").glob("*.json")):
        man = _read_manifest(path)
        if not man:
            continue
        games = []
        for rec in man.get("recordings", []):
            summary = _read_manifest(repo_dir / "assets" / rec / "match.json") or {}
            if summary.get("champion"):
                kda = f"{summary.get('kills')}/{summary.get('deaths')}/{summary.get('assists')}"
                games.append(f"{summary['champion']} {kda}")
            else:
                games.append(rec)
        mins = f"{(man.get('duration_s') or 0) / 60:.0f} min"
        size = _mb(int(man.get("size_bytes") or 0))
        link = man.get("youtube_url") or "unpublished"
        date = str(man.get("published_at") or "")[:10]
        lines.append(f"{date}  {man['stem']}  {', '.join(games)}  {mins}  {size}  {link}")
    return lines


# --- CLI -----------------------------------------------------------------


def _ask(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() == "y"


def main_publish(
    argv: list[str] | None = None,
    *,
    s3_factory: Callable = storage.client,
    repo_factory: Callable = DataRepo,
    uploader_factory: Callable | None = None,
    confirm: Callable[[str], bool] = _ask,
    out: Callable[[str], None] = print,
) -> int:
    ap = argparse.ArgumentParser(
        prog="finished-publish",
        description="archive a narrated export to Supabase and record it in the data repo",
    )
    ap.add_argument("stem", help="a joined_<series> stem or a round name")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    ap.add_argument("--replace", action="store_true", help="replace an existing copy, no question")
    ap.add_argument("--drive", action="store_true", help="also upload a copy for the bots")
    ap.add_argument("--drive-id", help="record an existing Drive file id instead of uploading")
    ap.add_argument("--title", help="the video's title (manifest only)")
    ap.add_argument("--youtube", help="the posted video's URL (manifest only)")
    ap.add_argument(
        "--polished",
        action="store_true",
        help="archive narration/polished.mp4 (story-polish output)",
    )
    args = ap.parse_args(argv)
    if uploader_factory is None:
        from ..grokbot.drive import uploader_from_settings

        uploader_factory = uploader_from_settings
    try:
        s3 = s3_factory()
    except RuntimeError as e:
        out(str(e))
        return 1
    return publish(
        args.stem,
        s3=s3,
        repo=repo_factory(data_dir()),
        uploader=uploader_factory() if args.drive else None,
        dry_run=args.dry_run,
        replace=args.replace,
        drive=args.drive,
        drive_id=args.drive_id,
        title=args.title,
        youtube=args.youtube,
        polished=args.polished,
        confirm=confirm,
        out=out,
    )


def main_list(argv: list[str] | None = None, *, out: Callable[[str], None] = print) -> int:
    ap = argparse.ArgumentParser(prog="finished-list", description="the finished-video catalog")
    ap.parse_args(argv)
    lines = list_finished(data_dir())
    for line in lines:
        out(line)
    if not lines:
        out("no finished videos in the data repo")
    return 0
