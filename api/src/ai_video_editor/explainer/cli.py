"""CLI entry point for explainer Short rendering.

Usage:
    uv run explainer-short --script path/to/script.json
    uv run explainer-short --script script.json --output renders/
    uv run explainer-short --script script.json --no-captions --no-music
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from ..config import settings


def main() -> int:
    """Main entry point for the explainer-short CLI."""
    parser = argparse.ArgumentParser(
        prog="explainer-short",
        description="Render a physics/ML explainer Short from a script JSON.",
    )
    parser.add_argument(
        "--script",
        "-s",
        type=Path,
        required=True,
        help="Path to the script JSON file",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Output directory (default: WORKSPACE/explainer/<title>_<timestamp>/)",
    )
    parser.add_argument(
        "--scenes",
        type=Path,
        default=None,
        help="Directory with custom Manim/Blender scene files",
    )
    parser.add_argument(
        "--no-captions",
        action="store_true",
        help="Skip word-timed caption burn-in",
    )
    parser.add_argument(
        "--no-title",
        action="store_true",
        help="Skip title banner overlay",
    )
    parser.add_argument(
        "--no-music",
        action="store_true",
        help="Skip background music mix",
    )
    parser.add_argument(
        "--tts-model",
        type=str,
        default="en_US-lessac-medium",
        help="Piper TTS model name (default: en_US-lessac-medium)",
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Run in benchmark mode: time each step and report",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    # Configure logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    log = logging.getLogger("explainer")

    # Check feature flag
    if not settings.explainer_enabled:
        log.error("Explainer pipeline is disabled. Set EXPLAINER_ENABLED=true in .env to enable.")
        return 1

    # Load script
    script_path = args.script
    if not script_path.exists():
        log.error("Script file not found: %s", script_path)
        return 1

    try:
        from .models import ExplainerScript

        script = ExplainerScript.from_json(script_path)
    except Exception as e:
        log.error("Failed to parse script: %s", e)
        return 1

    log.info("Loaded script: %s (%d beats)", script.title, len(script.beats))
    log.info("Target duration: %.0f s", script.duration_target_s)
    log.info("Total narration words: %d", script.total_narration_words())

    # Determine output directory
    if args.output:
        output_dir = args.output
    else:
        from datetime import datetime, timezone

        slug = script.title.lower().replace(" ", "_")[:30]
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_dir = settings.workspace_dir / "explainer" / f"{slug}_{ts}"

    output_dir.mkdir(parents=True, exist_ok=True)
    log.info("Output directory: %s", output_dir)

    # Run pipeline
    try:
        from .pipeline import render_explainer

        if args.benchmark:
            import time

            start = time.perf_counter()

        manifest = render_explainer(
            script,
            output_dir,
            scenes_dir=args.scenes,
            with_captions=not args.no_captions,
            with_title=not args.no_title,
            with_music=not args.no_music,
            tts_model=args.tts_model,
        )

        if args.benchmark:
            elapsed = time.perf_counter() - start
            log.info("Benchmark: total render time %.1f s", elapsed)
            # Write benchmark to file
            bench_path = output_dir / "benchmark.txt"
            bench_path.write_text(
                f"Total render time: {elapsed:.1f} s\n"
                f"Beats: {len(script.beats)}\n"
                f"Duration: {manifest['duration_s']:.1f} s\n"
                f"Time per second of output: {elapsed / manifest['duration_s']:.2f} s\n"
            )

        print("\nSuccess! Output files:")
        print(f"  YouTube:  {manifest['output']}")
        print(f"  TikTok:   {manifest['tiktok']}")
        print(f"  Manifest: {output_dir / 'manifest.json'}")

        return 0

    except Exception as e:
        log.exception("Pipeline failed: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
