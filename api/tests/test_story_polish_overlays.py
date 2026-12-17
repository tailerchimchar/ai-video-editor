"""story/polish/overlays.py: ops → timed PIL images, with the vault's values."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from ai_video_editor.config import settings
from ai_video_editor.league.items import icon_path
from ai_video_editor.story.polish import overlays
from ai_video_editor.story.polish.ops import (
    Attribution,
    CaptionWords,
    EndCardLp,
    ItemPop,
    Label,
    PolishError,
    PolishPlan,
    Sticker,
    Wasted,
)
from ai_video_editor.story.polish.overlays import (
    CAP_Y,
    LABEL_Y,
    Fonts,
    items_for,
    load_transcript,
    words_in,
)

IMPACT = "C:/Windows/Fonts/impact.ttf"
EMOJI = "C:/Windows/Fonts/seguiemj.ttf"


@pytest.fixture
def fonts() -> Fonts:
    if not (Path(IMPACT).is_file() and Path(EMOJI).is_file()):
        pytest.skip("Windows fonts not present")
    return Fonts(impact=IMPACT, emoji=EMOJI)


@pytest.fixture
def records() -> list[dict]:
    return [
        {
            "take": "t1",
            "s": 10.0,
            "e": 12.1,
            "text": "buy a coal now",
            "words": [
                {"w": "buy", "s": 10.0, "e": 10.3},
                {"w": "coal", "s": 10.4, "e": 10.9},
                {"w": "now", "s": 11.9, "e": 12.1},
            ],
        }
    ]


def _items(records, fonts, *ops, duration_s=100.0):
    return items_for(
        PolishPlan(stem="s", ops=list(ops)),
        records,
        fonts=fonts,
        icon_for=lambda n: None,
        duration_s=duration_s,
    )


def test_words_in_uses_a_small_tolerance(records):
    assert [w["w"] for w in words_in(records, 10.4, 11.89)] == ["coal", "now"]


def test_caption_words_one_item_per_word_with_gap_rule(records, fonts):
    items = _items(records, fonts, CaptionWords(from_s=10.0, until_s=12.0, fixes={"coal": "Cull"}))
    assert [(i.start, round(i.end, 2)) for i in items] == [(10.0, 10.4), (10.4, 11.4), (11.9, 12.8)]
    assert all(i.y == CAP_Y and i.x is None for i in items)
    assert items[1].image.width > items[0].image.width  # "CULL" wider than "BUY"


def test_caption_window_without_words_is_an_error(records, fonts):
    with pytest.raises(PolishError, match=r"50\.0-51\.0: no transcript words"):
        _items(records, fonts, CaptionWords(from_s=50.0, until_s=51.0))


def test_label_sits_at_the_top(records, fonts):
    (item,) = _items(records, fonts, Label(text="CHEATER RECALL", at_s=5.0, until_s=8.0))
    assert (item.y, item.start, item.end) == (LABEL_Y, 5.0, 8.0)


def test_unknown_item_is_an_error(records, fonts):
    with pytest.raises(PolishError, match="no icon for 'Culll'"):
        _items(records, fonts, ItemPop(item="Culll", at_s=1.0))


def test_sticker_fades_in_and_out(records, fonts):
    items = _items(records, fonts, Sticker(at_s=20.0, until_s=23.0))
    assert len(items) == 7 and items[0].start == 20.0 and items[-1].end == 23.0
    assert items[0].end == 20.15 and items[3].end == pytest.approx(22.4)


def test_attribution_two_lines(records, fonts):
    items = _items(
        records,
        fonts,
        Attribution(text="— SUN TZU", at_s=709.4, until_s=714.0, second_text="(probably)"),
    )
    assert [(i.y, i.start, i.end) for i in items] == [
        (CAP_Y - 115, 709.4, 714.0),
        (CAP_Y, 711.4, 714.0),
    ]


def test_end_card_runs_to_duration(records, fonts):
    items = _items(
        records,
        fonts,
        EndCardLp(start=1200, now=1250, gm=1400, chall=1950, at_s=90.0),
        duration_s=100.0,
    )
    assert len(items) == 12 and items[-1].end == 100.0 and items[-1].image.size == (1920, 1080)
    assert items[0].end == pytest.approx(90.1) and items[-1].start == pytest.approx(91.1)
    assert items[-1].image.getpixel((1450 + 25, 929))[0] > 200  # red fill at the bulb
    assert (items[-1].x, items[-1].y) == (0, 0)


def test_icon_path_reads_newest_cached_version(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    (tmp_path / "ddragon" / "16.23.1" / "item").mkdir(parents=True)
    (tmp_path / "ddragon" / "16.23.1" / "item.json").write_text(
        json.dumps(
            {"data": {"1083": {"name": "Cull", "gold": {"purchasable": True, "total": 450}}}}
        )
    )
    (tmp_path / "ddragon" / "16.23.1" / "item" / "1083.png").write_bytes(b"png")
    assert icon_path("cull") == tmp_path / "ddragon" / "16.23.1" / "item" / "1083.png"
    assert icon_path("Nope") is None


def test_caption_fix_to_empty_drops_the_word(records, fonts):
    items = _items(records, fonts, CaptionWords(from_s=10.0, until_s=12.0, fixes={"coal": ""}))
    assert [(i.start, round(i.end, 2)) for i in items] == [(10.0, 10.4), (11.9, 12.8)]


def test_missing_transcript_names_the_producer_and_the_pull(tmp_path):
    with pytest.raises(PolishError, match=r"narration-transcribe.*video-pull"):
        load_transcript(tmp_path / "transcript.json")


def test_sticker_image_replaces_the_emoji(records, fonts, tmp_path):
    dog = tmp_path / "dog.png"
    Image.new("RGBA", (300, 200), (200, 120, 40, 255)).save(dog)
    items = _items(records, fonts, Sticker(image=str(dog), at_s=10.0, until_s=13.0, size_px=600))
    assert items[0].image.width == 600 and items[0].image.height == 400
    assert all(i.image.getpixel((1, 1))[:3] == (200, 120, 40) for i in items)
    peak = max(i.image.getpixel((1, 1))[3] for i in items)
    assert 225 <= peak <= 232 and items[0].image.getpixel((1, 1))[3] < peak  # 0.9 hold, fades


def test_sticker_missing_image_fails_before_render(records, fonts, tmp_path):
    with pytest.raises(PolishError, match=r"sticker:.*nope\.png"):
        _items(records, fonts, Sticker(image=str(tmp_path / "nope.png"), at_s=10.0, until_s=13.0))


def test_sticker_x_y_place_the_image(records, fonts, tmp_path):
    pic = tmp_path / "p.png"
    Image.new("RGBA", (100, 100), (1, 2, 3, 255)).save(pic)
    items = _items(records, fonts, Sticker(image=str(pic), at_s=1.0, until_s=4.0, x=1250, y=150))
    assert all((i.x, i.y) == (1250, 150) for i in items)


def test_label_wraps_long_text_to_lines_within_the_frame(records, fonts):
    long = "Note: if I had Cull instead of the Hearthbound Axe, we would have lost that fight"
    items = _items(records, fonts, Label(text=long, at_s=1.0, until_s=4.0, color="white", size=56))
    assert len(items) == 1 and items[0].image.width <= 1700 and items[0].image.height > 100


def test_wasted_text_lands_with_the_grey_and_is_gta_sized(records, fonts):
    items = _items(records, fonts, Wasted(at_s=10.0))
    assert len(items) == 1 and items[0].x is None
    assert items[0].start == 12.35 and items[0].end == 14.8  # grey_after_s, until = at + 4.8
    im = items[0].image
    assert 100 < im.height < 200 and im.width < 900  # lowercase "wasted", not a banner
    reds = [im.getpixel((x, im.height // 2)) for x in range(0, im.width, 3)]
    assert any(p[0] > 150 and p[1] < 90 and p[3] == 255 for p in reds)


def _png(path: Path, size: tuple[int, int] = (300, 200), color=(200, 120, 40, 255)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, color).save(path)
    return path


def test_sticker_workspace_copy_wins_over_repo_assets(tmp_path, monkeypatch):
    ws, repo_assets = tmp_path / "ws", tmp_path / "repo_assets"
    _png(ws / "stickers" / "dog.png", color=(10, 200, 10, 255))
    _png(repo_assets / "stickers" / "dog.png", color=(200, 10, 10, 255))
    monkeypatch.setattr(settings, "workspace_dir", ws)
    monkeypatch.setattr(overlays, "REPO_ASSETS_DIR", repo_assets)
    im = overlays.sticker_img("stickers/dog.png", 150)
    assert im.getpixel((5, 5))[:3] == (10, 200, 10)


def test_sticker_falls_back_to_committed_repo_asset(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path / "empty_ws")
    committed = overlays.REPO_ASSETS_DIR / "stickers" / "side_eye_dog.png"
    assert committed.is_file()
    with Image.open(committed) as src:
        assert src.format == "PNG"
    im = overlays.sticker_img("stickers/side_eye_dog.png", 200)
    assert im.mode == "RGBA" and im.width == 200


def test_sticker_missing_everywhere_names_workspace_and_repo_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path / "ws")
    monkeypatch.setattr(overlays, "REPO_ASSETS_DIR", tmp_path / "repo_assets")
    with pytest.raises(PolishError, match=r"sticker:.*missing\.png.*workspace.*repo assets/"):
        overlays.sticker_img("stickers/missing.png", 200)


def test_sticker_relative_path_cannot_escape_repo_assets(tmp_path, monkeypatch):
    repo_assets = tmp_path / "repo_assets"
    repo_assets.mkdir()
    outside = _png(tmp_path / "outside.png")
    # Nested so the workspace candidate (ws/deep/../outside.png) is not the outside file.
    ws = tmp_path / "ws" / "deep"
    resolved = overlays._resolve_sticker_path(
        "../outside.png", workspace_dir=ws, repo_assets_dir=repo_assets
    )
    assert resolved.resolve() != outside.resolve()
    assert not resolved.is_file()
    monkeypatch.setattr(settings, "workspace_dir", ws)
    monkeypatch.setattr(overlays, "REPO_ASSETS_DIR", repo_assets)
    with pytest.raises(PolishError, match=r"sticker:"):
        overlays.sticker_img("../outside.png", 200)
