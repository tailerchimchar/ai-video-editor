"""valorant-understand: build and rank the round storyboard for one asset."""

from __future__ import annotations

import argparse
from pathlib import Path

from .plays import play_text, rank_plays
from .understand import storyboard_path, understand_game


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="valorant-understand", description=__doc__)
    ap.add_argument("--asset", required=True, help="asset id")
    ap.add_argument("--source", help="recording path (default: the asset's path)")
    ap.add_argument("--events", type=Path, help="the VOD's meta.json label")
    ap.add_argument("--rounds", type=Path, help="JSON round notes (bounds, score, side, buy)")
    ap.add_argument("--first-side", choices=["attack", "defense"])
    ap.add_argument("--force", action="store_true", help="rebuild the frozen storyboard")
    ap.add_argument("--pipeline", action="store_true", help="run the full pipeline and render")
    ap.add_argument("--no-render", action="store_true", help="with --pipeline: stop before render")
    ap.add_argument("--top", type=int, help="with --pipeline: how many plays")
    args = ap.parse_args(argv)

    video = args.source
    from ..config import settings

    parity = args.pipeline and settings.valorant_parity_enabled
    if not video and parity:
        from .ingest import stored_source

        try:
            video = stored_source(args.asset)
        except ValueError as exc:
            print(exc)
            return 1
    if not video and parity:
        print(f"no recording path for {args.asset}; pass --source")
        return 1
    if not video:
        from ..story.cli import asset_path

        video = asset_path(args.asset)
    if args.pipeline:
        from .pipeline import run_pipeline

        if not video:
            print(f"no recording path for {args.asset}; pass --source")
            return 1
        try:
            res = run_pipeline(
                args.asset,
                video,
                top=args.top,
                render=not args.no_render,
                events_file=args.events,
                notes_file=args.rounds,
                first_side=args.first_side,
                force=args.force,
            )
        except ValueError as exc:
            print(exc)
            return 1
        print(" -> ".join(res.steps))
        for r in res.picks:
            print(f"{r.window.start_s:.1f}-{r.window.end_s:.1f} {r.window.source} {play_text(r)}")
        for path in (res.output, *getattr(res, "extra_outputs", []), res.critique):
            if path:
                print(path)
        return 0
    try:
        board = understand_game(
            args.asset,
            video,
            events_file=args.events,
            notes_file=args.rounds,
            first_side=args.first_side,
            force=args.force,
        )
    except ValueError as exc:
        print(exc)
        return 1
    for r in rank_plays(board.rounds):
        print(f"#{r.rank} {r.window.start_s:.1f}-{r.window.end_s:.1f} {play_text(r)}")
    print(f"{len(board.rounds)} round(s) -> {storyboard_path(args.asset)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
