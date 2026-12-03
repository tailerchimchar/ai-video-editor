"""`story-polish <stem> --ops ops.json [--out PATH] [--dry-run]`."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path

from ...config import settings
from .ops import PolishError, load_plan
from .render import polish, prepare


def _publish(stem: str) -> str:
    from ..stages import publish_polish

    return publish_polish(stem)


def main(
    argv: list[str] | None = None,
    *,
    out: Callable[[str], None] = print,
    publish: Callable[[str], str] = _publish,
) -> int:
    ap = argparse.ArgumentParser(
        prog="story-polish",
        description="captions, labels, zooms, item pops, stickers, sound cues and the LP end "
        "card on a narrated export, from a typed op list",
    )
    ap.add_argument("stem", help="a joined_<series> stem or a round name")
    ap.add_argument("--ops", required=True, type=Path, help="the plan file (ops.json)")
    ap.add_argument("--out", type=Path, help="output path (default narration/polished.mp4)")
    ap.add_argument(
        "--dry-run", action="store_true", help="count items, states and cues; render nothing"
    )
    ap.add_argument(
        "--no-publish",
        action="store_true",
        help="do not push stage `polished` to Supabase (VIDEO_AUTO_PUBLISH); --out never does",
    )
    args = ap.parse_args(argv)
    ws = Path(settings.workspace_dir)
    try:
        plan = load_plan(args.ops)
        if plan.stem != args.stem:
            raise PolishError(f"{args.ops.name} is for {plan.stem!r}, not {args.stem!r}")
        if args.dry_run:
            p = prepare(args.stem, plan, ws=ws)
            zooms = ", ".join(f"{z.at_s}-{z.until_s}" for z in p["zooms"]) or "none"
            out(
                f"{len(p['items'])} items, {len(p['states'])} states, "
                f"{len(p['cues'])} cues, zooms: {zooms}"
            )
            return 0
        result = polish(args.stem, plan, ws=ws, out=args.out)
    except PolishError as e:
        out(str(e))
        return 1
    out(str(result))
    if args.out is None and not args.no_publish:
        out(publish(args.stem))
    return 0
