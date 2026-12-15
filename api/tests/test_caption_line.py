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


# ---- title role and per-card position (data from the card, never hardcoded words) ----

GOLD = "&H004AD8FF&"
OLD_END_CARD_FONTSIZE = 170  # the old card's drawtext fontsize (1080x1920)
OLD_END_CARD_CAP_PX = 120  # measured from the before cut: gold capitals, 1080x1920


def _title(text="grand finale", **extra):
    card = {"text": text, "start": 0.0, "end": 2.0, "role": "title", **extra}
    return _dialogues(build_line_ass([card], play_w=1080, play_h=1920))[0]


def test_a_title_card_is_all_gold_and_bigger_than_normal_text():
    line = _title()
    assert line.count(GOLD) == 1  # one colour tag for the whole card
    size = int(re.search(r"\\fs(\d+)", line).group(1))
    assert size == round(CaptionLook().title_size * 1920 / 1280)
    assert size > round(CaptionLook().size * 1920 / 1280)


def test_a_title_pops_in_strongly_then_settles():
    line = _title()
    start = int(re.search(r"\\fscx(\d+)", line).group(1))
    peaks = [int(m) for m in re.findall(r"\\t\([^)]*\\fscx(\d+)", line)]
    assert start <= 70 and max(peaks) >= 130 and peaks[-1] == 100


def test_a_title_has_no_hardcoded_words_it_is_the_role_that_counts():
    assert "VICTORY" in _title("victory") and "FINALE" in _title("grand finale")
    plain = _dialogues(build_line_ass([{"text": "victory", "start": 0, "end": 2}]))[0]
    assert GOLD not in plain  # the word alone does nothing without the role or emphasis


def test_a_long_title_shrinks_to_fit_the_frame_and_keeps_every_word():
    text = "a very long title line that cannot possibly fit at the big size at all"
    line = _title(text)
    size = int(re.search(r"\\fs(\d+)", line).group(1))
    assert size < round(CaptionLook().title_size * 1920 / 1280)
    assert line.count("\\N") <= 1
    for w in text.upper().split():
        assert w in line


def test_an_unknown_role_or_position_is_an_error_not_a_silent_default():
    with pytest.raises(ValueError, match="role"):
        build_line_ass([{"text": "x", "start": 0, "end": 1, "role": "huge"}])
    for bad in ("sideways", 1.5, -0.1, True):
        with pytest.raises(ValueError, match="position"):
            build_line_ass([{"text": "x", "start": 0, "end": 1, "position": bad}])


def test_the_default_position_adds_no_placement_tag():
    for card in (
        {"text": "x", "start": 0, "end": 1},
        {"text": "x", "start": 0, "end": 1, "position": "band"},
    ):
        assert "\\pos(" not in _dialogues(build_line_ass([card]))[0]


def test_top_and_center_and_an_explicit_y_place_the_card():
    def line(position, **kw):
        card = {"text": "x", "start": 0, "end": 1, "position": position}
        return _dialogues(build_line_ass([card], play_w=1080, play_h=1920, **kw))[0]

    band = hud_safe_band().scaled(1920 / 1280)
    assert f"\\an8\\pos(540,{band.top})" in line("top")
    assert "\\an5\\pos(540,960)" in line("center")
    assert "\\an5\\pos(540,192)" in line(0.1)
    assert "\\an5\\pos(540,1728)" in line(0.9)


def test_position_works_for_a_title_too():
    assert "\\an5\\pos(540,288)" in _title(position=0.15)


def _libass_rows(tmp_path, cards, w=1080, h=1920, look=None):
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout
    if not any(len(p) > 1 and p[1] == "ass" for p in (ln.split() for ln in out.splitlines())):
        pytest.skip("ffmpeg has no ass filter")
    (tmp_path / "c.ass").write_text(
        build_line_ass(cards, play_w=w, play_h=h, look=look), encoding="utf-8"
    )
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x203040:s={w}x{h}:d=2:r=25",
         "-vf", "ass=c.ass,format=rgb24", "-ss", "1.0", "-frames:v", "1", "-f", "rawvideo", "-"],
        cwd=tmp_path, capture_output=True, check=False,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr.decode()[-300:]
    frame, bg = proc.stdout, proc.stdout[:3]
    rows = [
        y for y in range(h)
        if any(frame[(y * w + x) * 3 : (y * w + x) * 3 + 3] != bg for x in range(0, w, 2))
    ]  # fmt: skip
    gold = [
        y for y in range(h)
        if any(
            abs(frame[(y * w + x) * 3] - 255) < 12 and abs(frame[(y * w + x) * 3 + 1] - 216) < 12
            for x in range(0, w, 2)
        )
    ]  # fmt: skip
    return rows, gold


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("y", [0.12, 0.88])
def test_libass_puts_a_card_around_its_explicit_y(tmp_path, y):
    """An explicit y keeps a caption off a panel elsewhere in the frame."""
    h = 1920
    rows, _ = _libass_rows(tmp_path, [{"text": "alpha beta", "start": 0, "end": 2, "position": y}])
    assert rows and min(rows) > y * h - 160 and max(rows) < y * h + 160


def _has_font(family: str) -> bool:
    if shutil.which("fc-match") is None:
        return False
    got = subprocess.run(["fc-match", family], capture_output=True, text=True, check=False).stdout
    return family.split()[0].lower() in got.lower()


def test_title_size_is_at_least_the_old_drawtext_end_card_size():
    """The old end card was drawtext fontsize 170 on a 1080x1920 frame."""
    assert CaptionLook().title_size * 1920 / 1280 >= OLD_END_CARD_FONTSIZE


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.skipif(not _has_font("Barlow Condensed"), reason="needs Barlow Condensed (OFL)")
def test_a_title_is_at_least_as_tall_as_the_old_drawtext_end_card(tmp_path):
    """The old end card (Barlow Condensed drawtext, 1080x1920) had 120 px tall capitals."""
    card = {"text": "victory", "start": 0, "end": 2, "role": "title", "position": 0.5}
    _rows, gold = _libass_rows(tmp_path, [card], look=CaptionLook(font="Barlow Condensed"))
    assert gold and max(gold) - min(gold) + 1 >= OLD_END_CARD_CAP_PX
