"""Story data sync: publish a game's story JSON to a private git repo and
fetch it on the other machine.

There is deliberately no API route: sync is a CLI the owner runs (`story-push`,
`story-pull`), so no HTTP caller can move data between machines.

Pure planning (`push_plan` / `pull_plan` return `Copy` lists, `apply` writes
them) plus a small git wrapper. Only the allowlist ever travels; asset ids
never appear in the repo (they are swapped for the recording stem, the asset
path's basename without its extension, which both machines share).
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sqlite3
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from . import catalog
from .join_map import JoinMap

# Repo-relative patterns; nothing else is ever added to a commit.
ALLOWLIST: tuple[str, ...] = (
    "rounds/<round>/story.json",
    "rounds/<round>/requests.json",
    "rounds/<round>/digest.json",  # catalog (spec-finished-archive F4)
    "assets/<stem>/plays.json",
    "assets/<stem>/mic.json",
    "assets/<stem>/early_confirm.json",
    "assets/<stem>/offset.json",
    "assets/<stem>/match.json",  # catalog: Riot summary, no identities (F6)
    "assets/<stem>/highlights.json",  # catalog: highlight clips cut from it
    "pool/<month>.json",  # catalog: month pool index, recording stems
    "joined/<stem>.join.json",
    "joined/<stem>.chapters.txt",
    "joined/<stem>.edits.json",
    "joined/<stem>.session.json",  # narration session, no take audio (F3)
    "finished/<stem>.json",  # manifest written by finished-publish (F2)
    "videos/<stem>.json",  # stage ledger written by video-push (spec-every-stage-travels)
)

_JOINED_PREFIX = "joined_"
_JOINED_SUFFIXES = (".join.json", ".chapters.txt", ".edits.json")


class SyncError(Exception):
    """A refusal; the message is the one line the CLI prints."""


def data_dir() -> Path:
    if settings.data_dir is not None:
        return Path(settings.data_dir)
    return Path(__file__).resolve().parents[4].parent / "ai-video-editor-data"


def _basename(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def recording_stem(path: str) -> str:
    name = _basename(path)
    return name.rsplit(".", 1)[0] if "." in name else name


def _library_rows(sql: str, params: tuple = ()) -> list[tuple]:
    """Read-only query on the library; never creates a database file."""
    path = Path(settings.database_path)
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as err:
        raise SyncError(f"cannot read the library at {path}: {err}") from err


def asset_row(asset_id: str) -> dict:
    """`{id, path, filename, duration_seconds}` of a library asset."""
    rows = _library_rows("SELECT path, duration_seconds FROM assets WHERE id = ?", (asset_id,))
    if not rows:
        raise SyncError(f"asset {asset_id} is not in this machine's library")
    path, duration = rows[0]
    return {
        "id": asset_id,
        "path": path,
        "filename": _basename(path),
        "duration_seconds": duration,
    }


def asset_stem(asset_id: str) -> str:
    return recording_stem(asset_row(asset_id)["path"])


def _stems_in_library() -> dict[str, str]:
    """asset id -> recording stem for every asset this machine knows."""
    return {i: recording_stem(p) for i, p in _library_rows("SELECT id, path FROM assets")}


def session_path(ws: Path, stem: str) -> Path:
    """Where the narration session of a joined video lives on this machine."""
    return ws / "story" / "_joined" / stem / "narration" / "session.json"


def local_asset_id(stem: str) -> str:
    rows = _library_rows("SELECT id, path FROM assets")
    hits = [(i, p) for i, p in rows if recording_stem(p) == stem]
    if not hits:
        raise SyncError(
            f"recording {stem} is not in this machine's library: "
            "scan the Outplayed folder or pull the VOD from Supabase first"
        )
    present = [h for h in hits if Path(h[1]).exists()]
    if len(present) == 1:  # a row whose file is gone does not count
        return present[0][0]
    hits = present or hits
    if len(hits) > 1:
        paths = ", ".join(p for _, p in hits)
        raise SyncError(f"recording {stem} matches {len(hits)} assets: {paths}")
    return hits[0][0]


@dataclass(frozen=True)
class Copy:
    src: Path
    dst: Path
    text: str | None = None  # set: write this text instead of copying src
    remove: bool = False  # set: delete dst (an applied edits file leaving the repo)


def _same_text(a: str, b: str) -> bool:
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return a == b


def _same(c: Copy) -> bool:
    """True when dst already holds what the copy would write."""
    if c.remove or not c.dst.is_file():
        return False
    if c.text is not None:
        return _same_text(c.dst.read_text(encoding="utf-8"), c.text)
    return c.dst.read_bytes() == c.src.read_bytes()


def _workspace() -> Path:
    return Path(settings.workspace_dir)


def _is_joined(target: str) -> bool:
    return target.startswith(_JOINED_PREFIX)


def _rounds_from_map(map_path: Path) -> list[str]:
    if not map_path.is_file():
        raise SyncError(f"no join map at {map_path}")
    jm = JoinMap.model_validate_json(map_path.read_text(encoding="utf-8"))
    return [g.round for g in jm.games]


def rounds_of(target: str, *, repo: Path | None = None) -> tuple[list[str], str | None]:
    """A joined stem -> (its rounds, the stem); a round name -> ([round], None).

    The map is read from the workspace, or from the data repo when `repo` is given.
    """
    if not _is_joined(target):
        return [target], None
    if repo is None:
        map_path = _workspace() / "story" / f"{target}.join.json"
    else:
        map_path = repo / "joined" / f"{target}.join.json"
    return _rounds_from_map(map_path), target


def _with_asset_id(text: str, asset_id: str) -> str:
    data = json.loads(text)
    data["asset_id"] = asset_id
    return json.dumps(data, indent=2)


OFFSET_SYNCED_NOTE = "synced from the data repo (story-pull)"


def offset_of(meta: Path) -> dict | None:
    """The recording's game-clock offset from its Riot cache `meta.json`:
    `{offset_s, offset_source}` and nothing else (no puuid, no match id).
    None without a cache or an offset."""
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("offset_s") is None:
        return None
    return {"offset_s": float(data["offset_s"]), "offset_source": data.get("offset_source")}


def _with_offset(meta: Path, offset_src: Path) -> str:
    """This machine's `meta.json` with the repo's offset in it. The offset
    belongs to the recording, not the machine: a render on either machine
    must place Riot events on the same seconds (the global
    RIOT_OFFSET_OVERRIDE_SECONDS once put -17 on three recordings that the
    laptop had calibrated at -10.9, 39.2 and 8.2; owner 2026-11-29)."""
    data = json.loads(meta.read_text(encoding="utf-8"))
    offset = json.loads(offset_src.read_text(encoding="utf-8"))
    data["offset_s"] = float(offset["offset_s"])
    data["offset_source"] = offset.get("offset_source")
    data["offset_note"] = OFFSET_SYNCED_NOTE
    return json.dumps(data, indent=2)


def _dump(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def _catalog_copies(
    ws: Path, repo: Path, rnd: str, asset: dict, rec: str, notes: list[str]
) -> list[Copy]:
    """The per-game catalog files that can be built here (spec-finished-archive
    F4); what cannot be built is named in `notes`, never a refusal: the story
    sync goes on without it."""
    out: list[Copy] = []
    digest = ws / "panel" / rnd / "digest.json"
    digest_rel = f"rounds/{rnd}/digest.json"
    if not digest.is_file():
        notes.append(f"skipped {digest_rel}: no digest")
    else:
        try:
            kept = catalog.digest_catalog(json.loads(digest.read_text(encoding="utf-8")))
        except ValueError as err:
            kept, found = None, [f"not JSON ({err})"]
        else:
            found = catalog.digest_ok(kept)
        if found:
            notes.append(f"skipped {digest_rel}: may hold speech at {', '.join(found)}")
        else:
            out.append(Copy(digest, repo / "rounds" / rnd / "digest.json", _dump(kept)))
    riot_dir = ws / "riot" / asset["id"]
    summary = catalog.match_summary(riot_dir, asset)
    if summary is None:
        notes.append(f"skipped assets/{rec}/match.json: no Riot cache")
    else:
        out.append(
            Copy(riot_dir / "match.json", repo / "assets" / rec / "match.json", _dump(summary))
        )
    index = catalog.find_highlights_index(ws, asset["filename"])
    if index is None:
        notes.append(f"skipped assets/{rec}/highlights.json: no highlight clips")
    else:
        clips = catalog.highlights_index(json.loads(index.read_text(encoding="utf-8")))
        out.append(Copy(index, repo / "assets" / rec / "highlights.json", _dump(clips)))
    return out


def _pool_copies(ws: Path, repo: Path) -> list[Copy]:
    """Every month pool index this machine has, asset ids swapped for stems,
    merged into the repo's copy (entries are added or refreshed, never removed)."""
    root = ws / "month_pool"
    if not root.is_dir():
        return []
    stems = _stems_in_library()
    out: list[Copy] = []
    for index in sorted(root.glob("*/index.json")):
        try:
            entries = json.loads(index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not (isinstance(entries, list) and entries):
            continue
        dst = repo / "pool" / f"{index.parent.name}.json"
        existing: list[dict] = []
        if dst.is_file():
            try:
                existing = json.loads(dst.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing = []
        mine = catalog.pool_index_with_stems(entries, stems)
        out.append(Copy(index, dst, _dump(catalog.merge_pool(existing, mine))))
    return out


def _has_takes(session: Path) -> bool:
    """Only the machine that recorded the takes owns the session (the PC); a
    pulled copy elsewhere must never push back over it."""
    takes = session.parent / "takes"
    return takes.is_dir() and any(takes.iterdir())


def push_plan(
    target: str, *, repo: Path | None = None, notes: list[str] | None = None
) -> list[Copy]:
    """`notes` collects one line per catalog file that could not be built."""
    notes = notes if notes is not None else []
    repo = repo or data_dir()
    ws = _workspace()
    rounds, stem = rounds_of(target)
    copies: dict[Path, Copy] = {}

    def add(c: Copy) -> None:
        copies[c.dst] = c

    for rnd in rounds:
        story = ws / "story" / rnd / "story.json"
        if not story.is_file():
            raise SyncError(f"no story.json for round {rnd}")
        data = json.loads(story.read_text(encoding="utf-8"))
        asset_id = data.get("asset_id", "")
        asset = asset_row(asset_id)
        rec = recording_stem(asset["path"])
        if not any(ch.get("play_id") for ch in data.get("chapters", [])):
            raise SyncError(
                f"round {rnd} was not cut from plays: re-render with --plays before pushing"
            )
        text = _with_asset_id(story.read_text(encoding="utf-8"), rec)
        add(Copy(story, repo / "rounds" / rnd / "story.json", text))
        reqs = ws / "story" / rnd / "requests.json"
        if reqs.is_file():
            add(Copy(reqs, repo / "rounds" / rnd / "requests.json"))
        for src, name in (
            (ws / "plays" / f"{asset_id}.json", "plays.json"),
            (ws / "mic" / f"{asset_id}.json", "mic.json"),
            (ws / "riot" / asset_id / "early_confirm.json", "early_confirm.json"),
        ):
            if src.is_file():
                add(Copy(src, repo / "assets" / rec / name))
        meta = ws / "riot" / asset_id / "meta.json"
        offset = offset_of(meta)
        if offset is not None:
            add(Copy(meta, repo / "assets" / rec / "offset.json", json.dumps(offset, indent=2)))
        for c in _catalog_copies(ws, repo, rnd, asset, rec, notes):
            add(c)
    for c in _pool_copies(ws, repo):
        add(c)
    if stem is not None:
        for suffix in _JOINED_SUFFIXES:
            src = ws / "story" / f"{stem}{suffix}"
            if src.is_file():
                add(Copy(src, repo / "joined" / f"{stem}{suffix}"))
        session = session_path(ws, stem)
        if session.is_file() and _has_takes(session):
            add(Copy(session, repo / "joined" / f"{stem}.session.json"))
        applied = repo / "joined" / f"{stem}.edits.json"
        if not (ws / "story" / f"{stem}.edits.json").is_file() and applied.is_file():
            add(Copy(applied, applied, remove=True))  # the edits were applied: drop them
    return [c for c in copies.values() if not _same(c)]


def _rewrite_map(text: str, ws_story: Path) -> str:
    panel = ws_story.parent / "panel"
    jm = JoinMap.model_validate_json(text)
    jm.video = str(ws_story / _basename(jm.video))
    for g in jm.games:
        g.story_json = str(ws_story / g.round / "story.json")
        digest = panel / g.round / "digest.json"
        g.digest_json = str(digest) if digest.is_file() else None
    return jm.model_dump_json(indent=2)


def pull_plan(target: str, *, repo: Path | None = None, session: bool = False) -> list[Copy]:
    """`session`: also overwrite this machine's narration session with the
    repo's; without it the session is written only when none exists here."""
    repo = repo or data_dir()
    ws = _workspace()
    ws_story = ws / "story"
    rounds, stem = rounds_of(target, repo=repo)
    copies: dict[Path, Copy] = {}

    def add(c: Copy) -> None:
        copies[c.dst] = c

    for rnd in rounds:
        story = repo / "rounds" / rnd / "story.json"
        if not story.is_file():
            raise SyncError(f"round {rnd} is not in the data repo")
        text = story.read_text(encoding="utf-8")
        rec = json.loads(text).get("asset_id", "")
        asset_id = local_asset_id(rec)
        story_copy = Copy(story, ws_story / rnd / "story.json", _with_asset_id(text, asset_id))
        add(story_copy)
        changed = _differs(story_copy, ws_story / rnd / "story.mp4")
        reqs = repo / "rounds" / rnd / "requests.json"
        if reqs.is_file():
            reqs_copy = Copy(reqs, ws_story / rnd / "requests.json")
            add(reqs_copy)
            changed = changed or _differs(reqs_copy, ws_story / rnd / "story.mp4")
        if changed:
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            add(Copy(story, ws_story / rnd / "story.stale", stamp))
        for name, dst in (
            ("plays.json", ws / "plays" / f"{asset_id}.json"),
            ("mic.json", ws / "mic" / f"{asset_id}.json"),
            ("early_confirm.json", ws / "riot" / asset_id / "early_confirm.json"),
        ):
            src = repo / "assets" / rec / name
            if src.is_file():
                add(Copy(src, dst))
        offset_src = repo / "assets" / rec / "offset.json"
        meta = ws / "riot" / asset_id / "meta.json"
        if offset_src.is_file() and meta.is_file():
            add(Copy(offset_src, meta, _with_offset(meta, offset_src)))
    if stem is not None:
        local_edits = ws_story / f"{stem}.edits.json"
        repo_edits = repo / "joined" / f"{stem}.edits.json"
        if local_edits.is_file() and (
            not repo_edits.is_file() or local_edits.read_bytes() != repo_edits.read_bytes()
        ):
            raise SyncError(
                f"pending hook edits on this machine for {stem}: apply or discard them first"
            )
        for suffix in _JOINED_SUFFIXES:
            src = repo / "joined" / f"{stem}{suffix}"
            if not src.is_file():
                continue
            dst = ws_story / f"{stem}{suffix}"
            if suffix == ".join.json":
                add(Copy(src, dst, _rewrite_map(src.read_text(encoding="utf-8"), ws_story)))
            else:
                add(Copy(src, dst))
        repo_session = repo / "joined" / f"{stem}.session.json"
        local_session = session_path(ws, stem)
        if repo_session.is_file() and (session or not local_session.is_file()):
            add(Copy(repo_session, local_session))
    return [c for c in copies.values() if c.dst.name == "story.stale" or not _same(c)]


def _differs(c: Copy, render: Path) -> bool:
    """The repo's copy would change a local file (or fill a gap next to a render)."""
    if not c.dst.is_file():
        return render.is_file()
    return not _same(c)


def apply(copies: list[Copy]) -> None:
    for c in copies:
        if c.remove:
            c.dst.unlink(missing_ok=True)
            continue
        c.dst.parent.mkdir(parents=True, exist_ok=True)
        if c.text is not None:
            c.dst.write_text(c.text, encoding="utf-8")
        else:
            shutil.copyfile(c.src, c.dst)


class DataRepo:
    """The data repo checkout. Git via argv lists only; never force, never rebase."""

    def __init__(self, root: Path, *, git: str = "git", run: Callable = subprocess.run) -> None:
        self.root = Path(root)
        self._git = git
        self._run = run

    def _g(self, *args: str) -> subprocess.CompletedProcess:
        return self._run(
            [self._git, "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def _ok(self, *args: str) -> subprocess.CompletedProcess:
        """Run git; a non-zero exit is a SyncError carrying git's stderr."""
        r = self._g(*args)
        if r.returncode != 0:
            first = next((ln for ln in r.stderr.splitlines() if ln.strip()), "")
            raise SyncError(f"git {args[0]}: {first.strip()}")
        return r

    def ensure_clean(self) -> None:
        if self._ok("status", "--porcelain").stdout.strip():
            raise SyncError(f"{self.root} is not clean: commit or stash first")
        r = self._g("rev-parse", "--abbrev-ref", "HEAD")
        if r.returncode != 0 and "ambiguous argument 'HEAD'" in r.stderr:
            raise SyncError(f"empty data repo at {self.root}: commit a README and push it first")
        branch = r.stdout.strip() if r.returncode == 0 else ""
        if not branch or branch == "HEAD":
            raise SyncError(f"{self.root} is not on a branch: check out main")
        up = self._g("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if up.returncode != 0 or not up.stdout.strip():
            raise SyncError(
                f"{self.root}: branch {branch} has no upstream: run git push -u origin {branch}"
            )
        default = up.stdout.strip().removeprefix("origin/")
        if branch != default:
            raise SyncError(f"{self.root} is on {branch}, not {default}")

    def fetch(self) -> None:
        self._ok("fetch", "--quiet")

    def behind(self) -> int:
        return int(self._ok("rev-list", "--count", "HEAD..@{u}").stdout.strip() or 0)

    def pull_ff(self) -> None:
        self._ok("pull", "--ff-only")

    def commit_push(self, paths: list[Path], message: str) -> str | None:
        rel = [Path(p).relative_to(self.root).as_posix() for p in paths]
        self._ok("add", "-A", "--", *rel)
        r = self._g("commit", "-m", message)
        if r.returncode != 0:
            if "nothing to commit" not in (r.stdout + r.stderr):
                raise SyncError(f"git commit: {(r.stderr or r.stdout).strip()}")
            if not self._ahead():
                return None
            # an earlier commit whose push failed: send it now
        self._ok("push")
        return self._ok("rev-parse", "--short", "HEAD").stdout.strip()

    def _ahead(self) -> int:
        r = self._g("rev-list", "--count", "@{u}..HEAD")
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0


def _size(c: Copy) -> int:
    return len(c.text.encode()) if c.text is not None else c.src.stat().st_size


def _rel(path: Path, base: Path) -> str:
    return Path(path).relative_to(base).as_posix()


def _main(argv, *, pushing: bool, repo_factory, out) -> int:
    name = "story-push" if pushing else "story-pull"
    ap = argparse.ArgumentParser(prog=name, description=f"{name}: sync a story with the data repo")
    ap.add_argument("target", help="a round name, or a joined_<series> stem")
    ap.add_argument("--dry-run", action="store_true", help="list what would be copied")
    if not pushing:
        ap.add_argument(
            "--session",
            action="store_true",
            help="also overwrite this machine's narration session with the repo's",
        )
    args = ap.parse_args(argv)
    try:
        repo = repo_factory(data_dir())
        repo.ensure_clean()
        if args.dry_run:
            repo.fetch()
            behind = repo.behind()
            if behind > 0:
                out(
                    f"origin is {behind} commits ahead: the real run pulls them first; "
                    "this listing is from the local checkout"
                )
        else:
            repo.pull_ff()  # plan from the pulled files, not the stale checkout
        notes: list[str] = []
        if pushing:
            plan = push_plan(args.target, notes=notes)
        else:
            plan = pull_plan(args.target, session=args.session)
        for note in notes:
            out(note)
        base = data_dir() if pushing else _workspace()
        if args.dry_run:
            for c in plan:
                tail = "removed" if c.remove else f"{_size(c)} B"
                out(f"{_rel(c.dst, base)}  {tail}")
            return 0
        apply(plan)
        for c in plan:
            out(_rel(c.dst, base))
        if pushing:
            h = repo.commit_push(
                [c.dst for c in plan], f"push {args.target} from {socket.gethostname()}"
            )
            out(f"pushed {h}" if h else "nothing to push")
    except SyncError as e:
        out(str(e))
        return 1
    return 0


def main_push(argv: list[str] | None = None, *, repo_factory=DataRepo, out=print) -> int:
    return _main(argv, pushing=True, repo_factory=repo_factory, out=out)


def main_pull(argv: list[str] | None = None, *, repo_factory=DataRepo, out=print) -> int:
    return _main(argv, pushing=False, repo_factory=repo_factory, out=out)
