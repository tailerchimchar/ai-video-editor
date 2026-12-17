"""Ops → timed images (`Item`s) drawn with PIL.

The owner's values (vault: Narration.md "After the narrated export") live
here and nowhere else: white Impact word captions just above the ability bar,
gold labels at the top, the item card top centre, a translucent side-eye that
fades, the quote attribution after the last word, the LP thermometer on the
end card. drawtext is avoided on purpose (it segfaults on the laptop); the
layer is PNG states, see layer.py."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ...config import settings
from .ops import (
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

GOLD = "#FFD84A"
RED = (230, 60, 60, 255)
FRAME_W, FRAME_H = 1920, 1080
CAP_Y = 830  # caption baseline: just above the ability bar
LABEL_Y = 140
LABEL_MAX_W = 1700
WASTED_RED = "#C9393B"  # the GTA pinkish red
ITEM_Y = 110
STICKER_FADE_IN = ((0.0, 0.10), (0.15, 0.2), (0.30, 0.3), (0.45, None))  # None = op alpha
STICKER_FADE_OUT = (0.3, 0.2, 0.1)  # each 0.2 s, ending at until_s
THERMO = {"tx": 1450, "top": 360, "bot": 930, "tw": 50}
END_CARD_STEPS = 12
END_CARD_STEP_S = 0.1


@dataclass(frozen=True)
class Item:
    """One image shown from `start` to `end`; `x` None = horizontally centred."""

    image: Image.Image
    x: int | None
    y: int
    start: float
    end: float


@dataclass(frozen=True)
class Fonts:
    impact: str
    emoji: str


def fonts_from_settings() -> Fonts:
    return Fonts(impact=settings.caption_impact_font_path, emoji=settings.caption_emoji_font_path)


def load_transcript(path: Path) -> list[dict]:
    if not path.is_file():
        raise PolishError(
            f"{path}: no transcript. Run narration-transcribe <stem> (the export runs it "
            "itself), or video-pull <stem> --stage narration if the other machine has it"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def words_in(records: list[dict], from_s: float, until_s: float) -> list[dict]:
    return [
        w for r in records for w in r.get("words", []) if from_s - 0.01 <= w["s"] <= until_s + 0.01
    ]


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError as exc:
        raise PolishError(f"font not found: {path}") from exc


def text_img(
    text: str, size: int, *, font: str, fill: str = "white", stroke: int = 9
) -> Image.Image:
    """`text` may hold newlines: lines are centred under each other."""
    f = _font(font, size)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.multiline_textbbox(
        (0, 0), text, font=f, stroke_width=stroke, align="center"
    )
    im = Image.new("RGBA", (int(right - left) + 8, int(bottom - top) + 8), (0, 0, 0, 0))
    ImageDraw.Draw(im).multiline_text(
        (4 - left, 4 - top),
        text,
        font=f,
        fill=fill,
        stroke_width=stroke,
        stroke_fill="black",
        align="center",
    )
    return im


def wrap_text(text: str, size: int, *, font: str, max_w: int, stroke: int = 7) -> str:
    """Greedy word wrap so no line is wider than `max_w` px at this font."""
    f = _font(font, size)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and probe.textlength(trial, font=f) + 2 * stroke > max_w:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return "\n".join(lines)


def emoji_img(ch: str, px: int, *, font: str) -> Image.Image:
    f = _font(font, 109)
    im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((10, 10), ch, font=f, embedded_color=True)
    box = im.getbbox()
    if box is None:
        raise PolishError(f"emoji {ch!r} renders empty with {font}")
    im = im.crop(box)
    return im.resize((px, max(1, int(px * im.height / im.width))), Image.LANCZOS)


def with_alpha(im: Image.Image, a: float) -> Image.Image:
    out = im.copy()
    out.putalpha(out.getchannel("A").point(lambda v: int(v * a)))
    return out


# --- per op --------------------------------------------------------------


def _captions(op: CaptionWords, records: list[dict], fonts: Fonts) -> list[Item]:
    words = words_in(records, op.from_s, op.until_s)
    if not words:
        raise PolishError(
            f"caption_words {op.from_s}-{op.until_s}: no transcript words in that window"
        )
    items = []
    for k, w in enumerate(words):
        raw = w["w"].strip()
        text = op.fixes.get(raw, raw).upper()
        if not text:  # a fix to "" drops a transcription artefact
            continue
        end = min(words[k + 1]["s"], w["s"] + 1.0) if k + 1 < len(words) else w["e"] + 0.7
        items.append(Item(text_img(text, 100, font=fonts.impact), None, CAP_Y, w["s"], end))
    return items


def _label(op: Label, fonts: Fonts) -> list[Item]:
    fill = GOLD if op.color == "gold" else "white"
    text = wrap_text(op.text, op.size, font=fonts.impact, max_w=LABEL_MAX_W)
    return [
        Item(
            text_img(text, op.size, font=fonts.impact, fill=fill, stroke=7),
            None,
            LABEL_Y,
            op.at_s,
            op.until_s,
        )
    ]


def _item_pop(op: ItemPop, fonts: Fonts, icon_for: Callable[[str], Path | None]) -> list[Item]:
    icon_path = icon_for(op.item)
    if icon_path is None:
        raise PolishError(f"item_pop: no icon for {op.item!r} in the ddragon cache")
    icon = Image.open(icon_path).convert("RGBA").resize((150, 150), Image.LANCZOS)
    card = Image.new("RGBA", (166, 166), (0, 0, 0, 0))
    ImageDraw.Draw(card).rectangle([0, 0, 165, 165], fill=GOLD)
    card.alpha_composite(icon, (8, 8))
    label = text_img(op.item.upper(), 56, font=fonts.impact, stroke=6)
    w = max(card.width, label.width)
    out = Image.new("RGBA", (w, card.height + label.height + 6), (0, 0, 0, 0))
    out.alpha_composite(card, ((w - card.width) // 2, 0))
    out.alpha_composite(label, ((w - label.width) // 2, card.height + 6))
    return [Item(out, None, ITEM_Y, op.at_s, op.until_s)]


# Repo root is parents[5]: polish/ -> story/ -> ai_video_editor/ -> src/ -> api/ -> root.
REPO_ASSETS_DIR = Path(__file__).resolve().parents[5] / "assets"


def _resolve_sticker_path(path: str, *, workspace_dir: Path, repo_assets_dir: Path) -> Path:
    """Where a sticker file lives.

    Absolute paths are used as given. A relative path is looked up under the
    workspace first (unchanged behaviour); if it is not there, under the repo's
    ``assets/`` folder, so committed stickers such as ``stickers/side_eye_dog.png``
    work on a fresh checkout. A relative path that would resolve outside
    ``repo_assets_dir`` is never taken from the repo. Returns the workspace
    candidate when neither exists, so the caller reports it as missing.
    """
    p = Path(path)
    if p.is_absolute():
        return p
    in_workspace = workspace_dir / p
    if in_workspace.is_file():
        return in_workspace
    root = repo_assets_dir.resolve()
    in_repo = (repo_assets_dir / p).resolve()
    if in_repo.is_relative_to(root) and in_repo.is_file():
        return in_repo
    return in_workspace


def sticker_img(path: str, size_px: int) -> Image.Image:
    """A sticker PNG scaled to `size_px` wide; relative paths live under the
    workspace, falling back to the repo's ``assets/`` folder."""
    p = _resolve_sticker_path(
        path, workspace_dir=Path(settings.workspace_dir), repo_assets_dir=REPO_ASSETS_DIR
    )
    if not p.is_file():
        raise PolishError(
            f"sticker: {path} not found (looked for {p} in the workspace, "
            f"then under repo assets/ at {REPO_ASSETS_DIR})"
        )
    im = Image.open(p).convert("RGBA")
    h = max(1, round(im.height * size_px / im.width))
    return im.resize((size_px, h), Image.LANCZOS)


