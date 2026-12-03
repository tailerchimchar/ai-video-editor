"""Every stage travels (docs/specs/spec-every-stage-travels.md, T1).

`video-push <stem>` uploads a video's stage outputs to the Supabase `videos`
bucket (`<stem>/<stage>/<name>`, one version per stage, replaced in place)
and records them in the **stage ledger**, `videos/<stem>.json` in the data
repo. `video-pull <stem>` runs `story-pull`, then downloads what the ledger
lists and this disk lacks, checking every sha256.

Only the allowlist travels: each stage names its files (`_FIXED`) or a
strict pattern (`_PATTERNS`); a name off the list is refused both ways, so
a tampered ledger cannot write outside the stage folders. Never here: the
in-game mic transcript, owner-recorded music, VLM prose, Riot match data,
`.env`, the narration cache. `story.json` stays with the data repo (its
asset id is swapped per machine by `story-push` / `story-pull`).

Producers publish their own stage when they finish (`auto_publish`,
`VIDEO_AUTO_PUBLISH`): story-join, the narration export, story-polish.
CLI and those hooks only; no route or MCP tool reaches this, and the bots
never see Supabase.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import socket
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import httpx
from botocore.exceptions import BotoCoreError, ClientError

from .. import storage
from ..config import settings
from .data_sync import DataRepo, SyncError, _dump, data_dir, rounds_of
from .finished import sha256_of, work_dir

__all__ = ["sha256_of"]

_log = logging.getLogger(__name__)

_JOINED_PREFIX = "joined_"
_ROUND_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z_\-]*")
_TAKE_RE = re.compile(r"takes/[0-9A-Za-z_\-]+\.(?:webm|mp4|ogg|wav)")
_HOOK_RE = re.compile(r"hook_\d{1,3}\.mp4")

# Fixed file names per stage kind (the stage's own name -> where it lives).
_NARRATION_FILES = (
    "session.json",
    "cues.json",  # the owner's cue markers on the page
    "transcript.json",
    "narrated.mp4",
    "stems/voice.m4a",
    "stems/game.m4a",
    "stems/cues.json",  # the SFX cue sheet the stems were mixed with
)
_POLISHED_FILES = ("polished.mp4", "ops.json")
STAGE_KINDS = ("rounds", "joined", "narration", "polished")


class StageError(SyncError):
    """A refusal; the message is the one line the CLI prints."""


# --- layout: the allowlist ----------------------------------------------------


def _is_joined(stem: str) -> bool:
    return stem.startswith(_JOINED_PREFIX)


def _check_stem(stem: str) -> None:
    if not _ROUND_RE.fullmatch(stem):
        raise ValueError(f"not a stem: {stem!r}")


def stage_names(ws: Path, stem: str) -> list[str]:
    """Every stage a video can have, in pipeline order."""
    _check_stem(stem)
    if _is_joined(stem):
        rounds, _ = rounds_of(stem)
        return [*(f"rounds/{r}" for r in rounds), "joined", "narration", "polished"]
    return [f"rounds/{stem}", "narration", "polished"]


def _check_stage(stage: str) -> str:
    """The stage's kind; ValueError for anything else."""
    if stage in ("joined", "narration", "polished"):
        return stage
    kind, _, rnd = stage.partition("/")
    if kind == "rounds" and _ROUND_RE.fullmatch(rnd):
        return kind
    raise ValueError(f"unknown stage {stage!r} (stages: {', '.join(STAGE_KINDS)})")


def local_path(ws: Path, stem: str, stage: str, name: str) -> Path:
    """Where a stage file lives on this machine. ValueError when the name is
    not on the stage's allowlist."""
    _check_stem(stem)
    kind = _check_stage(stage)
    nar = work_dir(ws, stem) / "narration"
    if kind == "rounds":
        if name == "story.mp4":
            return ws / "story" / stage.split("/", 1)[1] / "story.mp4"
    elif kind == "joined":
        if not _is_joined(stem):
            raise ValueError(f"{stem} is a round: it has no joined stage")
        if name == "joined.mp4":
            return ws / "story" / f"{stem}.mp4"
        if name == "outro.mp4" or _HOOK_RE.fullmatch(name):
            return work_dir(ws, stem) / name
    elif kind == "narration":
        if name in _NARRATION_FILES or _TAKE_RE.fullmatch(name):
            return nar / name
    elif kind == "polished" and name in _POLISHED_FILES:
        return nar / name
    raise ValueError(f"{stage}: {name!r} is not a file this stage publishes")


