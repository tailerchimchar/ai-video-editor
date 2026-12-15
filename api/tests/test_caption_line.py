"""The 'line' preset: hand-written text cards are shown whole, never chunked into word pops.

Word-by-word pop is for speech captions only. Words here are invented placeholders.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from ai_video_editor.caption_ass import (
    CaptionLook,
    SafeBand,
    build_caption_ass,
    hud_safe_band,
)
from ai_video_editor.caption_line import build_line_ass

CARDS = [
    {"text": "alpha beta gamma delta epsilon", "start": 2.0, "end": 5.0},
    {"text": "final victory", "start": 5.0, "end": 7.0},
]


def _dialogues(doc: str) -> list[str]:
    return [ln for ln in doc.splitlines() if ln.startswith("Dialogue:")]


def _time(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def test_each_card_is_one_event_with_every_word_in_it():
    doc = build_line_ass(CARDS)
    lines = _dialogues(doc)
    assert len(lines) == 2
    for w in ("ALPHA", "BETA", "GAMMA", "DELTA", "EPSILON"):
        assert w in lines[0]
    assert "Style: Line" in doc


def test_a_long_card_is_not_split_into_groups_of_three():
    doc = build_line_ass([{"text": "one two three four five six", "start": 0, "end": 4}])
    assert len(_dialogues(doc)) == 1


def test_the_card_keeps_its_own_window_and_pops_in_once():
    line = _dialogues(build_line_ass(CARDS))[0]
    parts = line.split(",", 9)
    assert _time(parts[1]) == pytest.approx(2.0, abs=0.011)
    assert _time(parts[2]) == pytest.approx(5.0, abs=0.011)
    assert "\\fad(" in line


def test_times_are_clip_relative_and_cards_before_the_clip_are_dropped():
    doc = build_line_ass(CARDS, clip_start=4.0)
    lines = _dialogues(doc)
    assert len(lines) == 2  # the first card still runs until 5.0
    assert _time(lines[0].split(",", 9)[1]) == 0.0
    doc = build_line_ass(CARDS, clip_start=5.5)
    assert len(_dialogues(doc)) == 1


def test_no_emphasis_means_one_colour_and_no_scale_up():
    line = _dialogues(build_line_ass(CARDS))[0]
    assert "&H004AD8FF&" not in line and "\\fscx125" not in line


def test_emphasis_set_makes_the_matching_word_gold_larger_and_popping():
    line = _dialogues(build_line_ass(CARDS, emphasis={"victory"}))[1]
    assert re.search(r"\\1c&H004AD8FF&[^}]*\\fscx\d+[^}]*\\t\([^}]*\}VICTORY", line)


def test_a_per_card_emphasis_word_works_without_a_set():
    cards = [{"text": "plain words here", "start": 0, "end": 2, "emphasis": "here"}]
    line = _dialogues(build_line_ass(cards))[0]
    assert "&H004AD8FF&" in line and line.count("&H004AD8FF&") == 1


def test_at_most_one_word_is_emphasised_per_card():
    cards = [{"text": "win win win", "start": 0, "end": 2}]
    line = _dialogues(build_line_ass(cards, emphasis={"win"}))[0]
    assert line.count("&H004AD8FF&") == 1


def test_a_card_wraps_to_two_lines_at_most_and_keeps_every_word():
    text = "alpha beta gamma delta epsilon zeta eta theta iota kappa"
    line = _dialogues(build_line_ass([{"text": text, "start": 0, "end": 3}]))[0]
    assert line.count("\\N") <= 1
    for w in text.upper().split():
        assert w in line


def test_card_text_cannot_inject_tags():
    cards = [{"text": "{\\fs999}hello", "start": 0, "end": 1}]
    doc = build_line_ass(cards)
    assert "fs999" not in doc.replace("(/fs999)", "")


def test_blank_cards_are_skipped_and_empty_input_is_a_valid_document():
    assert _dialogues(build_line_ass([{"text": "  ", "start": 0, "end": 1}])) == []
    assert build_line_ass([]).startswith("[Script Info]")


def test_the_style_margin_matches_the_band_and_the_frame_size_scales():
    band = SafeBand(top=100, bottom=500)
    doc = build_line_ass(CARDS, play_w=1080, play_h=1920, band=band)
    style = next(ln for ln in doc.splitlines() if ln.startswith("Style: Line"))
    assert "PlayResY: 1920" in doc and int(style.split(",")[-2]) == 1920 - 500


def test_word_pop_refuses_the_line_preset_and_says_where_to_go():
    with pytest.raises(ValueError, match="build_line_ass"):
        build_caption_ass([{"word": "x", "start": 0, "end": 1}], preset="line")


def test_deterministic():
    assert build_line_ass(CARDS, emphasis={"victory"}) == build_line_ass(
        CARDS, emphasis={"victory"}
    )


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("box", [True, False])
def test_libass_draws_a_card_only_inside_the_safe_band(tmp_path, box):
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout
    if not any(len(p) > 1 and p[1] == "ass" for p in (ln.split() for ln in out.splitlines())):
        pytest.skip("ffmpeg has no ass filter")
    cards = [
        {"text": "alpha beta gamma delta epsilon", "start": 0.0, "end": 1.5, "emphasis": "gamma"}
    ]
    (tmp_path / "c.ass").write_text(
        build_line_ass(cards, look=CaptionLook(box=box)), encoding="utf-8"
    )
    w, h = 720, 1280
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x203040:s={w}x{h}:d=1.5:r=25",
         "-vf", "ass=c.ass,format=rgb24", "-ss", "0.8", "-frames:v", "1", "-f", "rawvideo", "-"],
        cwd=tmp_path, capture_output=True, check=False,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr.decode()[-300:]
    frame = proc.stdout
    bg = frame[:3]
    rows = [
        y for y in range(h)
        if any(frame[(y * w + x) * 3 : (y * w + x) * 3 + 3] != bg for x in range(w))
    ]  # fmt: skip
    band = hud_safe_band()
    assert rows and min(rows) >= band.top and max(rows) < 0.70 * h