def _sticker(op: Sticker, fonts: Fonts) -> list[Item]:
    if op.image is not None:
        eye = sticker_img(op.image, op.size_px)
        alpha = 0.9 if op.alpha is None else op.alpha
    else:
        eye = emoji_img(op.emoji, op.size_px, font=fonts.emoji)
        alpha = 0.38 if op.alpha is None else op.alpha
    y = op.y if op.y is not None else (FRAME_H - eye.height) // 2 - 60
    hold_end = op.until_s - 0.2 * len(STICKER_FADE_OUT)
    schedule: list[tuple[float, float]] = [
        (op.at_s + dt, alpha if a is None else a) for dt, a in STICKER_FADE_IN
    ]
    schedule += [(hold_end + 0.2 * i, a) for i, a in enumerate(STICKER_FADE_OUT)]
    ends = [t for t, _ in schedule[1:]] + [op.until_s]
    return [
        Item(with_alpha(eye, a), op.x, y, s, e)
        for (s, a), e in zip(schedule, ends, strict=True)
        if e > s
    ]


def _wasted(op: Wasted, fonts: Fonts) -> list[Item]:
    """The small red lowercase word lands with the grey, on the horn."""
    word = text_img(op.text, op.text_size, font=fonts.impact, fill=WASTED_RED, stroke=6)
    y = (FRAME_H - word.height) // 2 - 30
    return [Item(word, None, y, op.at_s + op.grey_after_s, op.until_s)]


