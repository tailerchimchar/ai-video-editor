"""Shared assets (docs/specs/spec-every-stage-travels.md, T2): the files every
render needs on both machines and in the runner, in the Supabase `assets`
bucket with a `manifest.json` (sha256 per file).

| Bucket name | Local file |
|---|---|
| `sfx/<name>.wav` / `.json` | `WORKSPACE/sfx/<name>.*` (ka-ching, death, whoosh, gong; |
|  | sidecar `{hit_s, source}`) |
| `music/outro.<ext>` / `outro.json` | `WORKSPACE/music/outro.*` (royalty-free, credited) |
| `overlays/subscribe_alpha.mov` | `WORKSPACE/assets/subscribe_animation/subscribe_alpha.mov` |

Nothing else: `music/owner_recs/` (owner-recorded music), variants such as
`kaching.full.wav`, the hook folder (the owner's photos) and fonts (not ours
to redistribute) never travel. Item icons come from Data Dragon on a cache
miss, so they are not here either.

`assets-push` uploads what changed and merges the manifest (never removes
another machine's file); `assets-pull` downloads what this disk lacks and is
idempotent; a local file that differs is kept unless `--replace`.
"""

from __future__ import annotations

import argparse
import re
import socket
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import httpx
from botocore.exceptions import BotoCoreError, ClientError

from . import storage
from .config import settings
from .story.finished import sha256_of

__all__ = ["sha256_of"]

MANIFEST_KEY = "manifest.json"
_SFX_RE = re.compile(r"sfx/([a-z0-9_]+\.(?:wav|json))")
_MUSIC_RE = re.compile(r"music/(outro\.(?:mp3|wav|ogg|m4a|flac|json))")
_OVERLAYS = {
    "overlays/subscribe_alpha.mov": ("assets", "subscribe_animation", "subscribe_alpha.mov")
}


class AssetError(Exception):
    """A refusal; the message is the one line the CLI prints."""


def asset_path(ws: Path, name: str) -> Path:
    """Where a bucket asset lives on this machine; ValueError off the list."""
    if m := _SFX_RE.fullmatch(name):
        return ws / "sfx" / m.group(1)
    if m := _MUSIC_RE.fullmatch(name):
        return ws / "music" / m.group(1)
    if name in _OVERLAYS:
        return ws.joinpath(*_OVERLAYS[name])
    raise ValueError(f"{name!r} is not a shared asset")


def local_assets(ws: Path) -> dict[str, Path]:
    """Every shared asset present on this machine (bucket name -> path)."""
    out: dict[str, Path] = {}
    for folder, prefix in ((ws / "sfx", "sfx"), (ws / "music", "music")):
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                name = f"{prefix}/{p.name}"
                if p.is_file() and (_SFX_RE.fullmatch(name) or _MUSIC_RE.fullmatch(name)):
                    out[name] = p
    for name in _OVERLAYS:
        p = asset_path(ws, name)
        if p.is_file():
            out[name] = p
    return out


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mb(n: int) -> str:
    return f"{n / 2**20:.1f} MB"


def _manifest(s3, bucket: str) -> dict:
    data = storage.get_json(s3, bucket, MANIFEST_KEY) if _bucket_exists(s3, bucket) else None
    if data is None:
        return {"files": {}}
    if not isinstance(data.get("files"), dict):
        raise AssetError(f"{bucket}/{MANIFEST_KEY}: not an asset manifest")
    return data


def _bucket_exists(s3, bucket: str) -> bool:
    try:
        s3.head_bucket(Bucket=bucket)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket", "NotFound"):
            return False
        raise


