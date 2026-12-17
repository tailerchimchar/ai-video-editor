"""ASS building blocks: pure string helpers, no ffmpeg, no files."""

from __future__ import annotations

import pytest

from ai_video_editor.ass_core import (
    AssEvent,
    AssStyle,
    ass_color,
    escape_text,
    fmt_time,
    render_ass,
)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0:00:00.00"),
        (1.234, "0:00:01.23"),
        (59.999, "0:01:00.00"),
        (3661.5, "1:01:01.50"),
        (-2.0, "0:00:00.00"),
    ],
)
def test_fmt_time_is_centiseconds_and_never_negative(seconds, expected):
    assert fmt_time(seconds) == expected


def test_ass_color_is_bgr_with_inverted_alpha():
    assert ass_color("#FFD84A") == "&H004AD8FF"
    assert ass_color("#000000", alpha=0.5) == "&H80000000"
    assert ass_color("ffffff") == "&H00FFFFFF"


def test_ass_color_rejects_garbage():
    with pytest.raises(ValueError):
        ass_color("gold")


def test_escape_text_blocks_override_injection():
    out = escape_text("a {\\fs99} b\\Nc")
    assert "{" not in out and "}" not in out and "\\" not in out


def test_escape_text_turns_newlines_into_ass_breaks():
    assert escape_text("one\ntwo") == "one\\Ntwo"


def test_render_ass_has_sections_resolution_and_one_line_per_item():
    style = AssStyle(name="Pop", font="Impact", size=64)
    ev = [
        AssEvent(start=2.0, end=3.0, style="Pop", text="late"),
        AssEvent(start=0.5, end=1.0, style="Pop", text="early"),
    ]
    doc = render_ass(720, 1280, [style], ev)
    assert doc.startswith("[Script Info]")
    assert "PlayResX: 720" in doc and "PlayResY: 1280" in doc
    assert "[V4+ Styles]" in doc and "[Events]" in doc
    assert doc.count("\nStyle: ") == 1
    assert doc.count("\nDialogue: ") == 2
    # events come out in time order whatever order they went in
    assert doc.index("early") < doc.index("late")
    assert "Dialogue: 0,0:00:00.50,0:00:01.00,Pop,,0,0,0,,early" in doc


def test_render_ass_is_deterministic():
    style = AssStyle(name="S", font="Impact", size=50)
    ev = [AssEvent(start=0, end=1, style="S", text="x")]
    assert render_ass(720, 1280, [style], ev) == render_ass(720, 1280, [style], ev)


def test_style_can_ask_for_a_translucent_box():
    style = AssStyle(name="Box", font="Impact", size=50, border_style=3, outline_alpha=0.55)
    fields = style.line().split(",")
    assert fields[15] == "3" and fields[5] == "&H8C000000"


def test_style_defaults_stay_outline_and_opaque():
    fields = AssStyle(name="S", font="Impact", size=50).line().split(",")
    assert fields[15] == "1" and fields[5] == "&H00000000"