def _session_takes(session: Path) -> list[str]:
    """The take files the session uses; a deleted take's leftover file stays home."""
    try:
        data = json.loads(session.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    takes = data.get("takes") if isinstance(data, dict) else None
    return [str(t["media"]) for t in takes or [] if isinstance(t, dict) and t.get("media")]


def local_files(ws: Path, stem: str, stage: str) -> dict[str, Path]:
    """The stage's files that exist on this machine (name -> path), allowlist only."""
    kind = _check_stage(stage)
    names: list[str] = []
    if kind == "rounds":
        names = ["story.mp4"]
    elif kind == "joined":
        parts = work_dir(ws, stem)
        names = ["joined.mp4", "outro.mp4"]
        if parts.is_dir():
            names += sorted(p.name for p in parts.iterdir() if _HOOK_RE.fullmatch(p.name))
    elif kind == "narration":
        nar = work_dir(ws, stem) / "narration"
        names = [*_NARRATION_FILES, *(f"takes/{m}" for m in _session_takes(nar / "session.json"))]
    elif kind == "polished":
        names = list(_POLISHED_FILES)
    out: dict[str, Path] = {}
    for name in names:
        try:
            path = local_path(ws, stem, stage, name)
        except ValueError:
            continue  # a take name the allowlist does not accept stays home
        if path.is_file():
            out[name] = path
    return out


def ledger_path(repo_dir: Path, stem: str) -> Path:
    return Path(repo_dir) / "videos" / f"{stem}.json"


def read_ledger(repo_dir: Path, stem: str) -> dict:
    path = ledger_path(repo_dir, stem)
    if not path.is_file():
        return {"stem": stem, "stages": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise StageError(f"{path.name}: not JSON ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("stages"), dict):
        raise StageError(f"{path.name}: not a stage ledger")
    return data


def object_key(stem: str, stage: str, name: str) -> str:
    return f"{stem}/{stage}/{name}"


def _mb(n: int) -> str:
    return f"{n / 2**20:.1f} MB"


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- push ---------------------------------------------------------------------


def _selected(ws: Path, stem: str, wanted: list[str] | None) -> list[str]:
    if wanted and not any(s.startswith("rounds/") for s in wanted):
        # no rounds asked for: the join map is not needed
        _check_stem(stem)
        every = (
            ["joined", "narration", "polished"] if _is_joined(stem) else ["narration", "polished"]
        )
    else:
        every = stage_names(ws, stem)
    if not wanted:
        return every
    for s in wanted:
        _check_stage(s)
        if s not in every:
            raise StageError(f"{stem} has no stage {s} (stages: {', '.join(every)})")
    return [s for s in every if s in wanted]


def push(
    stem: str,
    *,
    s3,
    repo: DataRepo,
    stages: list[str] | None = None,
    dry_run: bool = False,
    prune: bool = False,
    out: Callable[[str], None] = print,
    hostname: str | None = None,
    now: Callable[[], str] = _utcnow,
) -> int:
    """Upload the stages' files and write the ledger. A stage whose ledger
    lists a file this machine lacks is pruned only when this machine built
    the stage last (or `prune`); otherwise refused, so a machine that never
    pulled cannot wipe the other's takes."""
    ws = Path(settings.workspace_dir)
    host = hostname or socket.gethostname()
    bucket = settings.storage_videos_bucket
    try:
        repo.ensure_clean()
        if dry_run:
            repo.fetch()
        else:
            repo.pull_ff()
        chosen = _selected(ws, stem, stages)
        ledger = read_ledger(data_dir(), stem)
        plans = []  # (stage, files{name: (path, size, sha)}, uploads[name], removals[name])
        upload_bytes = 0
        for stage in chosen:
            files = local_files(ws, stem, stage)
            prev = ledger["stages"].get(stage) or {}
            prev_files: dict = prev.get("files") or {}
            if not files:
                if prev_files:
                    out(f"{stage}: nothing here, kept the published copy")
                continue
            missing = sorted(set(prev_files) - set(files))
            if missing and not (prune or prev.get("machine") == host):
                raise StageError(
                    f"{stage}: this machine lacks {', '.join(missing)} "
                    f"(built on {prev.get('machine')}): video-pull first, or --prune to drop them"
                )
            entries = {}
            uploads = []
            for name, path in files.items():
                size = path.stat().st_size
                digest = sha256_of(path)
                entries[name] = (path, size, digest)
                key = object_key(stem, stage, name)
                if dry_run:
                    up = (prev_files.get(name) or {}).get("sha256") != digest
                else:
                    # the object's own sha: also right when an earlier run
                    # uploaded it and died before writing the ledger
                    up = storage.remote_sha256(s3, bucket, key) != digest
                if up:
                    uploads.append(name)
                    upload_bytes += size
            plans.append((stage, entries, uploads, missing, prev))

        if dry_run:
            for stage, entries, uploads, missing, _ in plans:
                for name in uploads:
                    size = entries[name][1]
                    out(f"upload {bucket}/{object_key(stem, stage, name)}  {_mb(size)}")
                for name in missing:
                    out(f"remove {bucket}/{object_key(stem, stage, name)}")
                if not uploads and not missing:
                    out(f"{stage}: unchanged")
            out(f"write {ledger_path(data_dir(), stem).relative_to(data_dir()).as_posix()}")
            return 0

        if upload_bytes:
            storage.ensure_bucket(s3, bucket)
            after = storage.projected_total(storage.stored_bytes(s3), 0, upload_bytes)
            if storage.over_budget(after, settings.storage_max_total_gb):
                raise StageError(
                    f"would exceed the {settings.storage_max_total_gb:g} GB cloud budget "
                    f"({after / 1024**3:.1f} GB after upload); remove something first"
                )
        changed = False
        for stage, entries, uploads, missing, prev in plans:
            for name in uploads:
                path, size, digest = entries[name]
                key = object_key(stem, stage, name)
                storage.upload_file(s3, bucket, key, path, sha256=digest)
                out(f"uploaded {bucket}/{key}  {_mb(size)}")
            for name in missing:
                key = object_key(stem, stage, name)
                storage.delete_object(s3, bucket, key)
                out(f"removed {bucket}/{key} (gone from {stage})")
            if not uploads and not missing and prev:
                out(f"{stage}: unchanged")
                continue
            changed = True
            ledger["stages"][stage] = {
                "built_at": now(),
                "machine": host,
                "drive_id": prev.get("drive_id"),
                "files": {
                    name: {"key": object_key(stem, stage, name), "bytes": size, "sha256": digest}
                    for name, (_, size, digest) in sorted(entries.items())
                },
            }
        path = ledger_path(data_dir(), stem)
        if not changed and path.is_file():
            out("ledger unchanged")
            return 0
        ledger["stem"] = stem
        ledger["stages"] = {s: ledger["stages"][s] for s in _order(ws, stem, ledger["stages"])}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_dump(ledger) + "\n", encoding="utf-8")
        out(f"wrote {path.relative_to(data_dir()).as_posix()}")
        h = repo.commit_push([path], f"video-push {stem} ({', '.join(chosen)}) from {host}")
        out(f"pushed {h}" if h else "nothing to push")
    except (SyncError, ValueError, OSError, ClientError, BotoCoreError, httpx.HTTPError) as e:
        out(str(e))
        return 1
    return 0


def _order(ws: Path, stem: str, have: dict) -> list[str]:
    try:
        every = stage_names(ws, stem)
    except (SyncError, ValueError):
        every = []
    return [s for s in every if s in have] + sorted(s for s in have if s not in every)


# --- pull ---------------------------------------------------------------------


def _story_pull(stem: str) -> None:
    """The data repo half (story JSON, join map, session): `story-pull`. A
    machine without the VOD in its library still gets the video stages."""
    from .data_sync import apply, pull_plan

    apply(pull_plan(stem))


def pull(
    stem: str,
    *,
    s3,
    repo: DataRepo,
    stages: list[str] | None = None,
    replace: bool = False,
    dry_run: bool = False,
    out: Callable[[str], None] = print,
    story_pull: Callable[[str], None] | None = _story_pull,
) -> int:
    ws = Path(settings.workspace_dir)
    bucket = settings.storage_videos_bucket
    try:
        repo.ensure_clean()
        if dry_run:
            repo.fetch()
        else:
            repo.pull_ff()
            if story_pull is not None:
                try:
                    story_pull(stem)
                except SyncError as e:
                    out(f"story-pull skipped: {e}")
        if not ledger_path(data_dir(), stem).is_file():
            raise StageError(
                f"no stage ledger for {stem}: video-push it on the machine that has it"
            )
        ledger = read_ledger(data_dir(), stem)
        wanted = set(stages or ())
        for s in wanted:
            _check_stage(s)
        got = 0
        for stage, block in ledger["stages"].items():
            if wanted and stage not in wanted:
                continue
            for name, entry in (block.get("files") or {}).items():
                dest = local_path(ws, stem, stage, name)
                key = object_key(stem, stage, name)
                if entry.get("key") != key:
                    raise StageError(f"{stage}/{name}: ledger key {entry.get('key')!r} != {key}")
                want = str(entry.get("sha256") or "")
                if dest.is_file():
                    if sha256_of(dest) == want:
                        continue
                    if not replace:
                        out(
                            f"kept {stage}/{name}: differs from the ledger (--replace to overwrite)"
                        )
                        continue
                if dry_run:
                    out(f"download {bucket}/{key}  {_mb(int(entry.get('bytes') or 0))}")
                    continue
                tmp = dest.with_name(dest.name + ".pull")
                storage.download_file(s3, bucket, key, tmp)
                if sha256_of(tmp) != want:
                    tmp.unlink(missing_ok=True)
                    raise StageError(f"{key}: sha256 does not match the ledger; nothing replaced")
                tmp.replace(dest)
                got += 1
                out(f"pulled {stage}/{name}  {_mb(dest.stat().st_size)}")
        if not dry_run:
            out(f"{got} file(s) pulled" if got else "everything already here")
    except (SyncError, ValueError, OSError, ClientError, BotoCoreError, httpx.HTTPError) as e:
        out(str(e))
        return 1
    return 0


# --- auto-publish ---------------------------------------------------------------


def _push_real(stem: str, *, stages: list[str], out: Callable[[str], None]) -> int:
    return push(stem, s3=storage.client(), repo=DataRepo(data_dir()), stages=stages, out=out)


def auto_publish(
    stem: str,
    stages: list[str],
    *,
    push_fn: Callable[..., int] = _push_real,
) -> str:
    """A producer's last step: push its stage(s). Never raises: a stage that
    fails to publish leaves the producer's output in place and says why."""
    if not settings.video_auto_publish:
        return "auto-publish is off (VIDEO_AUTO_PUBLISH=0): run video-push yourself"
    lines: list[str] = []
    try:
        rc = push_fn(stem, stages=stages, out=lines.append)
    except Exception as e:  # never fail the render over the upload
        _log.warning("auto-publish %s %s failed: %s", stem, stages, e)
        return f"auto-publish failed: {e} (run video-push {stem} later)"
    if rc != 0:
        _log.warning("auto-publish %s %s: %s", stem, stages, lines[-1:] or "failed")
        lines.append(f"auto-publish failed: run video-push {stem} later")
    return "\n".join(lines)


def publish_join(stem: str, **kw) -> str:
    """story-join's last step: its rounds and the joined stage (unchanged
    files are skipped by sha, so only what the join re-rendered goes up)."""
    if not _is_joined(stem):
        return f"{stem}: not a joined_ stem, nothing published"
    try:
        chosen = [s for s in stage_names(Path(settings.workspace_dir), stem)
                  if s == "joined" or s.startswith("rounds/")]  # fmt: skip
    except (SyncError, ValueError) as e:
        return f"auto-publish failed: {e}"
    return auto_publish(stem, chosen, **kw)


def publish_polish(stem: str, **kw) -> str:
    """story-polish's last step: stage `polished` (polished.mp4 + ops.json)."""
    return auto_publish(stem, ["polished"], **kw)


# --- CLI ------------------------------------------------------------------------


def _parser(prog: str, pushing: bool) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=(
            "upload a video's stages to Supabase and record them in the data repo"
            if pushing
            else "story-pull, then download the stages the ledger lists and this disk lacks"
        ),
    )
    ap.add_argument("stem", help="a joined_<series> stem or a round name")
    ap.add_argument(
        "--stage",
        action="append",
        dest="stages",
        metavar="S",
        help="only this stage (rounds/<round>, joined, narration, polished); repeatable",
    )
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    if pushing:
        ap.add_argument(
            "--prune",
            action="store_true",
            help="drop published files this machine lacks, even if another machine built them",
        )
    else:
        ap.add_argument("--replace", action="store_true", help="overwrite local files that differ")
    return ap


def main_push(
    argv: list[str] | None = None,
    *,
    s3_factory: Callable = storage.client,
    repo_factory: Callable = DataRepo,
    out: Callable[[str], None] = print,
) -> int:
    args = _parser("video-push", True).parse_args(argv)
    try:
        s3 = s3_factory()
    except RuntimeError as e:
        out(str(e))
        return 1
    return push(
        args.stem,
        s3=s3,
        repo=repo_factory(data_dir()),
        stages=args.stages,
        dry_run=args.dry_run,
        prune=args.prune,
        out=out,
    )


def main_pull(
    argv: list[str] | None = None,
    *,
    s3_factory: Callable = storage.client,
    repo_factory: Callable = DataRepo,
    out: Callable[[str], None] = print,
) -> int:
    args = _parser("video-pull", False).parse_args(argv)
    try:
        s3 = s3_factory()
    except RuntimeError as e:
        out(str(e))
        return 1
    return pull(
        args.stem,
        s3=s3,
        repo=repo_factory(data_dir()),
        stages=args.stages,
        replace=args.replace,
        dry_run=args.dry_run,
        out=out,
    )