def _attribution(op: Attribution, fonts: Fonts) -> list[Item]:
    items = [
        Item(
            text_img(op.text, 86, font=fonts.impact, stroke=8),
            None,
            CAP_Y - 115,
            op.at_s,
            op.until_s,
        )
    ]
    if op.second_text is not None:
        start = op.second_at_s if op.second_at_s is not None else op.at_s + 2.0
        items.append(
            Item(
                text_img(op.second_text, 80, font=fonts.impact, stroke=8),
                None,
                CAP_Y,
                start,
                op.until_s,
            )
        )
    return items


def _thermometer(op: EndCardLp, fill_lp: float, show_now: bool, fonts: Fonts) -> Image.Image:
    tx, top, bot, tw = THERMO["tx"], THERMO["top"], THERMO["bot"], THERMO["tw"]
    im = Image.new("RGBA", (FRAME_W, FRAME_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    def lp_y(lp: float) -> float:
        return bot - (lp - op.start) / (op.chall - op.start) * (bot - top)

    d.rounded_rectangle(
        [tx - 6, top - 6, tx + tw + 6, bot + 36], 30, fill=(0, 0, 0, 170), outline="white", width=4
    )
    d.ellipse([tx - 22, bot - 4, tx + tw + 22, bot + 70], fill=RED, outline="white", width=4)
    d.rounded_rectangle([tx + 8, lp_y(fill_lp), tx + tw - 8, bot + 20], 18, fill=RED)
    f = _font(fonts.impact, 40)
    fs = _font(fonts.impact, 30)

    def mark(lp: int, t1: str, t2: str | None, col) -> None:
        y = lp_y(lp)
        d.line([tx - 14, y, tx + tw + 14, y], fill=col, width=5)
        d.text((tx + tw + 26, y - 30), t1, font=f, fill=col, stroke_width=4, stroke_fill="black")
        if t2:
            d.text(
                (tx + tw + 26, y + 12),
                t2,
                font=fs,
                fill="white",
                stroke_width=3,
                stroke_fill="black",
            )

    mark(op.chall, f"CHALLENGER {op.chall}", f"{op.chall - op.now} LP to go", GOLD)
    mark(op.gm, f"GRANDMASTER {op.gm}", f"{op.gm - op.now} LP to go" if show_now else None, GOLD)
    d.text(
        (tx + tw + 26, bot + 20),
        f"START {op.start}",
        font=fs,
        fill="white",
        stroke_width=3,
        stroke_fill="black",
    )
    if show_now:
        mark(op.now, f"NOW {op.now}", f"+{op.now - op.start} LP", "white")
    return im


def _end_card(op: EndCardLp, fonts: Fonts, duration_s: float) -> list[Item]:
    last_end = op.until_s if op.until_s is not None else duration_s
    items = []
    for i in range(END_CARD_STEPS):
        s = op.at_s + i * END_CARD_STEP_S
        last = i == END_CARD_STEPS - 1
        e = last_end if last else s + END_CARD_STEP_S
        fill = op.start + (op.now - op.start) * (i + 1) / END_CARD_STEPS
        items.append(Item(_thermometer(op, fill, last, fonts), 0, 0, s, e))
    return items


def items_for(
    plan: PolishPlan,
    records: list[dict],
    *,
    fonts: Fonts,
    icon_for: Callable[[str], Path | None],
    duration_s: float,
) -> list[Item]:
    """Every image the plan puts on screen, with its window. zoom_hold and
    sfx_at draw nothing (layer.py and audio.py own them)."""
    items: list[Item] = []
    for op in plan.ops:
        if isinstance(op, CaptionWords):
            items += _captions(op, records, fonts)
        elif isinstance(op, Label):
            items += _label(op, fonts)
        elif isinstance(op, ItemPop):
            items += _item_pop(op, fonts, icon_for)
        elif isinstance(op, Wasted):
            items += _wasted(op, fonts)
        elif isinstance(op, Sticker):
            items += _sticker(op, fonts)
        elif isinstance(op, Attribution):
            items += _attribution(op, fonts)
        elif isinstance(op, EndCardLp):
            items += _end_card(op, fonts, duration_s)
    return items