def push(
    *,
    s3,
    dry_run: bool = False,
    out: Callable[[str], None] = print,
    hostname: str | None = None,
    now: Callable[[], str] = _utcnow,
) -> int:
    ws = Path(settings.workspace_dir)
    bucket = settings.storage_assets_bucket
    host = hostname or socket.gethostname()
    try:
        man = _manifest(s3, bucket)
        files = man["files"]
        todo = []
        for name, path in local_assets(ws).items():
            digest = sha256_of(path)
            if (files.get(name) or {}).get("sha256") != digest:
                todo.append((name, path, path.stat().st_size, digest))
        if dry_run:
            for name, _, size, _ in todo:
                out(f"upload {bucket}/{name}  {_mb(size)}")
            if not todo:
                out("assets unchanged")
            return 0
        if not todo:
            out("assets unchanged")
            return 0
        storage.ensure_bucket(s3, bucket)
        after = storage.projected_total(
            storage.stored_bytes(s3), 0, sum(size for _, _, size, _ in todo)
        )
        if storage.over_budget(after, settings.storage_max_total_gb):
            raise AssetError(
                f"would exceed the {settings.storage_max_total_gb:g} GB cloud budget "
                f"({after / 1024**3:.1f} GB after upload); remove something first"
            )
        for name, path, size, digest in todo:
            storage.upload_file(s3, bucket, name, path, sha256=digest)
            files[name] = {"bytes": size, "sha256": digest, "updated_at": now(), "machine": host}
            out(f"uploaded {bucket}/{name}  {_mb(size)}")
        man["files"] = dict(sorted(files.items()))
        storage.put_json(s3, bucket, MANIFEST_KEY, man)
        out(f"wrote {bucket}/{MANIFEST_KEY}")
    except (AssetError, OSError, ClientError, BotoCoreError, httpx.HTTPError) as e:
        out(str(e))
        return 1
    return 0


def pull(
    *,
    s3,
    replace: bool = False,
    dry_run: bool = False,
    out: Callable[[str], None] = print,
) -> int:
    ws = Path(settings.workspace_dir)
    bucket = settings.storage_assets_bucket
    try:
        man = _manifest(s3, bucket)
        if not man["files"]:
            raise AssetError("no asset manifest: run assets-push on the machine that has them")
        got = 0
        for name, entry in man["files"].items():
            dest = asset_path(ws, name)
            want = str((entry or {}).get("sha256") or "")
            if dest.is_file():
                if sha256_of(dest) == want:
                    continue
                if not replace:
                    out(f"kept {name}: differs from the manifest (--replace to overwrite)")
                    continue
            if dry_run:
                out(f"download {bucket}/{name}  {_mb(int(entry.get('bytes') or 0))}")
                continue
            tmp = dest.with_name(dest.name + ".pull")
            storage.download_file(s3, bucket, name, tmp)
            if sha256_of(tmp) != want:
                tmp.unlink(missing_ok=True)
                raise AssetError(f"{name}: sha256 does not match the manifest; nothing replaced")
            tmp.replace(dest)
            got += 1
            out(f"pulled {name}")
        if not dry_run:
            out(f"{got} asset(s) pulled" if got else "assets already here")
    except (AssetError, ValueError, OSError, ClientError, BotoCoreError, httpx.HTTPError) as e:
        out(str(e))
        return 1
    return 0


def _main(argv, *, pushing: bool, s3_factory, out) -> int:
    prog = "assets-push" if pushing else "assets-pull"
    ap = argparse.ArgumentParser(prog=prog, description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    if not pushing:
        ap.add_argument("--replace", action="store_true", help="overwrite local files that differ")
    args = ap.parse_args(argv)
    try:
        s3 = s3_factory()
    except RuntimeError as e:
        out(str(e))
        return 1
    if pushing:
        return push(s3=s3, dry_run=args.dry_run, out=out)
    return pull(s3=s3, replace=args.replace, dry_run=args.dry_run, out=out)


def main_push(argv=None, *, s3_factory: Callable = storage.client, out=print) -> int:
    return _main(argv, pushing=True, s3_factory=s3_factory, out=out)


def main_pull(argv=None, *, s3_factory: Callable = storage.client, out=print) -> int:
    return _main(argv, pushing=False, s3_factory=s3_factory, out=out)
