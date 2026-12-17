"""The `line` preset: hand-written text cards, shown whole with one pop-in (pure).

Cards are not speech, so they are never chunked into word pops: the whole line appears
at its start time and stays until its end. At most one word per card can be emphasised
(gold, larger, with an extra pop); which word comes from data: a per-card `emphasis`
word or a set of words given to `build_line_ass`. Same safe band, wrapping (2 lines max)
and escaping as the word captions.
"""

from __future__ import annotations

from collections.abc import Iterable

from .ass_core import AssEvent, ass_color, escape_text, render_ass
from .caption_ass import (
    MIN_EVENT_S,
    POP_BOOST,
    REF_H,
    REF_W,
    CaptionLook,
    SafeBand,
    _arrange,
    emphasis_set,
    hud_safe_band,
    layout_lines,
    make_style,
    normalize_word,
)

POP_IN_FROM = 85  # percent: the whole card starts a little small and grows to 100
FADE_IN_MS = 60
SETTLE_MS = 100  # the emphasised word overshoots, then settles back
TITLE_WIDTH_FACTOR = 0.82  # condensed display faces are narrower than the 0.55 width estimate
ROLES = ("title",)  # a card's `role`: "title" = a big all-gold end card ("VICTORY")
POSITIONS = (
    "band",
    "top",
    "center",
)  # or a float 0..1: the card's centre as a fraction of the height


def _emphasised_index(tokens: list[str], card: dict, eset: frozenset[str]) -> int | None:
    """Index of the one word to emphasise: the card's own word wins, else the first set match."""
    wanted = emphasis_set([card["emphasis"]]) if card.get("emphasis") else eset
    for i, tok in enumerate(tokens):
        if normalize_word(tok) in wanted:
            return i
    return None


def _card_text(lines: list[list[str]], emph: int | None, look: CaptionLook) -> str:
    hi, base = ass_color(look.highlight), ass_color(look.base)
    ms, big = look.pop_ms + 40, look.emphasis_scale
    i = 0
    rendered: list[str] = []
    for line in lines:
        words = []
        for text in line:
            safe = escape_text(text)
            if i == emph:
                lo, hi_s = round(big * POP_IN_FROM / 100), round(big * look.pop_scale / 100)
                words.append(
                    f"{{\\1c{hi}&\\fscx{lo}\\fscy{lo}\\t(0,{ms},\\fscx{hi_s}\\fscy{hi_s})"
                    f"\\t({ms},{ms + SETTLE_MS},\\fscx{big}\\fscy{big})}}{safe}{{\\1c{base}&}}"
                )
            else:
                words.append(
                    f"{{\\fscx{POP_IN_FROM}\\fscy{POP_IN_FROM}\\t(0,{ms},\\fscx100\\fscy100)}}{safe}"
                )
            i += 1
        rendered.append(" ".join(words))
    return "\\N".join(rendered)


def _placement(position: object, band: SafeBand, play_w: int, play_h: int) -> str:
    """Override tags that put a card somewhere other than the safe band ("" = the band).

    "top" hangs it from the top of the band, "center" centres it in the frame, and a
    number 0..1 centres it at that fraction of the frame height (for a panel to avoid).
    """
    if position in (None, "band"):
        return ""
    cx = round(play_w / 2)
    if position == "top":
        return f"\\an8\\pos({cx},{band.top})"
    if position == "center":
        return f"\\an5\\pos({cx},{round(play_h / 2)})"
    if isinstance(position, float | int) and not isinstance(position, bool) and 0 <= position <= 1:
        return f"\\an5\\pos({cx},{round(position * play_h)})"
    raise ValueError(f"unknown card position {position!r}; expected {POSITIONS} or a number 0..1")


def _title_text(tokens: list[str], look: CaptionLook, style, band: SafeBand, play_w: int) -> str:
    """A big all-gold card that pops in; shrinks to fit and never drops a word."""
    k = style.size / look.size
    half_peak = 1 + (look.title_pop_to / 100 - 1) / 2  # leave room for the overshoot
    lines, size = layout_lines(
        tokens,
        max_width=(play_w - style.margin_l - style.margin_r) / half_peak,
        base_size=round(look.title_size * k),
        max_height=(band.bottom - band.top) / half_peak,
        scales=[TITLE_WIDTH_FACTOR] * len(tokens),
    )
    lo, hi, ms = look.title_pop_from, look.title_pop_to, look.title_pop_ms
    pop = (
        f"{{\\fs{size}\\1c{ass_color(look.highlight)}&\\fscx{lo}\\fscy{lo}"
        f"\\t(0,{ms},\\fscx{hi}\\fscy{hi})\\t({ms},{ms + SETTLE_MS},\\fscx100\\fscy100)}}"
    )
    return pop + "\\N".join(" ".join(escape_text(w) for w in line) for line in lines)


def build_line_ass(
    cards: list[dict],
    *,
    play_w: int = REF_W,
    play_h: int = REF_H,
    band: SafeBand | None = None,
    clip_start: float = 0.0,
    look: CaptionLook | None = None,
    emphasis: Iterable[str] | None = None,
) -> str:
    """The ASS document for cards `{text, start, end[, emphasis, role, position]}`.

    Times are source-video seconds. `role: "title"` makes a big all-gold end card;
    `position` ("band" default, "top", "center" or a 0..1 height fraction) moves a card
    away from the band, e.g. off a scoreboard panel. All of it is data on the card.
    """
    look = look or CaptionLook()
    band = band or hud_safe_band().scaled(play_h / REF_H)
    style = make_style("Line", look, play_w, play_h, band, primary=look.base, secondary=look.base)
    eset = emphasis_set(emphasis)
    events: list[AssEvent] = []
    for card in cards:
        role = card.get("role")
        if role is not None and role not in ROLES:
            raise ValueError(f"unknown card role {role!r}; expected one of {ROLES}")
        place = _placement(card.get("position"), band, play_w, play_h)
        raw = str(card.get("text", "")).split()
        if not raw or float(card["end"]) <= clip_start:
            continue
        tokens = [t.upper() if look.uppercase else t for t in raw]
        if role == "title":
            body = _title_text(tokens, look, style, band, play_w)
        else:
            emph = _emphasised_index(raw, card, eset)
            flags = [i == emph for i in range(len(tokens))]
            lines, size_tag = _arrange(
                tokens, flags, look, style, band, play_w, POP_BOOST if emph is not None else 0.0
            )
            body = size_tag + _card_text(lines, emph, look)
        start = max(0.0, float(card["start"]) - clip_start)
        end = max(float(card["end"]) - clip_start, start + MIN_EVENT_S)
        events.append(AssEvent(start, end, style.name, f"{{\\fad({FADE_IN_MS},0){place}}}" + body))
    return render_ass(play_w, play_h, [style], events)
