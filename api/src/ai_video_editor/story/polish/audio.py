"""The polish's audio pass: the export's own track plus the plan's sound
cues, then a limiter. Nothing else: the owner fixed the voice/game balance at
the source (narration gains, regions, duck), so no loudnorm, no denoise, no
EQ, no compressor here (owner 2026-12-02)."""

from __future__ import annotations

import json
from pathlib import Path

from ...config import settings
from ...narration.mix import SfxInput
from ...sfx_library import kaching_path, sfx_hit_s
from .ops import Attribution, ItemPop, PolishError, PolishPlan, SfxAt, Wasted

KACHING_VOLUME = 0.7
GONG_VOLUME = 1.0
LIMIT = 0.95


def sfx_dir() -> Path:
    return Path(settings.workspace_dir) / "sfx"


def resolve_sfx(name: str) -> tuple[Path, float]:
    """The library file for `name` and where its hit lands in the file. The
    ka-ching is synthesised on demand; everything else must already be in
    `<workspace>/sfx/` (pulled from the assets bucket)."""
    path = kaching_path() if name == "kaching" else sfx_dir() / f"{name}.wav"
    if not path.is_file():
        raise PolishError(f"sfx_at {name!r}: {path} not found (pull it from the assets bucket)")
    side = path.with_suffix(".json")
    if side.is_file():
        try:
            hit = json.loads(side.read_text(encoding="utf-8")).get("hit_s")
            if isinstance(hit, int | float) and hit >= 0:
                return path, float(hit)
        except (OSError, ValueError, AttributeError):
            pass
    return path, sfx_hit_s(path)


def cues_for(plan: PolishPlan) -> list[SfxInput]:
    """Every sound the plan asks for, in plan order."""
    cues: list[SfxInput] = []
    for op in plan.ops:
        if isinstance(op, ItemPop) and op.kaching:
            path, hit = resolve_sfx("kaching")
            cues.append(SfxInput(path, op.at_s, hit, KACHING_VOLUME))
        elif isinstance(op, Attribution) and op.gong:
            path, hit = resolve_sfx("gong")
            cues.append(SfxInput(path, op.at_s, hit, GONG_VOLUME))
        elif isinstance(op, SfxAt):
            path, hit = resolve_sfx(op.name)
            cues.append(SfxInput(path, op.at_s, hit, op.volume))
        elif isinstance(op, Wasted) and op.sound:
            path, hit = resolve_sfx(op.sound)
            cues.append(SfxInput(path, op.at_s, hit, op.volume))
    return cues


def audio_cmd(src: Path, cues: list[SfxInput], out: Path) -> list[str | Path]:
    """ffmpeg argv: `src`'s audio + each cue delayed so its hit lands on
    `at_s`, mixed without normalisation, limited, AAC 192k into `out`."""
    inputs: list[str | Path] = ["-i", src]
    chains: list[str] = []
    for k, cue in enumerate(cues, start=1):
        inputs += ["-i", cue.path]
        ms = max(0, round((cue.at_s - cue.hit_s) * 1000))
        chains.append(f"[{k}:a]volume={cue.volume},adelay={ms}|{ms}[c{k}]")
    if cues:
        labels = "[0:a]" + "".join(f"[c{k}]" for k in range(1, len(cues) + 1))
        chains.append(
            f"{labels}amix=inputs={len(cues) + 1}:duration=first:normalize=0,"
            f"alimiter=limit={LIMIT}[a]"
        )
    else:
        chains.append(f"[0:a]alimiter=limit={LIMIT}[a]")
    return [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(chains),
        "-map",
        "[a]",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        out,
    ]
