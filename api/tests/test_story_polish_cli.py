"""story-polish CLI: dry-run counts, errors as exit 1 with the message."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.story.polish import cli, render

STEM = "joined_2026-11-26_xayah-kaisa-yunara"
IMPACT = "C:/Windows/Fonts/impact.ttf"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    if not Path(IMPACT).is_file():
        pytest.skip("Impact font not present")
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    nar = tmp_path / "story" / "_joined" / STEM / "narration"
    nar.mkdir(parents=True)
    (nar / "narrated.mp4").write_bytes(b"video")
    (nar / "transcript.json").write_text(
        json.dumps(
            [
                {
                    "take": "t",
                    "s": 1.0,
                    "e": 1.6,
                    "text": "a b",
                    "words": [{"w": "a", "s": 1.0, "e": 1.2}, {"w": "b", "s": 1.4, "e": 1.6}],
                }
            ]
        )
    )
    ops = tmp_path / "ops.json"
    ops.write_text(
        json.dumps(
            {
                "stem": STEM,
                "ops": [
                    {"op": "caption_words", "from_s": 1.0, "until_s": 2.0},
                    {"op": "label", "text": "X", "at_s": 1.0, "until_s": 3.0},
                    {"op": "zoom_hold", "at_s": 5.0, "until_s": 10.0},
                ],
            }
        )
    )
    return tmp_path


def test_cli_dry_run_prints_counts_and_renders_nothing(ws, monkeypatch):
    monkeypatch.setattr(render, "probe_duration", lambda p: 20.0)
    lines: list[str] = []
    assert cli.main([STEM, "--ops", str(ws / "ops.json"), "--dry-run"], out=lines.append) == 0
    assert lines[-1] == "3 items, 5 states, 0 cues, zooms: 5.0-10.0"
    assert not (ws / "story" / "_joined" / STEM / "narration" / "polished.mp4").exists()


def test_cli_reports_polish_error_as_exit_1(ws):
    (ws / "ops.json").write_text(
        json.dumps({"stem": STEM, "ops": [{"op": "duck", "at_s": 1, "until_s": 2}]})
    )
    lines: list[str] = []
    assert cli.main([STEM, "--ops", str(ws / "ops.json"), "--dry-run"], out=lines.append) == 1
    assert "stems" in lines[-1]


def test_cli_renders_through_polish(ws, monkeypatch):
    seen = {}

    def fake(stem, plan, *, ws, out=None):
        seen["stem"] = stem
        seen["n"] = len(plan.ops)
        return Path("C:/out/polished.mp4")

    monkeypatch.setattr(cli, "polish", fake)
    lines: list[str] = []
    assert cli.main([STEM, "--ops", str(ws / "ops.json")], out=lines.append) == 0
    assert seen == {"stem": STEM, "n": 3} and lines[0].endswith("polished.mp4")


def test_cli_publishes_stage_polished_unless_told_not_to(ws, monkeypatch):
    monkeypatch.setattr(cli, "polish", lambda stem, plan, *, ws, out=None: Path("p.mp4"))
    pushed: list[str] = []

    def publish(stem):
        pushed.append(stem)
        return "pushed"

    lines: list[str] = []
    ops = str(ws / "ops.json")
    assert cli.main([STEM, "--ops", ops], out=lines.append, publish=publish) == 0
    assert pushed == [STEM] and lines[-1] == "pushed"
    cli.main([STEM, "--ops", ops, "--no-publish"], out=lines.append, publish=publish)
    cli.main([STEM, "--ops", ops, "--out", str(ws / "x.mp4")], out=lines.append, publish=publish)
    assert pushed == [STEM]
