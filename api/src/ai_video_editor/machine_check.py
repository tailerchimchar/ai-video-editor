"""`machine-check`: what this machine lacks to edit like the others.

Three equal editing machines (laptop, PC, the Grok bots' Linux computer;
owner 2026-12-04). Run it on a new or updated machine and fix what it lists
instead of guessing. Never prints a key's value, only whether it is set.

    uv run machine-check                 # local checks
    uv run machine-check --online        # also reach Supabase and the API
    uv run machine-check --api http://127.0.0.1:8011

Exit 0 when every required check passes; 1 otherwise. Optional checks (keys
for first cuts, whisper, RAM) are reported but never fail the run.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import fonts, storage
from .config import settings

REQUIRED_SFX = ("sfx/kaching.wav", "sfx/death.wav", "sfx/whoosh.wav")
MIN_FREE_GB = 3.0


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""
    required: bool = True


def _run(cmd: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def check_python() -> Check:
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 10)
    return Check("python", ok, f"{v.major}.{v.minor}.{v.micro}", "use the project's uv venv")


def check_ffmpeg(run: Callable = _run) -> list[Check]:
    out = []
    for name, binary in (("ffmpeg", settings.ffmpeg_path), ("ffprobe", "ffprobe")):
        code, text = run([binary, "-version"])
        first = text.splitlines()[0] if text else ""
        out.append(
            Check(name, code == 0, first or "not found", f"install {name} (apt install ffmpeg)")
        )
    # listed is not enough: nvenc is listed on a machine without an NVIDIA GPU
    codec = settings.ffmpeg_video_codec
    code, text = run([
        settings.ffmpeg_path, "-hide_banner", "-v", "error", "-f", "lavfi",
        "-i", "color=c=black:s=256x256:d=0.2", "-c:v", codec, "-f", "null", "-",
    ])  # fmt: skip
    err = next((ln for ln in text.splitlines() if ln.strip()), "")
    out.append(
        Check(
            "video encoder",
            code == 0,
            codec if code == 0 else f"{codec} cannot encode here: {err[:120]}",
            "set FFMPEG_VIDEO_CODEC=libx264 in api/.env (no NVIDIA GPU here)",
        )
    )
    return out


def check_libass(run: Callable = _run) -> Check:
    """Word-by-word ASS captions need ffmpeg built with libass (the ass filter)."""
    code, text = run([settings.ffmpeg_path, "-hide_banner", "-filters"])
    has = code == 0 and any(
        len(parts) > 1 and parts[1] == "ass" for parts in (ln.split() for ln in text.splitlines())
    )
    return Check(
        "libass",
        has,
        "ffmpeg has the ass filter" if has else "ffmpeg has no ass filter (libass)",
        "use an ffmpeg build with libass (apt ffmpeg has it; the gyan.dev full build has it)",
        required=False,
    )


def check_workspace() -> Check:
    ws = Path(settings.workspace_dir)
    ok = ws.is_dir()
    return Check("workspace", ok, str(ws), "create it or set WORKSPACE_DIR in api/.env")


def check_fonts(exists: Callable | None = None) -> list[Check]:
    configured = {
        "regular": settings.caption_font_path,
        "impact": settings.caption_impact_font_path,
        "emoji": settings.caption_emoji_font_path,
        "bold": None,
    }
    out = []
    for kind, conf in configured.items():
        path = fonts.resolve(kind, conf, exists=exists)
        if path is None:
            fix = {
                "emoji": "apt install fonts-noto-color-emoji",
                "impact": "put Anton-Regular.ttf (OFL, Google Fonts) in ~/.local/share/fonts",
            }.get(kind, "apt install fonts-liberation2 fonts-dejavu-core")
            out.append(Check(f"font {kind}", False, "none found", fix))
        elif fonts.is_fallback(kind, path):
            out.append(
                Check(
                    f"font {kind}",
                    False,
                    f"{path} (stand-in: captions won't look like Impact)",
                    "put Anton-Regular.ttf (OFL, Google Fonts) in ~/.local/share/fonts",
                    required=False,
                )
            )
        else:
            out.append(Check(f"font {kind}", True, path))
    return out


def check_supabase(s3_factory: Callable | None = None, online: bool = False) -> list[Check]:
    if not storage.is_configured():
        return [
            Check(
                "supabase s3",
                False,
                "SUPABASE_S3_* not set (SUPABASE_KEY is not what the pipeline uses)",
                "Tailer adds SUPABASE_S3_ENDPOINT/REGION/ACCESS_KEY_ID/SECRET_ACCESS_KEY "
                "to api/.env",
            )
        ]
    out = [Check("supabase s3", True, "keys set")]
    if online:
        try:
            s3 = (s3_factory or storage.client)()
            for bucket in (settings.storage_videos_bucket, settings.storage_assets_bucket):
                s3.head_bucket(Bucket=bucket)
            out.append(Check("supabase reach", True, "videos and assets buckets answer"))
        except Exception as e:  # any failure is the finding
            out.append(Check("supabase reach", False, str(e)[:160], "check the keys and network"))
    return out


def check_data_repo(repo_factory: Callable | None = None) -> Check:
    from .story.data_sync import DataRepo, SyncError, data_dir

    root = data_dir()
    if not (root / ".git").exists():
        return Check(
            "data repo",
            False,
            f"no checkout at {root}",
            "git clone the private ai-video-editor-data next to the code checkout "
            "(or set DATA_DIR); needs GitHub access",
        )
    try:
        (repo_factory or DataRepo)(root).ensure_clean()
    except SyncError as e:
        return Check("data repo", False, str(e), "commit/stash there, check out main")
    return Check("data repo", True, str(root))


def check_assets() -> Check:
    from .assets_sync import local_assets

    have = local_assets(Path(settings.workspace_dir))
    missing = [n for n in REQUIRED_SFX if n not in have]
    if not any(n.startswith("music/outro.") and not n.endswith(".json") for n in have):
        missing.append("music/outro.*")
    if missing:
        return Check("shared assets", False, "missing " + ", ".join(missing), "uv run assets-pull")
    return Check("shared assets", True, f"{len(have)} files")


def check_whisper() -> Check:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return Check(
            "faster-whisper",
            False,
            "not installed",
            "uv sync (needed for narration-transcribe)",
            required=False,
        )
    return Check("faster-whisper", True, "importable", required=False)


def _free_gb() -> float | None:
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024**2
    return None


def check_ram(free_gb: Callable[[], float | None] = _free_gb) -> Check:
    gb = free_gb()
    if gb is None:
        return Check("free RAM", True, "unknown on this OS", required=False)
    ok = gb >= MIN_FREE_GB
    return Check(
        "free RAM",
        ok,
        f"{gb:.1f} GB available",
        f"under {MIN_FREE_GB:g} GB: run one render at a time, close other jobs",
        required=False,
    )


def check_keys() -> list[Check]:
    """Names only. Editing needs none of these; first cuts need Riot + a model."""
    names = {
        "RIOT_API_KEY": settings.riot_api_key,
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
        "GEMINI_API_KEY": settings.gemini_api_key,
        "TYPESAFE_API_KEY": settings.typesafe_api_key,
    }
    return [
        Check(
            f"key {n}",
            bool(v),
            "set" if v else "not set",
            "only Tailer adds keys (needed for first cuts, not for editing)",
            required=False,
        )
        for n, v in names.items()
    ]


def check_api(url: str) -> Check:
    import httpx

    try:
        r = httpx.get(url.rstrip("/") + "/health", timeout=5)
        ok = r.status_code == 200
        detail = f"{url} {r.status_code}"
    except httpx.HTTPError as e:
        ok, detail = False, f"{url} unreachable ({e.__class__.__name__})"
    return Check("api", ok, detail, "uv run dev (the bots use port 8011)", required=False)


def run_checks(*, online: bool = False, api: str | None = None) -> list[Check]:
    out = [check_python(), *check_ffmpeg(), check_libass(), check_workspace(), *check_fonts()]
    out += check_supabase(online=online)
    out += [check_data_repo(), check_assets(), check_whisper(), check_ram(), *check_keys()]
    if api:
        out.append(check_api(api))
    return out


def report(checks: list[Check], out: Callable[[str], None] = print) -> int:
    for c in checks:
        mark = "ok  " if c.ok else ("MISS" if c.required else "warn")
        line = f"{mark} {c.name:<16} {c.detail}"
        if c.fix and not c.ok:
            line += f"\n     -> {c.fix}"
        out(line)
    failed = [c.name for c in checks if c.required and not c.ok]
    out("ready to edit" if not failed else f"not ready: {', '.join(failed)}")
    return 1 if failed else 0


def main(argv: list[str] | None = None, *, out: Callable[[str], None] = print) -> int:
    ap = argparse.ArgumentParser(prog="machine-check", description=__doc__.splitlines()[0])
    ap.add_argument("--online", action="store_true", help="also reach the Supabase buckets")
    ap.add_argument("--api", metavar="URL", help="also check the API, e.g. http://127.0.0.1:8011")
    args = ap.parse_args(argv)
    return report(run_checks(online=args.online, api=args.api), out)
