"""A title banner fixed at the top of a vertical Short, as an ASS document (pure).

Big bold text with an outline, shown for the whole clip, with chosen words in an
emphasis colour: `TitleSpec("nerf it? nerf ME", emphasize=("ME",))`, or each word in
its own colour: `emphasize={"yunara": "#D81B60", "ME": "gold"}`. It sits above the KDA
bar and the word-timed captions. Emoji at the end of the title are left out of the ASS
text (`trailing_emoji`) so a full-colour emoji image can be laid there instead
(`title_emoji`); with no colour image they stay as libass's outlined fallback glyph.
Nothing here touches files or ffmpeg.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .ass_core import AssEvent, AssStyle, ass_color, escape_text, render_ass
from .caption_ass import layout_lines, normalize_word

REF_W, REF_H = 720, 1280
LINE_HEIGHT = 1.2

# Named colours for emphasis; "gold" is the caption gold, not CSS gold.
NAMED_COLORS = {
    "gold": "#FFD84A",
    "yellow": "#FFE600",
    "cyan": "#00E5FF",
    "white": "#FFFFFF",
    "black": "#000000",
    "red": "#FF2D2D",
    "crimson": "#D81B60",
    "pink": "#FF4FA3",
    "orange": "#FF8A00",
    "green": "#3DDC5A",
    "lime": "#A6FF00",
    "blue": "#2D7DFF",
    "purple": "#B14BFF",
}

_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2300-\u23ff]"
    "[\ufe0f\u200d\U0001f3fb-\U0001f3ff\U0001f000-\U0001faff\u2600-\u27bf]*"
)
_TRAILING_EMOJI = re.compile(r"(?:\s*" + _EMOJI.pattern + r")+\s*$")


@dataclass(frozen=True)
class TitleSpec:
    text: str
    # Words in the emphasis colour (a list), or word -> colour (a dict; named or #RRGGBB).
    emphasize: tuple[str, ...] | Mapping[str, str] = ()
    emphasis_color: str = "#FFD84A"  # gold; a name or any #RRGGBB, e.g. cyan #00E5FF
    color: str = "#FFFFFF"
    emoji_color: str = "#FFD84A"  # fill of an emoji libass draws itself (no colour image)


@dataclass(frozen=True)
class TitleLook:
    font: str = "Impact"  # a family name; the caller points libass at the fonts dir
    size: int = 84  # at 720x1280, before shrink-to-fit
    outline: float = 6.0
    outline_color: str = "#000000"
    shadow: float = 2.0
    top: int = 34
    margin_x: int = 28
    # Glyph width vs the caption code's estimate. libass draws a face smaller than its
    # nominal size; 0.66 fits Barlow Condensed ExtraBold with room to spare for Impact.
    width_factor: float = 0.66


def resolve_color(value: str) -> str:
    """A colour name ("gold", "cyan", ...) or "#RRGGBB" -> "#RRGGBB". ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError(f"color must be a name or #RRGGBB, got {value!r}")
    named = NAMED_COLORS.get(value.strip().casefold())
    hex_rgb = named or value
    ass_color(hex_rgb)  # raises on anything but #RRGGBB
    return "#" + hex_rgb.strip().lstrip("#").upper()


def emphasis_colors(spec: TitleSpec) -> dict[str, str]:
    """Normalized word -> "#RRGGBB" for every emphasised word."""
    default = resolve_color(spec.emphasis_color)
    if isinstance(spec.emphasize, Mapping):
        return {normalize_word(w): resolve_color(c) for w, c in spec.emphasize.items()}
    return {normalize_word(w): default for w in spec.emphasize}


def trailing_emoji(text: str) -> tuple[str, tuple[str, ...]]:
    """(text without its trailing emoji, those emoji in order). Emoji elsewhere stay."""
    m = _TRAILING_EMOJI.search(text)
    if not m or not text[: m.start()].strip():
        return text, ()
    return text[: m.start()].rstrip(), tuple(_EMOJI.findall(m.group(0)))


def check_title(spec: TitleSpec) -> None:
    """Raise ValueError for a title that cannot be drawn as asked."""
    if not spec.text or not spec.text.strip():
        raise ValueError("title text is empty")
    resolve_color(spec.color)
    resolve_color(spec.emoji_color)
    emphasis_colors(spec)


