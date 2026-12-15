"""Wiring the ASS caption path into apply_caption (flag CAPTION_ASS_ENABLED, default off).

Two halves: (1) flag-off parity, the legacy drawtext output must not move by a byte;
(2) the new pop/karaoke path. Words are invented placeholders.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from ai_video_editor import edits, fonts
from ai_video_editor.caption_ass import hud_safe_band
from ai_video_editor.caption_ass_wire import (
    ass_caption_vf,
    ass_filter,
    check_ass_style,
    check_card_options,
    face_family,
    fonts_dir_and_family,
    with_card_defaults,
)
from ai_video_editor.config import settings

SEGS = [
    {"start_seconds": 12.0, "end_seconds": 13.5, "text": "alpha beta gamma"},
    {"start_seconds": 14.0, "end_seconds": 15.0, "text": "delta", "style": {"preset": "tiktok"}},
]

GOLDEN_PLAIN = (
    "drawtext=fontfile='/fonts/Test.ttf':text='alpha beta gamma':fontsize=36:fontcolor=white:"
    "borderw=4:bordercolor=black:x=(w-text_w)/2:y=h-th-60:enable='between(t,2.00,3.50)',"
    "drawtext=fontfile='/fonts/Test.ttf':text='delta':fontsize=80:fontcolor=white:borderw=6:"
    "bordercolor=black:x=(w-text_w)/2:y=h/8:enable='between(t,4.00,5.00)'"
)
GOLDEN_SCALED = (
    "drawtext=fontfile='/fonts/Test.ttf':text='alpha beta gamma':fontsize=43:fontcolor=white:"
    "borderw=4:bordercolor=black:x=(w-text_w)/2:y=h-th-60:enable='between(t,2.00,3.50)',"
    "drawtext=fontfile='/fonts/Test.ttf':text='delta':fontsize=95:fontcolor=white:borderw=6:"
    "bordercolor=black:x=(w-text_w)/2:y=h/8:enable='between(t,4.00,5.00)'"
)
_TAIL = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", "/out/o.mp4",
]  # fmt: skip
GOLDEN_CMD_169 = [
    "ffmpeg",
    "-y",
    "-ss",
    "10.0",
    "-i",
    "/in/src.mp4",
    "-t",
    "6.0",
    "-vf",
    GOLDEN_PLAIN,
    *_TAIL,
]
GOLDEN_CMD_916 = [
    "ffmpeg", "-y", "-ss", "10.0", "-i", "/in/src.mp4", "-t", "6.0", "-vf",
    GOLDEN_PLAIN + ",crop=ih*9/16:ih:(iw-ih*9/16)/2:0,scale=720:1280", *_TAIL,
]  # fmt: skip
GOLDEN_HUD_FC = (
    "[0:v]split=4[main][blur_src][sl][mm];[main]crop=ih*9/16*1.4400:ih:(iw-ih*9/16*1.4400)/2:0,"
    "scale=720:-2:flags=lanczos,setsar=1[fg];[blur_src]scale=720:1280:"
    "force_original_aspect_ratio=increase:flags=lanczos,crop=720:1280,boxblur=luma_radius=25:"
    "luma_power=2,setsar=1[bg];[bg][fg]overlay=(W-w)/2:(H-h)/2[main_composed];"
    "[sl]crop=iw*0.22:ih*0.10:iw*0.78:ih*0.005,scale=320:-1:flags=lanczos,setsar=1[sls];"
    "[mm]crop=ih*0.22:ih*0.22:iw-ih*0.23:ih*0.77,scale=240:240:flags=lanczos,setsar=1[mms];"
    "[main_composed][sls]overlay=W-w-16:110[step1];[step1][mms]overlay=W-w-16:H-h-40[hud];"
    "[hud]" + GOLDEN_PLAIN.replace("y=h/8", "y=40").replace("y=h-th-60", "y=40") + "[out]"
)
GOLDEN_CMD_HUD = [
    "ffmpeg", "-y", "-ss", "10.0", "-i", "/in/src.mp4", "-t", "6.0",
    "-filter_complex", GOLDEN_HUD_FC, "-map", "[out]", "-map", "0:a?", *_TAIL,
]  # fmt: skip


@pytest.fixture
def legacy_settings(monkeypatch):
    monkeypatch.setattr(settings, "ffmpeg_path", "ffmpeg")
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "libx264")
    monkeypatch.setattr(settings, "ffmpeg_video_codec_opts", "-preset veryfast -crf 20")
    monkeypatch.setattr(settings, "caption_font_path", "/fonts/Test.ttf")


@pytest.fixture
def argv(monkeypatch, legacy_settings):
    seen: list[list[str]] = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: seen.append(cmd) or (True, None))
    return seen


# ---------- flag-off parity: nothing in the legacy path may move ----------


def test_caption_filters_golden_strings_are_unchanged(legacy_settings):
    assert edits.caption_filters(SEGS, 10.0) == GOLDEN_PLAIN
    scaled = edits.caption_filters(
        SEGS, 10.0, output_height=1280, output_width=720, scale_enabled=True
    )
    assert scaled == GOLDEN_SCALED


@pytest.mark.parametrize("extra", [{}, {"ass_style": None}])
@pytest.mark.parametrize(
    ("aspect", "golden"),
    [("16:9", GOLDEN_CMD_169), ("9:16", GOLDEN_CMD_916), ("9:16_hud", GOLDEN_CMD_HUD)],
)
def test_apply_caption_command_is_byte_identical_with_the_new_path_off(argv, aspect, golden, extra):
    edits.apply_caption(
        "/in/src.mp4", "/out/o.mp4", start=10.0, end=16.0, segments=SEGS, aspect=aspect,
        game="League of Legends", **extra,
    )  # fmt: skip
    assert argv == [golden]


# ---------- style gate ----------


def test_default_style_means_the_legacy_path():
    for style in (None, "", "default"):
        assert check_ass_style(style, "9:16", enabled=False) is None


def test_pop_with_the_flag_off_is_refused_by_name():
    with pytest.raises(ValueError, match="CAPTION_ASS_ENABLED"):
        check_ass_style("pop", "9:16", enabled=False)


def test_unknown_style_and_horizontal_aspect_are_refused():
    with pytest.raises(ValueError, match="style"):
        check_ass_style("sparkle", "9:16", enabled=True)
    with pytest.raises(ValueError, match="9:16"):
        check_ass_style("pop", "16:9", enabled=True)


@pytest.mark.parametrize("style", ["pop", "karaoke", "line"])
@pytest.mark.parametrize("aspect", ["9:16", "9:16_hud"])
def test_enabled_vertical_styles_pass(style, aspect):
    assert check_ass_style(style, aspect, enabled=True) == style


# ---------- filter string and font folder ----------


def test_ass_filter_quotes_and_escapes_like_the_other_font_paths():
    f = ass_filter("C:\\work\\out\\c.ass", "C:\\Windows\\Fonts")
    assert f == "ass='C\\:/work/out/c.ass':fontsdir='C\\:/Windows/Fonts'"


def test_fonts_dir_is_the_impact_fonts_folder(monkeypatch, tmp_path):
    font = tmp_path / "Anton-Regular.ttf"
    shutil.copy(_any_font(), font)
    monkeypatch.setattr(settings, "caption_impact_font_path", str(font))
    folder, family = fonts_dir_and_family()
    assert folder == str(tmp_path) and family


def test_fonts_dir_falls_back_to_the_caption_font_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(fonts, "resolve", lambda *a, **k: None)
    monkeypatch.setattr(settings, "caption_font_path", str(tmp_path / "arial.ttf"))
    folder, family = fonts_dir_and_family()
    assert folder == str(tmp_path) and family == "Impact"


def _any_font() -> str:
    found = fonts.resolve("regular", None) or fonts.resolve("bold", None)
    if not found:
        pytest.skip("no usable font on this machine")
    return found


# ---------- the new path through apply_caption (ffmpeg stubbed) ----------


@pytest.fixture
def ass_on(monkeypatch, legacy_settings, tmp_path):
    font = tmp_path / "fonts" / "Impact.ttf"
    font.parent.mkdir()
    shutil.copy(_any_font(), font)
    monkeypatch.setattr(settings, "caption_impact_font_path", str(font))
    return tmp_path


def _words_segments():
    return [
        {
            "start_seconds": 12.0,
            "end_seconds": 13.0,
            "text": "alpha beta gamma",
            "words": [
                {"word": "alpha", "start": 12.0, "end": 12.3},
                {"word": "beta", "start": 12.3, "end": 12.6},
                {"word": "gamma", "start": 12.6, "end": 13.0},
            ],
        }
    ]


def test_hud_path_adds_the_ass_filter_after_the_layout_and_writes_the_sidecar(argv, ass_on):
    out = ass_on / "o.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=_words_segments(),
        aspect="9:16_hud", game="League of Legends", ass_style="pop",
    )  # fmt: skip
    fc = argv[0][argv[0].index("-filter_complex") + 1]
    assert "[hud]ass='" in fc and "drawtext" not in fc and fc.endswith("[out]")
    sidecar = out.with_suffix(".ass")
    assert sidecar.is_file()
    text = sidecar.read_text(encoding="utf-8")
    assert "Dialogue:" in text and "ALPHA" in text
    assert f"ass='{sidecar.as_posix()}'" in fc and f"fontsdir='{ass_on / 'fonts'}'" in fc


def test_plain_vertical_path_runs_ass_after_the_crop_so_it_sees_720x1280(argv, ass_on):
    out = ass_on / "o.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=_words_segments(),
        aspect="9:16", ass_style="karaoke",
    )  # fmt: skip
    vf = argv[0][argv[0].index("-vf") + 1]
    assert vf.index("scale=720:1280") < vf.index("ass=")
    assert "Style: Karaoke" in out.with_suffix(".ass").read_text(encoding="utf-8")


def test_ass_vf_helper_uses_clip_relative_times(ass_on):
    vf = ass_caption_vf(
        _words_segments(), preset="pop", clip_start=10.0, out_path=str(ass_on / "x.mp4")
    )
    assert vf.startswith("ass='")
    first = next(
        ln for ln in (ass_on / "x.ass").read_text(encoding="utf-8").splitlines()
        if ln.startswith("Dialogue:")
    )  # fmt: skip
    assert first.split(",")[1] == "0:00:01.96"  # 12.0 - 10.0 - 0.04 lead


# ---------- router ----------


def _payload(asset, **kw):
    return {
        "asset_id": asset["id"],
        "start_seconds": 0.0,
        "end_seconds": 5.0,
        "aspect": "9:16",
        **kw,
    }


def test_router_refuses_pop_while_the_flag_is_off(client, asset, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", False)
    r = client.post("/api/v1/edit/caption", json=_payload(asset, style="pop"))
    assert r.status_code == 400 and "CAPTION_ASS_ENABLED" in r.json()["detail"]


def test_router_refuses_pop_on_16_9(client, asset, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", True)
    r = client.post("/api/v1/edit/caption", json=_payload(asset, style="pop", aspect="16:9"))
    assert r.status_code == 400


def _capture(monkeypatch):
    seen: dict = {}

    def fake(*args, **kwargs):
        seen.update(kwargs)
        return True, None

    monkeypatch.setattr("ai_video_editor.routers.edits.apply_caption", fake)
    return seen


def test_router_passes_the_style_when_enabled(client, asset, poll, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", True)
    seen = _capture(monkeypatch)
    r = client.post("/api/v1/edit/caption", json=_payload(asset, style="pop", text="alpha beta"))
    assert r.status_code == 200
    poll(client, r.json()["job_id"])
    assert seen["ass_style"] == "pop"


def test_router_without_a_style_calls_apply_caption_exactly_as_before(
    client, asset, poll, monkeypatch
):
    seen = _capture(monkeypatch)
    r = client.post("/api/v1/edit/caption", json=_payload(asset, text="alpha beta"))
    poll(client, r.json()["job_id"])
    assert seen.get("ass_style") is None
    assert seen.get("ass_emphasis") is None
    assert set(seen) == {
        "start", "end", "segments", "aspect", "game", "scale_enabled", "ass_style", "ass_emphasis",
    }  # fmt: skip


# ---------- real ffmpeg ----------


def _has_filter(name: str) -> bool:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout
    return any(len(p) > 1 and p[1] == name for p in (ln.split() for ln in out.splitlines()))


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    j = json.loads(out)
    return {"w": j["streams"][0]["width"], "h": j["streams"][0]["height"],
            "dur": float(j["format"]["duration"])}  # fmt: skip


def _make_source(path: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=10:d=2",
         "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(path)],
        check=True, capture_output=True,
    )  # fmt: skip


def _frame(path: Path, t: float, w: int = 720, h: int = 1280) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).astype(int)


def _framemd5(path: Path) -> str:
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return "\n".join(
        ln.rsplit(",", 1)[-1].strip() for ln in out.splitlines() if not ln.startswith("#")
    )


need_ffmpeg = pytest.mark.skipif(
    not (_has_filter("drawtext") and _has_filter("ass")),
    reason="needs ffmpeg with drawtext and ass",
)


@pytest.mark.real_ffmpeg
@need_ffmpeg
def test_flag_off_render_matches_the_legacy_ffmpeg_command_frame_for_frame(tmp_path, monkeypatch):
    font = _any_font()
    monkeypatch.setattr(settings, "caption_font_path", font)
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "libx264")
    src = tmp_path / "src.mp4"
    _make_source(src)
    segs = [{"start_seconds": 0.2, "end_seconds": 1.5, "text": "alpha beta"}]
    ours = tmp_path / "ours.mp4"
    ok, err = edits.apply_caption(
        str(src), str(ours), start=0.0, end=2.0, segments=segs, aspect="9:16"
    )
    assert ok, err
    vf = ",".join(
        [
            edits.caption_filters(segs, 0.0, fontfile=font),
            edits.aspect_filter("9:16"),
        ]
    )  # the command master builds, spelled out independently
    legacy = tmp_path / "legacy.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", "0.0", "-i", str(src), "-t", "2.0", "-vf", vf,
         "-c:v", "libx264", *settings.ffmpeg_video_codec_opts.split(), "-c:a", "copy", str(legacy)],
        check=True, capture_output=True,
    )  # fmt: skip
    assert _framemd5(ours) == _framemd5(legacy)


@pytest.mark.real_ffmpeg
@need_ffmpeg
@pytest.mark.parametrize("style", ["pop", "karaoke", "line"])
def test_hud_render_with_ass_captions_end_to_end(tmp_path, monkeypatch, style):
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "libx264")
    font = tmp_path / "fonts" / "Impact.ttf"
    font.parent.mkdir()
    shutil.copy(_any_font(), font)
    monkeypatch.setattr(settings, "caption_impact_font_path", str(font))
    src = tmp_path / "src.mp4"
    _make_source(src)
    words = [
        {"word": "alpha", "start": 0.0, "end": 0.7},
        {"word": "beta", "start": 0.7, "end": 1.2},
        {"word": "gamma", "start": 1.2, "end": 1.9},
    ]
    seg = {"start_seconds": 0.0, "end_seconds": 1.9, "text": "alpha beta gamma", "words": words}
    plain = tmp_path / "plain.mp4"
    out = tmp_path / "out.mp4"
    kw = {"start": 0.0, "end": 2.0, "aspect": "9:16_hud", "game": "League of Legends"}
    ok, err = edits.apply_caption(str(src), str(plain), segments=[{**seg, "text": " "}], **kw)
    assert ok, err
    ok, err = edits.apply_caption(str(src), str(out), segments=[seg], ass_style=style, **kw)
    assert ok, err
    info = _probe(out)
    assert (info["w"], info["h"]) == (720, 1280) and 1.8 <= info["dur"] <= 2.2
    assert out.with_suffix(".ass").is_file()
    changed = np.abs(_frame(out, 0.5) - _frame(plain, 0.5)).max(axis=2) > 60
    rows = np.where(changed.any(axis=1))[0]
    assert rows.size, "caption not visible"
    band = hud_safe_band()
    assert rows.min() >= band.top and rows.max() < 0.70 * 1280  # above the game bar + minimap


# ---------- the line preset (hand-written cards) and emphasis through the wire ----------

CARD_SEGS = [
    {"start_seconds": 12.0, "end_seconds": 14.0, "text": "alpha beta gamma delta epsilon"},
    {"start_seconds": 14.0, "end_seconds": 16.0, "text": "final victory"},
]


def _sidecar_dialogues(out: Path) -> list[str]:
    text = out.with_suffix(".ass").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]


def test_line_style_writes_one_event_per_card_not_per_word(argv, ass_on):
    out = ass_on / "o.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=CARD_SEGS,
        aspect="9:16", ass_style="line",
    )  # fmt: skip
    lines = _sidecar_dialogues(out)
    assert len(lines) == 2 and "ALPHA" in lines[0] and "EPSILON" in lines[0]
    assert "Style: Line" in out.with_suffix(".ass").read_text(encoding="utf-8")


def test_emphasis_words_given_to_apply_caption_turn_gold(argv, ass_on):
    out = ass_on / "o.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=CARD_SEGS,
        aspect="9:16", ass_style="line", ass_emphasis=["victory"],
    )  # fmt: skip
    first, second = _sidecar_dialogues(out)
    assert "&H004AD8FF&" in second and "&H004AD8FF&" not in first


def test_a_segment_can_carry_its_own_emphasis_word(argv, ass_on):
    out = ass_on / "o.mp4"
    segs = [{**CARD_SEGS[1], "emphasis": "victory"}]
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=segs,
        aspect="9:16", ass_style="line",
    )  # fmt: skip
    assert "&H004AD8FF&" in _sidecar_dialogues(out)[0]


def test_speech_pop_takes_emphasis_from_the_request_and_from_segments(argv, ass_on):
    out = ass_on / "o.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=_words_segments(),
        aspect="9:16", ass_style="pop", ass_emphasis=["beta"],
    )  # fmt: skip
    assert any("\\fscx125" in ln for ln in _sidecar_dialogues(out))
    seg = {**_words_segments()[0], "emphasis": ["gamma"]}
    out2 = ass_on / "o2.mp4"
    edits.apply_caption(
        "/in/src.mp4", str(out2), start=10.0, end=16.0, segments=[seg],
        aspect="9:16", ass_style="pop",
    )  # fmt: skip
    assert any("\\fscx125" in ln for ln in _sidecar_dialogues(out2))


def test_router_passes_line_style_and_emphasis(client, asset, poll, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", True)
    seen = _capture(monkeypatch)
    r = client.post(
        "/api/v1/edit/caption",
        json=_payload(asset, style="line", text="final victory", emphasis=["victory"]),
    )
    assert r.status_code == 200
    poll(client, r.json()["job_id"])
    assert seen["ass_style"] == "line" and seen["ass_emphasis"] == ["victory"]


# ---------- title role and per-card position ----------


def test_segments_carry_role_and_position_into_the_line_cards(argv, ass_on):
    out = ass_on / "o.mp4"
    segs = [{**CARD_SEGS[1], "role": "title", "position": 0.25}]
    edits.apply_caption(
        "/in/src.mp4", str(out), start=10.0, end=16.0, segments=segs,
        aspect="9:16", ass_style="line",
    )  # fmt: skip
    (line,) = _sidecar_dialogues(out)
    assert "\\an5\\pos(360,320)" in line and "\\fs" in line and "&H004AD8FF&" in line


def test_card_defaults_fill_only_the_segments_that_lack_them():
    segs = [{"text": "a"}, {"text": "b", "role": "title", "position": "top"}]
    got = with_card_defaults(segs, role="title", position=0.4)
    assert got[0]["role"] == "title" and got[0]["position"] == 0.4
    assert got[1]["position"] == "top"
    assert "role" not in segs[0]  # the input is not modified
    assert with_card_defaults(segs, role=None, position=None) == segs


def test_card_options_need_the_line_style_and_valid_values():
    check_card_options("line", role="title", position=0.5)
    check_card_options("pop", role=None, position=None)
    for bad in (
        {"style": "pop", "role": "title", "position": None},
        {"style": "line", "role": "huge", "position": None},
        {"style": "line", "role": None, "position": "sideways"},
        {"style": "line", "role": None, "position": 3.0},
    ):
        with pytest.raises(ValueError):
            check_card_options(bad["style"], role=bad["role"], position=bad["position"])


def test_router_passes_role_and_position_down_as_segment_data(client, asset, poll, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", True)
    seen = _capture(monkeypatch)
    r = client.post(
        "/api/v1/edit/caption",
        json=_payload(asset, style="line", text="final victory", role="title", position=0.4),
    )
    assert r.status_code == 200
    poll(client, r.json()["job_id"])
    (seg,) = seen["segments"]
    assert seg["role"] == "title" and seg["position"] == 0.4


def test_router_refuses_role_without_the_line_style(client, asset, monkeypatch):
    monkeypatch.setattr(settings, "caption_ass_enabled", True)
    r = client.post(
        "/api/v1/edit/caption", json=_payload(asset, style="pop", text="x", role="title")
    )
    assert r.status_code == 400 and "line" in r.json()["detail"]
    r = client.post("/api/v1/edit/caption", json=_payload(asset, text="x", position="top"))
    assert r.status_code == 400


@pytest.mark.parametrize(
    "name, expected",
    [
        (("Anton", "Regular"), "Anton"),
        (("DejaVu Sans", "Bold"), "DejaVu Sans"),  # Bold/Italic: libass would need the Bold flag
        (("Barlow Condensed", "ExtraBold"), "Barlow Condensed ExtraBold"),
        (("Barlow Condensed", "SemiBold Italic"), "Barlow Condensed SemiBold Italic"),
        (("Barlow Condensed", ""), "Barlow Condensed"),
        (("", "Regular"), "Impact"),
    ],
)
def test_family_name_asks_libass_for_the_weight_the_file_actually_is(name, expected):
    assert face_family(name) == expected
