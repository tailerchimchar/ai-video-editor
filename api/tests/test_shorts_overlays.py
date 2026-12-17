"""Shorts overlays: the KDA bar and the top title banner (flags default off).

Pure builders first, then the filter graph, apply_short_overlays (ffmpeg stubbed),
the router and one real-ffmpeg render. Words are invented placeholders.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from ai_video_editor import edits, fonts
from ai_video_editor.caption_ass import hud_safe_band
from ai_video_editor.config import settings
from ai_video_editor.kda_bar import (
    LOL_SCORE_STRIP,
    KdaBarLayout,
    kda_bar_graph,
    kda_bar_rect,
)
from ai_video_editor.short_overlays_wire import (
    GAP,
    check_short_overlays,
    title_banner_vf,
    title_bottom,
)
from ai_video_editor.title_banner import (
    TitleSpec,
    build_title_ass,
    check_title,
    split_emoji,
    title_lines,
    title_rect,
)

SPEC = TitleSpec("alpha bravo charlie? alpha ME \U0001f60e", emphasize=("bravo", "ME"))


def _dialogue(doc: str) -> str:
    return next(ln for ln in doc.splitlines() if ln.startswith("Dialogue:"))


# ---------- KDA bar (pure) ----------


def test_score_strip_is_the_measured_panel_on_720p_footage():
    s = LOL_SCORE_STRIP
    assert (round(s.x * 1280), round(s.y * 720), round(s.w * 1280), round(s.h * 720)) == (
        1028, 0, 252, 22,
    )  # fmt: skip
    assert s.x + s.w == pytest.approx(1.0)  # flush with the right edge
    assert s.crop() == "crop=iw*0.196875:ih*0.030556:iw*0.803125:ih*0.000000"


def test_bar_is_centred_even_sized_and_keeps_the_strip_aspect():
    x, y, w, h = kda_bar_rect()
    assert (x, y, w) == (60, 140, 600) and h % 2 == 0
    assert w / h == pytest.approx(LOL_SCORE_STRIP.aspect, rel=0.05)
    assert x * 2 + w == 720


def test_bar_scales_with_the_frame():
    x, y, w, _h = kda_bar_rect(1080, 1920)
    assert (x, y, w) == (90, 210, 900) and x * 2 + w == 1080


def test_bar_sits_above_the_caption_band():
    _x, y, _w, h = kda_bar_rect()
    assert y + h + GAP <= hud_safe_band().top


def test_bar_graph_crops_the_source_and_overlays_on_the_base():
    g = kda_bar_graph("src", "base", "out", layout=KdaBarLayout(width=400, top=20))
    assert g.startswith("[src]" + LOL_SCORE_STRIP.crop() + ",scale=400:")
    assert g.endswith("[base][kdabar]overlay=160:20[out]")


# ---------- title banner (pure) ----------


def test_emphasised_words_get_the_emphasis_colour_and_the_rest_stay_white():
    text = _dialogue(build_title_ass(SPEC, duration=12.0, bottom=130))
    gold, white = "\\1c&H004AD8FF&", "\\1c&H00FFFFFF&"
    assert "{" + gold + "}bravo{" + white + "}" in text
    assert "{" + gold + "}ME{" + white + "}" in text
    assert "{" + gold + "}alpha" not in text and "{" + gold + "}charlie" not in text


def test_emphasis_colour_is_configurable():
    cyan = TitleSpec("alpha ME", emphasize=("me",), emphasis_color="#00E5FF")
    assert "{\\1c&H00FFE500&}ME" in _dialogue(build_title_ass(cyan, duration=1, bottom=130))


def test_title_spans_the_whole_clip_top_centred():
    doc = build_title_ass(SPEC, duration=12.5, bottom=130)
    line = _dialogue(doc)
    assert line.startswith("Dialogue: 0,0:00:00.00,0:00:12.50,Title,")
    assert "\\an8\\pos(360,34)" in line
    assert doc.count("Dialogue:") == 1 and "PlayResX: 720" in doc


def test_emoji_is_kept_and_drawn_in_its_own_fill_colour():
    assert split_emoji("ok\U0001f60e!") == [("ok", False), ("\U0001f60e", True), ("!", False)]
    assert split_emoji("plain") == [("plain", False)]
    assert "{\\1c&H004AD8FF&}\U0001f60e{\\1c&H00FFFFFF&}" in _dialogue(
        build_title_ass(SPEC, duration=1, bottom=130)
    )


def test_braces_in_a_title_cannot_open_an_override_block():
    text = _dialogue(build_title_ass(TitleSpec("a{\\b1}b"), duration=1, bottom=130))
    assert "{\\b1}" not in text


def test_long_titles_shrink_and_wrap_but_never_drop_a_word():
    words = [
        "alpha",
        "bravo",
        "charlie",
        "delta",
        "echo",
        "foxtrot",
        "golf",
        "hotel",
        "india",
        "juliet",
    ]
    lines, size = title_lines(TitleSpec(" ".join(words)), bottom=200)
    assert [w for ln in lines for w in ln] == words and len(lines) <= 2 and size < 84


def test_title_block_stays_above_the_kda_bar_and_the_caption_band():
    for kda in (True, False):
        top, bottom = title_rect(SPEC, bottom=title_bottom(kda))
        assert top >= 0 and bottom <= title_bottom(kda)
    assert title_bottom(True) <= kda_bar_rect()[1] - GAP
    assert title_bottom(False) <= hud_safe_band().top - GAP


def test_bad_titles_are_refused():
    with pytest.raises(ValueError):
        check_title(TitleSpec("   "))
    with pytest.raises(ValueError):
        check_title(TitleSpec("alpha", emphasis_color="yellow"))


# ---------- flags and request checks ----------


def _check(**kw):
    base = {"kda_bar": False, "title": None, "game": "League of Legends",
            "kda_enabled": True, "title_enabled": True}  # fmt: skip
    check_short_overlays(**(base | kw))


def test_flags_off_refuse_by_name():
    with pytest.raises(ValueError, match="SHORTS_KDA_BAR_ENABLED"):
        _check(kda_bar=True, kda_enabled=False)
    with pytest.raises(ValueError, match="SHORTS_TITLE_BANNER_ENABLED"):
        _check(title=SPEC, title_enabled=False)


def test_empty_request_and_valorant_kda_are_refused():
    with pytest.raises(ValueError, match="nothing to draw"):
        _check()
    with pytest.raises(ValueError, match="Valorant"):
        _check(kda_bar=True, game="VALORANT")
    _check(kda_bar=True, title=SPEC)  # both on, both enabled: fine


# ---------- the HUD filter graph ----------


def test_without_overlays_the_hud_graph_is_unchanged():
    assert edits.build_hud_aspect_filter_complex("") == edits.cropped_hud_9x16()
    assert "[sl]" in edits.cropped_hud_9x16()


def test_kda_bar_replaces_the_top_right_scoreline_and_crops_the_raw_source():
    fc = edits.build_hud_aspect_filter_complex("crop=iw/2:ih/2", kda_bar=True)
    assert fc.startswith("[0:v]split=2[hudsrc][kdasrc];[hudsrc]crop=iw/2:ih/2[fx];")
    assert "[sl]" not in fc and "split=3[main][blur_src][mm]" in fc
    assert "[kdasrc]" + LOL_SCORE_STRIP.crop() in fc and fc.endswith("[out]")
    assert fc.count("[0:v]") == 1


def test_title_is_burned_last_after_the_captions():
    fc = edits.build_hud_aspect_filter_complex(
        "", caption_vf="ass='c.ass'", kda_bar=True, title_vf="ass='t.ass'"
    )
    assert fc.index("[kdabar]overlay") < fc.index("[hud]ass='c.ass'")
    assert fc.endswith("[pretitle]ass='t.ass'[out]")


# ---------- apply_short_overlays (ffmpeg stubbed) ----------


def _any_font() -> str:
    found = fonts.resolve("regular", None) or fonts.resolve("bold", None)
    if not found:
        pytest.skip("no usable font on this machine")
    return found


@pytest.fixture
def stub(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ffmpeg_path", "ffmpeg")
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "libx264")
    monkeypatch.setattr(settings, "ffmpeg_video_codec_opts", "-preset veryfast -crf 20")
    font = tmp_path / "fonts" / "Impact.ttf"
    font.parent.mkdir()
    shutil.copy(_any_font(), font)
    monkeypatch.setattr(settings, "caption_impact_font_path", str(font))
    seen: list[list[str]] = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: seen.append(cmd) or (True, None))
    return seen


def test_apply_writes_the_title_sidecar_and_one_filter_graph(stub, tmp_path):
    out = tmp_path / "o.mp4"
    ok, _ = edits.apply_short_overlays(
        "/in/src.mp4", str(out), start=10.0, end=16.0, game="League of Legends",
        kda_bar=True, title=SPEC,
    )  # fmt: skip
    assert ok
    fc = stub[0][stub[0].index("-filter_complex") + 1]
    sidecar = out.with_name("o.title.ass")
    assert sidecar.is_file() and f"ass='{sidecar.as_posix()}'" in fc
    assert "[kdasrc]" in fc and "0:00:06.00" in sidecar.read_text(encoding="utf-8")
    assert not out.with_suffix(".ass").exists()  # no captions asked for


def test_apply_with_captions_burns_both_sidecars(stub, tmp_path):
    out = tmp_path / "o.mp4"
    seg = {"start_seconds": 11.0, "end_seconds": 12.0, "text": "alpha bravo",
           "words": [{"word": "alpha", "start": 11.0, "end": 11.5},
                     {"word": "bravo", "start": 11.5, "end": 12.0}]}  # fmt: skip
    edits.apply_short_overlays(
        "/in/src.mp4", str(out), start=10.0, end=16.0, title=SPEC,
        segments=[seg], caption_style="pop",
    )  # fmt: skip
    fc = stub[0][stub[0].index("-filter_complex") + 1]
    assert out.with_suffix(".ass").is_file() and "[hud]ass=" in fc and "[pretitle]ass=" in fc
    assert "[sl]" in fc  # no KDA bar asked: the usual scoreline stays


def test_title_sidecar_uses_the_vertical_frame(stub, tmp_path):
    vf = title_banner_vf(SPEC, duration=3, out_path=str(tmp_path / "x.mp4"), kda_bar=False)
    assert vf.startswith("ass='")
    assert "PlayResY: 1280" in (tmp_path / "x.title.ass").read_text(encoding="utf-8")


# ---------- router ----------


def _payload(asset, **kw):
    return {"asset_id": asset["id"], "start_seconds": 0.0, "end_seconds": 5.0, **kw}


@pytest.fixture
def flags_on(monkeypatch):
    monkeypatch.setattr(settings, "hud_aspect_enabled", True)
    monkeypatch.setattr(settings, "shorts_kda_bar_enabled", True)
    monkeypatch.setattr(settings, "shorts_title_banner_enabled", True)


def test_router_refuses_while_the_flags_are_off(client, asset, monkeypatch):
    monkeypatch.setattr(settings, "hud_aspect_enabled", True)
    monkeypatch.setattr(settings, "shorts_kda_bar_enabled", False)
    monkeypatch.setattr(settings, "shorts_title_banner_enabled", False)
    r = client.post("/api/v1/edit/short_overlays", json=_payload(asset, kda_bar=True))
    assert r.status_code == 400 and "SHORTS_KDA_BAR_ENABLED" in r.json()["detail"]
    r = client.post("/api/v1/edit/short_overlays", json=_payload(asset, title="alpha"))
    assert r.status_code == 400 and "SHORTS_TITLE_BANNER_ENABLED" in r.json()["detail"]


def test_router_refuses_a_bad_colour_and_the_line_caption_style(client, asset, flags_on):
    r = client.post(
        "/api/v1/edit/short_overlays", json=_payload(asset, title="a", emphasis_color="gold")
    )
    assert r.status_code == 400
    settings.caption_ass_enabled = True
    try:
        r = client.post(
            "/api/v1/edit/short_overlays", json=_payload(asset, kda_bar=True, caption_style="line")
        )
    finally:
        settings.caption_ass_enabled = False
    assert r.status_code == 400


def test_router_passes_the_overlays_down(client, asset, poll, flags_on, monkeypatch):
    seen: dict = {}
    monkeypatch.setattr(
        "ai_video_editor.routers.edits.apply_short_overlays",
        lambda *a, **kw: seen.update(kw) or (True, None),
    )
    body = _payload(asset, kda_bar=True, title="alpha ME", emphasize=["ME"],
                    emphasis_color="#00E5FF")  # fmt: skip
    r = client.post("/api/v1/edit/short_overlays", json=body)
    assert r.status_code == 200
    assert poll(client, r.json()["job_id"])["status"] == "completed"
    assert seen["kda_bar"] is True and seen["caption_style"] is None
    assert seen["title"] == TitleSpec("alpha ME", ("ME",), "#00E5FF")


def test_the_effect_is_in_the_registry_and_the_arsenal():
    from ai_video_editor.registry import REGISTRY, render_arsenal_md

    assert REGISTRY["short_overlays"].mcp_tool == "short_overlays_clip"
    assert "short_overlays_clip" in render_arsenal_md()


# ---------- real ffmpeg ----------


def _has_filter(name: str) -> bool:
    if shutil.which("ffmpeg") is None:
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout
    return any(len(p) > 1 and p[1] == name for p in (ln.split() for ln in out.splitlines()))


def _frame(path: Path, t: float) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(1280, 720, 3).astype(int)


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(not _has_filter("ass"), reason="needs ffmpeg with ass")
def test_render_puts_the_strip_top_centre_and_the_title_above_it(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "libx264")
    font = tmp_path / "fonts" / "Impact.ttf"
    font.parent.mkdir()
    shutil.copy(_any_font(), font)
    monkeypatch.setattr(settings, "caption_impact_font_path", str(font))
    src = tmp_path / "src.mp4"
    # grey 720p footage with a pure red "score strip" where League draws it
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x404040:s=1280x720:r=10:d=2",
         "-vf", "drawbox=x=1028:y=0:w=252:h=22:color=red:t=fill",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)],
        check=True, capture_output=True,
    )  # fmt: skip
    out = tmp_path / "out.mp4"
    ok, err = edits.apply_short_overlays(
        str(src), str(out), start=0.0, end=2.0, game="League of Legends", kda_bar=True,
        title=TitleSpec("ALPHA BRAVO", emphasize=("bravo",)),
    )  # fmt: skip
    assert ok, err
    f = _frame(out, 1.0)
    x, y, w, h = kda_bar_rect()
    bar = f[y + 4 : y + h - 4, x + 8 : x + w - 8]
    assert (bar[..., 0] > 150).mean() > 0.9 and (bar[..., 1] < 90).mean() > 0.9  # red, filled
    top_right = f[112:190, 664:700]  # right of the bar, where the old scoreline sat
    assert (top_right[..., 0] - top_right[..., 1] > 100).mean() < 0.02  # old scoreline gone
    title_rows = np.where((f[: y - 2].max(axis=2) > 230).any(axis=1))[0]
    assert title_rows.size and title_rows.min() >= 20  # white title, above the bar
    gold = (f[:y, :, 0] > 200) & (f[:y, :, 1] > 170) & (f[:y, :, 2] < 120)
    assert gold.sum() > 50  # the emphasised word