def split_emoji(word: str) -> list[tuple[str, bool]]:
    """A word as (piece, is_emoji) runs, in order."""
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in _EMOJI.finditer(word):
        if m.start() > pos:
            out.append((word[pos : m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(word):
        out.append((word[pos:], False))
    return out


def _word_text(word: str, spec: TitleSpec, colors: dict[str, str]) -> str:
    base = ass_color(spec.color)
    pieces = []
    for piece, emoji in split_emoji(word):
        safe = escape_text(piece)
        if emoji:
            pieces.append(f"{{\\1c{ass_color(spec.emoji_color)}&}}{safe}{{\\1c{base}&}}")
        else:
            pieces.append(safe)
    text = "".join(pieces)
    color = colors.get(normalize_word(word))
    if color:
        return f"{{\\1c{ass_color(color)}&}}{text}{{\\1c{base}&}}"
    return text


def _words(spec: TitleSpec, drop_trailing_emoji: bool) -> list[str]:
    text = trailing_emoji(spec.text)[0] if drop_trailing_emoji else spec.text
    return text.split()


def title_lines(
    spec: TitleSpec,
    *,
    bottom: int,
    play_w: int = REF_W,
    play_h: int = REF_H,
    look: TitleLook | None = None,
    drop_trailing_emoji: bool = False,
) -> tuple[list[list[str]], int]:
    """Words per line (at most 2) and the font size that fits between `look.top` and
    `bottom` (both 720x1280 px). Never drops a word."""
    look = look or TitleLook()
    k = play_h / REF_H
    words = _words(spec, drop_trailing_emoji)
    return layout_lines(
        words,
        max_width=play_w - 2 * look.margin_x * play_w / REF_W,
        base_size=round(look.size * k),
        max_height=(bottom - look.top) * k,
        scales=[look.width_factor] * len(words),
    )


def title_rect(
    spec: TitleSpec,
    *,
    bottom: int,
    play_w: int = REF_W,
    play_h: int = REF_H,
    look: TitleLook | None = None,
) -> tuple[int, int]:
    """(top, bottom) px of the drawn block on the play_w x play_h frame."""
    look = look or TitleLook()
    lines, size = title_lines(spec, bottom=bottom, play_w=play_w, play_h=play_h, look=look)
    top = round(look.top * play_h / REF_H)
    return top, top + round(size * LINE_HEIGHT * len(lines))


def build_title_ass(
    spec: TitleSpec,
    *,
    duration: float,
    bottom: int,
    play_w: int = REF_W,
    play_h: int = REF_H,
    look: TitleLook | None = None,
    drop_trailing_emoji: bool = False,
    shift_x: int = 0,
) -> str:
    """One event from 0 to `duration`: the title, top-centred, emphasised words coloured.

    `drop_trailing_emoji` leaves the trailing emoji out (a colour image replaces them);
    `shift_x` moves the text left (negative) or right, so text + image stay centred."""
    check_title(spec)
    look = look or TitleLook()
    k = play_h / REF_H
    lines, size = title_lines(
        spec,
        bottom=bottom,
        play_w=play_w,
        play_h=play_h,
        look=look,
        drop_trailing_emoji=drop_trailing_emoji,
    )
    style = AssStyle(
        name="Title",
        font=look.font,
        size=size,
        primary=resolve_color(spec.color),
        secondary=resolve_color(spec.color),
        outline_color=look.outline_color,
        bold=False,  # the face itself is the weight (e.g. Barlow Condensed ExtraBold)
        outline=look.outline * k,
        shadow=look.shadow * k,
        alignment=8,
        margin_l=round(look.margin_x * play_w / REF_W),
        margin_r=round(look.margin_x * play_w / REF_W),
    )
    colors = emphasis_colors(spec)
    body = "\\N".join(" ".join(_word_text(w, spec, colors) for w in line) for line in lines)
    x = round(play_w / 2) + int(shift_x)
    place = f"{{\\an8\\pos({x},{round(look.top * k)})}}"
    event = AssEvent(0.0, max(float(duration), 0.06), style.name, place + body)
    return render_ass(play_w, play_h, [style], [event])
