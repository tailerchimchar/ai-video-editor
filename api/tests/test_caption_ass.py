"""Word-by-word ASS captions (pop + karaoke). Pure: strings in, string out.

Words are invented placeholders; no real transcript text lives here.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess

import pytest

from ai_video_editor import edits
from ai_video_editor.caption_ass import (
    CaptionLook,
    SafeBand,
    build_caption_ass,
    group_words,
    hud_safe_band,
    layout_lines,
    words_from_segments,
)

WORDS = [
    {"word": "alpha", "start": 10.00, "end": 10.30},
    {"word": "beta", "start": 10.30, "end": 10.60},
    {"word": "gamma", "start": 10.60, "end": 11.00},
    {"word": "delta", "start": 11.10, "end": 11.40},
    {"word": "omega", "start": 11.40, "end": 11.80},
]


def _dialogues(doc: str) -> list[str]:
    return [ln for ln in doc.splitlines() if ln.startswith("Dialogue:")]


def _time(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def _span(line: str) -> tuple[float, float]:
    parts = line.split(",", 9)
    return _time(parts[1]), _time(parts[2])


# ---------- grouping ----------


def test_groups_are_three_words_at_most():
    groups = group_words(WORDS)
    assert [[w["word"] for w in g] for g in groups] == [
        ["alpha", "beta", "gamma"],
        ["delta", "omega"],
    ]


def test_a_long_pause_starts_a_new_group():
    words = [
        {"word": "one", "start": 0.0, "end": 0.2},
        {"word": "two", "start": 2.0, "end": 2.2},
    ]
    assert len(group_words(words)) == 2


def test_blank_words_are_dropped_and_input_is_not_mutated():
    words = [{"word": " ", "start": 0, "end": 1}, {"word": "ok", "start": 1, "end": 2}]
    before = [dict(w) for w in words]
    assert [[w["word"] for w in g] for g in group_words(words)] == [["ok"]]
    assert words == before


def test_words_from_segments_uses_word_timings_or_even_split():
    segs = [
        {
            "start_seconds": 5.0,
            "end_seconds": 6.0,
            "text": "red blue",
            "words": [
                {"word": "red", "start": 5.0, "end": 5.4},
                {"word": "blue", "start": 5.5, "end": 6.0},
            ],
        },
        {"start_seconds": 8.0, "end_seconds": 9.0, "text": "one two"},
    ]
    out = words_from_segments(segs)
    assert [w["word"] for w in out] == ["red", "blue", "one", "two"]
    assert out[2] == {"word": "one", "start": 8.0, "end": 8.5}


# ---------- safe band ----------


def test_safe_band_sits_below_the_scoreline_and_above_the_minimap():
    band = hud_safe_band()
    _x, sy, _w, sh = edits.lol_scoreline_overlay_rect()
    assert band.top >= sy + sh
    # minimap: 240 px square, bottom-right, 40 px up from the bottom edge
    assert band.bottom <= 1280 - 40 - 240
    assert band.top < band.bottom


def test_minimap_geometry_this_module_assumes_is_still_what_the_layout_draws():
    graph = edits.cropped_hud_9x16()
    assert "scale=240:240" in graph and "overlay=W-w-16:H-h-40" in graph


def test_safe_band_follows_zoom_out():
    assert hud_safe_band(zoom_out=1.2).top != hud_safe_band(zoom_out=1.9).top


# ---------- layout ----------


def test_short_group_stays_on_one_line_at_full_size():
    lines, size = layout_lines(["go", "now"], max_width=600, base_size=64, max_height=300)
    assert lines == [["go", "now"]] and size == 64


def test_wide_group_wraps_to_two_balanced_lines():
    words = ["extraordinarily", "long", "caption"]
    lines, _ = layout_lines(words, max_width=520, base_size=64, max_height=300)
    assert len(lines) == 2
    assert [w for line in lines for w in line] == words


def test_a_two_line_wrap_prefers_breaking_at_punctuation():
    words = ["LEVEL", "1.", "I", "DIED", "FIRST."]
    lines, _ = layout_lines(words, max_width=330, base_size=80, max_height=300)
    assert lines == [["LEVEL", "1."], ["I", "DIED", "FIRST."]]


def test_punctuation_break_is_skipped_when_it_leaves_a_lopsided_wrap():
    words = ["ok.", "this", "is", "a", "much", "longer", "second", "half", "here"]
    lines, _ = layout_lines(words, max_width=560, base_size=64, max_height=300)
    assert lines[0] != ["ok."]


def test_never_more_than_two_lines_and_never_drops_a_word():
    words = ["supercalifragilistic", "expialidocious", "pneumonoultra"]
    lines, size = layout_lines(words, max_width=300, base_size=64, max_height=300)
    assert len(lines) <= 2
    assert [w for line in lines for w in line] == words
    assert size <= 64


def test_layout_respects_the_band_height():
    _lines, size = layout_lines(["aaa", "bbb", "ccc"], max_width=100, base_size=200, max_height=120)
    assert size * 1.2 * 2 <= 120 + 1


# ---------- the document ----------


def test_pop_makes_one_event_per_word_each_showing_the_whole_group():
    doc = build_caption_ass(WORDS, preset="pop")
    lines = _dialogues(doc)
    assert len(lines) == 5
    first = lines[0]
    for w in ("ALPHA", "BETA", "GAMMA"):
        assert w in first
    assert "\\fscx" in first  # the pop scale tag
    assert "Style: Pop" in doc


def test_pop_highlights_only_the_active_word():
    doc = build_caption_ass(WORDS, preset="pop")
    second = _dialogues(doc)[1]
    # the gold override appears once, in front of BETA
    assert second.count("&H004AD8FF&") == 1
    assert re.search(r"&H004AD8FF&[^}]*\}BETA", second)


def test_karaoke_makes_one_event_per_group_with_k_tags():
    doc = build_caption_ass(WORDS, preset="karaoke")
    lines = _dialogues(doc)
    assert len(lines) == 2
    assert lines[0].count("\\kf") == 3
    assert "Style: Karaoke" in doc


def test_karaoke_durations_add_up_to_the_event_length():
    doc = build_caption_ass(WORDS, preset="karaoke", lead_s=0.0, hold_s=0.0)
    line = _dialogues(doc)[0]
    start, end = _span(line)
    total_cs = sum(int(n) for n in re.findall(r"\\kf(\d+)", line))
    assert abs(total_cs / 100 - (end - start)) <= 0.02


def test_times_are_clip_relative_and_lead_shifts_them_earlier():
    doc = build_caption_ass(WORDS, preset="pop", clip_start=9.0, lead_s=0.05)
    start, _ = _span(_dialogues(doc)[0])
    assert start == pytest.approx(0.95, abs=0.011)


def test_words_before_the_clip_start_never_go_negative():
    doc = build_caption_ass(WORDS, preset="pop", clip_start=10.2, lead_s=0.05)
    for line in _dialogues(doc):
        a, b = _span(line)
        assert a >= 0 and b > a


def test_events_never_overlap_inside_a_group_and_cover_it_without_gaps():
    doc = build_caption_ass(WORDS, preset="pop")
    spans = [_span(ln) for ln in _dialogues(doc)][:3]
    for (_, end), (nxt_start, _) in itertools.pairwise(spans):
        assert end == pytest.approx(nxt_start, abs=0.011)


def test_caption_margin_keeps_the_text_inside_the_safe_band():
    band = hud_safe_band()
    doc = build_caption_ass(WORDS, preset="pop")
    style = next(ln for ln in doc.splitlines() if ln.startswith("Style: Pop"))
    margin_v = int(style.split(",")[-2])
    assert 1280 - margin_v == band.bottom


def test_custom_band_and_frame_are_honoured():
    band = SafeBand(top=100, bottom=500)
    doc = build_caption_ass(WORDS, preset="pop", play_w=1080, play_h=1920, band=band)
    assert "PlayResX: 1080" in doc and "PlayResY: 1920" in doc
    style = next(ln for ln in doc.splitlines() if ln.startswith("Style: Pop"))
    assert int(style.split(",")[-2]) == 1920 - 500


def test_unknown_preset_is_a_clear_error():
    with pytest.raises(ValueError, match="preset"):
        build_caption_ass(WORDS, preset="sparkle")


def test_no_words_gives_a_valid_document_with_no_events():
    doc = build_caption_ass([], preset="pop")
    assert doc.startswith("[Script Info]") and _dialogues(doc) == []


def test_override_braces_in_words_cannot_inject_tags():
    words = [{"word": "{\\fs999}x", "start": 0.0, "end": 0.5}]
    doc = build_caption_ass(words, preset="karaoke")
    assert "fs999" not in doc.replace("(/fs999)", "")


def test_output_is_deterministic():
    assert build_caption_ass(WORDS, preset="pop") == build_caption_ass(WORDS, preset="pop")


def test_new_flags_exist_and_default_off():
    from ai_video_editor.config import Settings

    for name in ("caption_ass_enabled", "text_cards_enabled"):
        assert Settings.model_fields[name].default is False


# ---------- real libass render (skipped without ffmpeg's ass filter) ----------


def _has_ass_filter() -> bool:
    if shutil.which("ffmpeg") is None:
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout
    return any(len(p) > 1 and p[1] == "ass" for p in (ln.split() for ln in out.splitlines()))


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(not _has_ass_filter(), reason="needs ffmpeg with the ass filter")
@pytest.mark.parametrize("preset", ["pop", "karaoke"])
def test_libass_draws_captions_only_inside_the_safe_band(tmp_path, preset):
    """The document is accepted by libass and keeps clear of HUD top and minimap."""
    words = [
        {"word": "alpha", "start": 0.0, "end": 0.4},
        {"word": "beta", "start": 0.4, "end": 0.8},
        {"word": "gamma", "start": 0.8, "end": 1.2},
    ]
    ass = tmp_path / "c.ass"
    ass.write_text(build_caption_ass(words, preset=preset), encoding="utf-8")
    w, h = 720, 1280
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x203040:s={w}x{h}:d=1:r=25",
            "-vf", f"ass={ass.name},format=rgb24", "-ss", "0.5", "-frames:v", "1",
            "-f", "rawvideo", "-",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr.decode()[-300:]
    frame = proc.stdout
    assert len(frame) == w * h * 3
    bg = frame[:3]  # a corner pixel: yuv->rgb makes the exact bytes inexact
    rows = [
        y
        for y in range(h)
        if any(frame[(y * w + x) * 3 : (y * w + x) * 3 + 3] != bg for x in range(w))
    ]
    band = hud_safe_band()
    assert rows, "no caption pixels were drawn"
    assert min(rows) >= band.top
    assert max(rows) < 0.70 * h  # clear of the game's own bottom bar, and the minimap above it


# ---------- v2: band height, punctuation grouping, emphasis, box look ----------


def test_band_bottom_sits_at_65_to_70_percent_of_the_frame():
    band = hud_safe_band()
    assert 0.65 * 1280 <= band.bottom <= 0.70 * 1280


def test_band_is_still_clear_of_the_scoreline_and_minimap_at_every_zoom():
    for z in (1.0, 1.2, 1.44, 1.9):
        band = hud_safe_band(zoom_out=z)
        _x, sy, _w, sh = edits.lol_scoreline_overlay_rect(z)
        assert band.top >= sy + sh and band.bottom <= 1280 - 40 - 240
        assert band.top < band.bottom


def _w(text, start):
    return {"word": text, "start": start, "end": start + 0.2}


def test_sentence_end_closes_a_group_even_when_it_is_short():
    words = [_w("so", 0.0), _w("done.", 0.2), _w("next", 0.4), _w("one", 0.6)]
    assert [[w["word"] for w in g] for g in group_words(words)] == [
        ["so", "done."],
        ["next", "one"],
    ]


def test_comma_and_other_clause_marks_close_a_group():
    words = [_w("well,", 0.0), _w("maybe", 0.2), _w("later;", 0.4), _w("ok", 0.6)]
    assert [[w["word"] for w in g] for g in group_words(words)] == [
        ["well,"],
        ["maybe", "later;"],
        ["ok"],
    ]


def test_closing_quotes_and_brackets_do_not_hide_the_punctuation():
    words = [_w('"stop."', 0.0), _w("go", 0.2)]
    assert len(group_words(words)) == 2


def test_no_punctuation_still_falls_back_to_the_size_cap():
    words = [_w(t, i * 0.2) for i, t in enumerate(["a", "b", "c", "d", "e", "f", "g"])]
    assert [len(g) for g in group_words(words)] == [3, 3, 1]


def test_numbers_with_inner_dots_or_slashes_do_not_split():
    words = [_w("3.5", 0.0), _w("12/3/12", 0.2), _w("ok", 0.4)]
    assert len(group_words(words)) == 1


# ----- emphasis (data-driven) -----

GOLD_FIRST = "&H004AD8FF&"


def test_emphasis_set_marks_matching_words_gold_and_larger_in_pop():
    words = [_w("the", 0.0), _w("VICTORY!", 0.2), _w("now", 0.4)]
    doc = build_caption_ass(words, preset="pop", emphasis={"victory"})
    first = _dialogues(doc)[0]  # "the" is active; VICTORY is emphasised but not active
    assert re.search(r"\\1c&H004AD8FF&\\fscx125\\fscy125\}VICTORY!", first)


def test_emphasis_flag_on_the_word_works_without_a_set():
    words = [{**_w("big", 0.0), "emphasis": True}, _w("moment", 0.2)]
    doc = build_caption_ass(words, preset="pop")
    assert "\\fscx125" in _dialogues(doc)[1]


def test_no_emphasis_data_means_no_emphasis_tags_and_nothing_is_hardcoded():
    words = [_w("victory", 0.0), _w("now", 0.2)]
    doc = build_caption_ass(words, preset="pop")
    assert "\\fscx125" not in doc


def test_emphasis_matching_ignores_case_and_punctuation():
    words = [_w("Victory!", 0.0), _w("go", 0.2)]
    doc = build_caption_ass(words, preset="pop", emphasis=["VICTORY"])
    assert "\\fscx125" in _dialogues(doc)[0]  # "Victory!" closes its own group


def test_an_active_emphasised_word_pops_from_its_larger_size():
    words = [{**_w("boom", 0.0), "emphasis": True}]
    doc = build_caption_ass(words, preset="pop")
    assert re.search(r"\\fscx125\\fscy125\\t\(0,\d+,\\fscx14\d\\fscy14\d\)", _dialogues(doc)[0])


def test_karaoke_marks_emphasised_words_larger():
    words = [_w("win", 0.0), {**_w("VICTORY", 0.2), "emphasis": True}]
    line = _dialogues(build_caption_ass(words, preset="karaoke"))[0]
    assert re.search(r"\\kf\d+\\fscx125\\fscy125\}VICTORY\{\\fscx100\\fscy100\}", line)


def test_emphasised_words_are_given_room_when_wrapping():
    plain, _ = layout_lines(["aaaa", "bbbb"], max_width=330, base_size=64, max_height=300)
    wide, _ = layout_lines(
        ["aaaa", "bbbb"], max_width=330, base_size=64, max_height=300, scales=[1.5, 1.5]
    )
    assert len(plain) == 1 and len(wide) == 2


# ----- look -----


def test_box_look_uses_an_opaque_box_style_with_translucent_black():
    doc = build_caption_ass(WORDS, preset="pop", look=CaptionLook(box=True))
    style = next(ln for ln in doc.splitlines() if ln.startswith("Style: Pop")).split(",")
    assert style[15] == "3"  # BorderStyle: opaque box
    assert style[5].startswith("&H") and style[5][2:4] not in ("00", "FF")  # translucent


def test_outline_look_is_the_default_border_style_when_box_is_off():
    doc = build_caption_ass(WORDS, preset="pop", look=CaptionLook(box=False))
    style = next(ln for ln in doc.splitlines() if ln.startswith("Style: Pop")).split(",")
    assert style[15] == "1"
