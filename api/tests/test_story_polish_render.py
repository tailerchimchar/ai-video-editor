"""story/polish/render.py: orchestration with a fake ffmpeg runner, plus one
real-ffmpeg end-to-end on a 3 s fixture."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.story.polish.ops import CaptionWords, Label, PolishError, PolishPlan, ZoomHold
from ai_video_editor.story.polish.render import polish, probe_duration

STEM = "joined_2026-11-26_xayah-kaisa-yunara"
IMPACT = "C:/Windows/Fonts/impact.ttf"


def _records() -> list[dict]:
    return [
        {
            "take": "t",
            "s": 0.5,
            "e": 1.7,
            "text": "one two three",
            "words": [
                {"w": "one", "s": 0.5, "e": 0.8},
                {"w": "two", "s": 1.0, "e": 1.3},
                {"w": "three", "s": 1.5, "e": 1.7},
            ],
        }
    ]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    if not Path(IMPACT).is_file():
        pytest.skip("Impact font not present")
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    nar = tmp_path / "story" / "_joined" / STEM / "narration"
    nar.mkdir(parents=True)
    (nar / "narrated.mp4").write_bytes(b"video")
    (nar / "transcript.json").write_text(json.dumps(_records()), encoding="utf-8")
    return tmp_path


PLAN = PolishPlan(
    stem=STEM,
    ops=[
        CaptionWords(from_s=0.4, until_s=1.8),
        Label(text="LESSON", at_s=1.0, until_s=2.0),
        ZoomHold(at_s=1.0, until_s=2.0),
    ],
)


def test_polish_runs_layer_audio_final_in_order_and_writes_ops(ws):
    calls: list[list] = []

    def run(cmd):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"x")
        return True, None

    out = polish(STEM, PLAN, ws=ws, run=run, probe=lambda p: 100.0)
    nar = ws / "story" / "_joined" / STEM / "narration"
    assert out == nar / "polished.mp4" and out.read_bytes() == b"x"
    names = [Path(c[-1]).name for c in calls]
    assert names == ["text.mov", "zoom0.mp4", "layer.mov", "audio.m4a", "polished.mp4"]
    final = calls[-1]
    assert "-fps_mode" in final and final[final.index("-r") + 1] == "30"
    assert final[final.index("-c:a") + 1] == "copy" and "+faststart" in final
    assert settings.ffmpeg_video_codec in final
    assert json.loads((nar / "ops.json").read_text())["ops"][1]["text"] == "LESSON"


def test_ffmpeg_failure_is_a_polish_error(ws):
    with pytest.raises(PolishError, match="boom"):
        polish(STEM, PLAN, ws=ws, run=lambda c: (False, "boom"), probe=lambda p: 100.0)


def test_missing_export_is_an_error(ws):
    (ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4").unlink()
    with pytest.raises(PolishError, match=r"narrated\.mp4"):
        polish(STEM, PLAN, ws=ws, run=lambda c: (True, None), probe=lambda p: 100.0)


def test_transcript_only_needed_for_caption_ops(ws):
    (ws / "story" / "_joined" / STEM / "narration" / "transcript.json").unlink()
    plan = PolishPlan(stem=STEM, ops=[Label(text="X", at_s=1.0, until_s=2.0)])

    def run(cmd):
        Path(cmd[-1]).write_bytes(b"x")
        return True, None

    assert polish(STEM, plan, ws=ws, run=run, probe=lambda p: 10.0).name == "polished.mp4"


def test_custom_out_path(ws, tmp_path):
    def run(cmd):
        Path(cmd[-1]).write_bytes(b"x")
        return True, None

    target = tmp_path / "elsewhere" / "p.mp4"
    assert polish(STEM, PLAN, ws=ws, run=run, probe=lambda p: 100.0, out=target) == target


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")
def test_real_ffmpeg_end_to_end(ws):
    nar = ws / "story" / "_joined" / STEM / "narration"
    src = nar / "narrated.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "smptebars=size=1920x1080:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "3",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            src,
        ],
        check=True,
        capture_output=True,
    )
    out = polish(STEM, PLAN, ws=ws)
    assert out.is_file() and abs(probe_duration(out) - 3.0) < 0.1
    from PIL import Image

    frame = nar / "polish_work" / "check.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", "1.2", "-i", out, "-frames:v", "1", frame],
        check=True,
        capture_output=True,
    )
    im = Image.open(frame).convert("RGB")
    row = [im.getpixel((x, 830 + 40)) for x in range(900, 1020, 4)]
    assert any(max(p) > 230 for p in row), "caption word not visible at the caption line"
