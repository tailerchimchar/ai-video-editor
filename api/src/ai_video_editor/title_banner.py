"""A title banner fixed at the top of a vertical Short, as an ASS document (pure).

Big bold text with an outline, shown for the whole clip, with chosen words in an
emphasis colour: `TitleSpec("nerf it? nerf ME", emphasize=("ME",))`. It sits above
the KDA bar and the word-timed captions in the middle. Emoji are drawn by libass's
font fallback as outlined glyphs in their own fill colour (libass has no colour
emoji), so they never come out as empty boxes. Nothing here touches files or ffmpeg.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .ass_core import AssEvent, AssStyle, ass_color, escape_text, render_ass
from .caption_ass import emphasis_set, layout_lines, normalize_word

REF_W, REF_H = 720, 1280
LINE_HEIGHT = 1.2

_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2300-\u23ff]"
    "[\ufe0f\u200d\U0001f3fb-\U0001f3ff\U0001f000-\U0001faff\u2600-\u27bf]*"
)


@dataclass(frozen=True)
class TitleSpec:
    text: str
    emphasize: tuple[str, ...] = ()
    emphasis_color: str = "#FFD84A"  # gold; any #RRGGBB, e.g. cyan #00E5FF
    color: str = "#FFFFFF"
    emoji_color: str = "#FFD84A"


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


def check_title(spec: TitleSpec) -> None:
    """Raise ValueError for a title that cannot be drawn as asked."""
    if not spec.text or not spec.text.strip():
        raise ValueError("title text is empty")
    for c in (spec.color, spec.emphasis_color, spec.emoji_color):
        ass_color(c)  # raises on anything but #RRGGBB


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


def _word_text(word: str, spec: TitleSpec, eset: frozenset[str]) -> str:
    base = ass_color(spec.color)
    pieces = []
    for piece, emoji in split_emoji(word):
        safe = escape_text(piece)
        if emoji:
            pieces.append(f"{{\\1c{ass_color(spec.emoji_color)}&}}{safe}{{\\1c{base}&}}")
        else:
            pieces.append(safe)
    text = "".join(pieces)
    key = normalize_word(word)
    if key and key in eset:
        return f"{{\\1c{ass_color(spec.emphasis_color)}&}}{text}{{\\1c{base}&}}"
    return text


def title_lines(
    spec: TitleSpec,
    *,
    bottom: int,
    play_w: int = REF_W,
    play_h: int = REF_H,
    look: TitleLook | None = None,
) -> tuple[list[list[str]], int]:
    """Words per line (at most 2) and the font size that fits between `look.top` and
    `bottom` (both 720x1280 px). Never drops a word."""
    look = look or TitleLook()
    k = play_h / REF_H
    words = spec.text.split()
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
) -> str:
    """One event from 0 to `duration`: the title, top-centred, emphasised words coloured."""
    check_title(spec)
    look = look or TitleLook()
    k = play_h / REF_H
    lines, size = title_lines(spec, bottom=bottom, play_w=play_w, play_h=play_h, look=look)
    style = AssStyle(
        name="Title",
        font=look.font,
        size=size,
        primary=spec.color,
        secondary=spec.color,
        outline_color=look.outline_color,
        bold=False,  # the face itself is the weight (e.g. Barlow Condensed ExtraBold)
        outline=look.outline * k,
        shadow=look.shadow * k,
        alignment=8,
        margin_l=round(look.margin_x * play_w / REF_W),
        margin_r=round(look.margin_x * play_w / REF_W),
    )
    eset = emphasis_set(spec.emphasize)
    body = "\\N".join(" ".join(_word_text(w, spec, eset) for w in line) for line in lines)
    place = f"{{\\an8\\pos({round(play_w / 2)},{round(look.top * k)})}}"
    event = AssEvent(0.0, max(float(duration), 0.06), style.name, place + body)
    return render_ass(play_w, play_h, [style], [event])
