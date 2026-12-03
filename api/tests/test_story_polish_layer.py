"""story/polish/layer.py: items → deduplicated full-frame states → ffconcat +
qtrle layer, zoom clips overlaid on it."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from ai_video_editor.story.polish.layer import layer_cmds, states_for, write_ffconcat
from ai_video_editor.story.polish.ops import ZoomHold
from ai_video_editor.story.polish.overlays import Item


@pytest.fixture
def red() -> Image.Image:
    return Image.new("RGBA", (10, 10), (255, 0, 0, 255))


@pytest.fixture
def blue() -> Image.Image:
    return Image.new("RGBA", (10, 10), (0, 0, 255, 255))


def test_overlapping_items_share_a_state(tmp_path, red, blue):
    items = [Item(red, None, 0, 1.0, 3.0), Item(blue, 5, 0, 2.0, 4.0)]
    states = states_for(items, 5.0, tmp_path)
    assert [(s.start, s.end) for s in states] == [
        (0.0, 1.0),
        (1.0, 2.0),
        (2.0, 3.0),
        (3.0, 4.0),
        (4.0, 5.0),
    ]
    both = Image.open(states[2].path)
    assert both.getpixel((960 - 5 + 1, 1))[0] > 200  # red, centred
    assert both.getpixel((6, 1))[2] > 200  # blue at x=5
    assert len({s.path for s in states}) == 4  # the empty state is reused at both ends
    assert states[0].path == states[-1].path


def test_sub_millisecond_segments_are_skipped(tmp_path, red):
    items = [Item(red, None, 0, 1.0, 2.0), Item(red, None, 0, 1.0004, 2.0)]
    states = states_for(items, 3.0, tmp_path)
    assert [(s.start, s.end) for s in states] == [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)]


def test_ffconcat_repeats_last_file(tmp_path, red):
    states = states_for([Item(red, None, 0, 1.0, 2.0)], 3.0, tmp_path)
    path = write_ffconcat(states, tmp_path / "c.ffconcat")
    lines = path.read_text().splitlines()
    assert lines[0] == "ffconcat version 1.0"
    assert lines[1].startswith("file '") and lines[2] == "duration 1.000"
    assert lines[-1].startswith("file '") and lines[-1] == lines[-3]


def test_zoom_clamped_to_duration(tmp_path):
    cmds, out = layer_cmds(
        tmp_path / "c.ffconcat",
        [ZoomHold(at_s=98.0, until_s=104.0)],
        Path("src.mp4"),
        100.0,
        tmp_path,
    )
    assert len(cmds) == 3
    text = cmds[0]
    assert text[text.index("-t") + 1] == "100.000" and text[-1].name == "text.mov"
    zoom = cmds[1]
    assert zoom[zoom.index("-ss") + 1] == "98.000" and zoom[zoom.index("-t") + 1] == "2.000"
    assert "crop=1370:771:215:215,scale=1920:1080" in zoom
    final = cmds[2]
    assert final[final.index("-itsoffset") + 1] == "98.000"
    graph = final[final.index("-filter_complex") + 1]
    assert "eof_action=pass" in graph
    # captions stay visible during a zoom: the text is overlaid last, on top of the zoom
    assert graph.endswith("[t1]overlay=0:0:eof_action=pass:format=auto,format=argb[layer]")
    assert graph.startswith("[0:v]split[t0][t1]")
    assert out == tmp_path / "layer.mov" and final[-1] == out


def test_no_zoom_means_two_commands(tmp_path):
    cmds, out = layer_cmds(tmp_path / "c.ffconcat", [], Path("src.mp4"), 10.0, tmp_path)
    assert len(cmds) == 2 and out == tmp_path / "layer.mov"


def test_item_bounds_with_sub_millisecond_times_still_draw(tmp_path):
    """An end card at 736.4 to a probed 743.871667 s duration must be in the last state
    (bounds are compared after the same rounding as the cuts)."""
    img = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
    items = [Item(img, 0, 0, 736.4, 743.871667), Item(img, 0, 0, 10.0004, 11.0)]
    states = states_for(items, 743.871667, tmp_path)
    drawn = [(s.start, s.end) for s in states if Image.open(s.path).getpixel((0, 0))[3] == 255]
    assert (736.4, 743.872) in drawn and (10.0, 11.0) in drawn


def test_wasted_clip_is_slowed_then_greys_at_the_horn(tmp_path):
    from ai_video_editor.story.polish.ops import Wasted

    cmds, _layer = layer_cmds(tmp_path / "c.txt", [Wasted(at_s=5.0)], Path("s.mp4"), 20.0, tmp_path)
    vf = cmds[1][cmds[1].index("-vf") + 1]
    assert vf.startswith("setpts=2.0*PTS,")  # half speed from the death on
    assert "hue=s=0:enable='gte(t,2.35)'" in vf and "noise=" in vf  # grey + grain on the horn
    assert cmds[1][cmds[1].index("-t") + 1] == "4.800"
    assert cmds[2][cmds[2].index("-itsoffset") + 1] == "5.000"
