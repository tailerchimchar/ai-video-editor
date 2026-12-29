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
    args = ap.parse_args(argv)

    video = args.source
    if not video:
        from ..story.cli import asset_path

        video = asset_path(args.asset)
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
