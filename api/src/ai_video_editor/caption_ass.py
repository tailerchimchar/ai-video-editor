"""Word-by-word captions as an ASS document (pure; not wired into a render path).

Presets, picked by name:

- `pop`: speech captions. The spoken word turns gold and pops to ~115%.
- `karaoke`: speech captions. A gold sweep runs across each word as it is said.
- `line`: hand-written text cards, NOT speech. The whole line shows with one pop-in
  (see `caption_line.build_line_ass`); it is never chunked into word pops.

Word groups end at sentence and clause punctuation (and at 3 words, or a long pause when
a transcript has none). Emphasised words, given as data (a set of words or a per-word
`emphasis` flag), render gold and larger. Captions sit in a band of the 720x1280 `9:16_hud`
frame that is clear of the score HUD (top-right), the game's own bottom bar and the minimap,
at most 2 lines, never dropping a word. The caller writes the text to a file and points
ffmpeg's `ass` filter at it; nothing here touches files, ffmpeg or the clock.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from .ass_core import AssEvent, AssStyle, ass_color, escape_text, render_ass

WORD_PRESETS = ("pop", "karaoke")
PRESETS = (*WORD_PRESETS, "line")

REF_W, REF_H = 720, 1280  # the HUD frame every constant below is measured in
MINIMAP_SIZE = 240  # cropped_hud_9x16: scale=240:240, overlay=W-w-16:H-h-40
MINIMAP_BOTTOM_MARGIN = 40
BAND_BOTTOM_FRAC = 0.68  # text stays above the game's own ability/buff bar (starts ~76%)
BAND_GAP = 12  # px of air between a HUD element and the caption band

GROUP_SIZE = 3
MAX_GAP_S = 0.7  # a longer pause starts a new group
PHRASE_END = (".", "!", "?", "\u2026", ",", ";", ":", "\u2014", "\u2013")  # groups end at these
PUNCT_SLACK = 1.4  # a two-line wrap may be this much less balanced to break at punctuation
_CLOSERS = "\"'\u201d\u2019)]}"
_STRIP = ".,;:!?\u2026\"'\u201c\u201d\u2018\u2019()[]{}-\u2014\u2013*"
LEAD_S = 0.04  # show a word slightly early; eyes read before the ear hears
HOLD_S = 0.15  # keep the last word up briefly
MIN_EVENT_S = 0.06
MAX_LINES = 2
LINE_HEIGHT = 1.2
MIN_SIZE = 20
FIT_CHAR_WIDTH = 0.60  # slightly wider estimate for explainer captions
FIT_LINE_HEIGHT = 1.4
POP_BOOST = 0.15  # the popped word grows by this much; reserve its extra width
CHAR_WIDTH = 0.55  # average Impact glyph width / font size (edits._wrap_text uses 0.6 for Arial)


@dataclass(frozen=True)
class SafeBand:
    """Vertical strip (px from the top of the frame) where captions may sit."""

    top: int
    bottom: int

    def scaled(self, factor: float) -> SafeBand:
        return SafeBand(round(self.top * factor), round(self.bottom * factor))


@dataclass(frozen=True)
class CaptionLook:
    font: str = "Impact"  # a family name; the caller points libass at the fonts dir
    size: int = 80  # at the 1280-high reference frame
    base: str = "#FFFFFF"
    highlight: str = "#FFD84A"
    outline_color: str = "#000000"
    outline: float = 7.0
    margin_x: int = 40
    uppercase: bool = True
    pop_scale: int = 115
    pop_ms: int = 80
    emphasis_scale: int = 125  # emphasised words, in percent of the line
    box: bool = False  # True: a translucent box behind the text instead of an outline
    box_alpha: float = 0.45  # 0 opaque .. 1 invisible
    box_pad: float = 12.0
    title_size: int = 180  # the "title" role (end cards), at the 1280-high reference frame
    title_pop_from: int = 60  # a title grows from this percent...
    title_pop_to: int = 135  # ...past full size to this one...
    title_pop_ms: int = 160  # ...in this long, then settles to 100


def hud_safe_band(zoom_out: float | None = None) -> SafeBand:
    """Below the LoL scoreline, above the game's bottom bar and the minimap (720x1280)."""
    from .edits import lol_scoreline_overlay_rect

    _x, y, _w, h = lol_scoreline_overlay_rect(zoom_out)
    minimap_top = REF_H - MINIMAP_BOTTOM_MARGIN - MINIMAP_SIZE - BAND_GAP
    return SafeBand(
        top=y + h + BAND_GAP,
        bottom=min(round(REF_H * BAND_BOTTOM_FRAC), minimap_top),
    )


def words_from_segments(segments: list[dict]) -> list[dict]:
    """Caption segments -> flat `{word, start, end}` list (word timings, else even split)."""
    from .edits import explode_segments_to_words

    return [
        {"word": s["text"], "start": s["start_seconds"], "end": s["end_seconds"]}
        for s in explode_segments_to_words(segments)
    ]


def normalize_word(text: str) -> str:
    """Lower-case, punctuation-stripped form used to match emphasis words."""
    return text.strip(_STRIP).casefold()


def emphasis_set(values: Iterable[str] | None) -> frozenset[str]:
    return frozenset(normalize_word(v) for v in (values or ()))


def _ends_phrase(text: str) -> bool:
    return text.rstrip(_CLOSERS).endswith(PHRASE_END)


def group_words(
    words: list[dict], size: int = GROUP_SIZE, max_gap_s: float = MAX_GAP_S
) -> list[list[dict]]:
    """Split into groups that end at sentence/clause punctuation, a long pause, or `size` words.

    Returns copies (keeping an `emphasis` flag); blank words are dropped; the input is
    never modified.
    """
    clean = [
        {
            "word": str(w["word"]).strip(),
            "start": float(w["start"]),
            "end": float(w["end"]),
            "emphasis": bool(w.get("emphasis")),
        }
        for w in words
        if str(w.get("word", "")).strip()
    ]
    groups: list[list[dict]] = []
    for w in clean:
        prev = groups[-1][-1] if groups else None
        if (
            prev is None
            or len(groups[-1]) >= size
            or _ends_phrase(prev["word"])
            or w["start"] - prev["end"] >= max_gap_s
        ):
            groups.append([])
        groups[-1].append(w)
    return groups


def _line_width(
    words: list[str],
    scales: list[float],
    size: int,
    pop_boost: float,
    measure: Callable[[str], float] | None = None,
) -> float:
    """Estimated px width; `pop_boost` reserves room for the widest word growing."""
    if measure is not None:
        sized = [measure(escape_text(w)) * s for w, s in zip(words, scales, strict=True)]
        gaps = max(0, len(words) - 1) * measure(" ")
        extra = pop_boost * max(sized, default=0.0)
        # Allow a small margin for font hinting and differences in shaping.
        return (sum(sized) + gaps + extra) * size * 1.03
    sized = [len(w) * s for w, s in zip(words, scales, strict=True)]
    return (sum(sized) + len(words) - 1 + pop_boost * max(sized)) * size * CHAR_WIDTH


def _best_split(
    words: list[str],
    scales: list[float],
    size: int,
    pop_boost: float,
    measure: Callable[[str], float] | None = None,
) -> list[list[int]]:
    """Two lines (as index lists): the most balanced, unless a break after punctuation
    is nearly as balanced (widest line within PUNCT_SLACK of the best), which reads better."""
    idx = range(len(words))
    splits = [[list(idx[:i]), list(idx[i:])] for i in range(1, len(words))]

    def width(line: list[int]) -> float:
        return _line_width(
            [words[i] for i in line], [scales[i] for i in line], size, pop_boost, measure
        )

    def widest(split: list[list[int]]) -> float:
        return max(width(split[0]), width(split[1]))

    best = min(splits, key=widest)
    at_punct = [sp for sp in splits if _ends_phrase(words[sp[0][-1]])]
    if at_punct:
        pick = min(at_punct, key=widest)
        if widest(pick) <= widest(best) * PUNCT_SLACK:
            return pick
    return best


def layout_lines(
    words: list[str],
    *,
    max_width: float,
    base_size: int,
    max_height: float,
    pop_boost: float = 0.0,
    scales: list[float] | None = None,
    measure: Callable[[str], float] | None = None,
) -> tuple[list[list[str]], int]:
    """Largest font size (<= base) at which the words fit in <= 2 lines.

    One line is preferred at a given size, then two, then a smaller size. `scales` are
    per-word size multipliers (emphasised words). Never drops a word: if nothing fits,
    the floor size is returned anyway.
    """
    sc = scales or [1.0] * len(words)

    def fits(line: list[int], size: int) -> bool:
        w = _line_width([words[i] for i in line], [sc[i] for i in line], size, pop_boost, measure)
        return w <= max_width

    def pick(lines: list[list[int]]) -> list[list[str]]:
        return [[words[i] for i in line] for line in lines]

    everyone = list(range(len(words)))
    size = base_size
    while size >= MIN_SIZE:
        if size * LINE_HEIGHT <= max_height and fits(everyone, size):
            return [list(words)], size
        if len(words) > 1 and size * LINE_HEIGHT * MAX_LINES <= max_height:
            lines = _best_split(words, sc, size, pop_boost, measure)
            if all(fits(line, size) for line in lines):
                return pick(lines), size
        size -= 2
    if len(words) > 1:
        return pick(_best_split(words, sc, MIN_SIZE, pop_boost, measure)), MIN_SIZE
    return [list(words)], MIN_SIZE


# ---------- events ----------


def make_style(
    name: str,
    look: CaptionLook,
    play_w: int,
    play_h: int,
    band: SafeBand,
    *,
    primary: str,
    secondary: str,
) -> AssStyle:
    k = play_h / REF_H
    return AssStyle(
        name=name,
        font=look.font,
        size=round(look.size * k),
        primary=primary,
        secondary=secondary,  # karaoke: the colour before the sweep reaches a word
        outline_color=look.outline_color,
        outline=(look.box_pad if look.box else look.outline) * k,
        outline_alpha=look.box_alpha if look.box else 0.0,
        border_style=3 if look.box else 1,
        alignment=2,
        margin_l=round(look.margin_x * play_w / REF_W),
        margin_r=round(look.margin_x * play_w / REF_W),
        margin_v=play_h - band.bottom,
    )


def _group_times(
    groups: list[list[dict]], clip_start: float, lead_s: float, hold_s: float
) -> list[tuple[list[float], float]]:
    """Per group: (display start of each word, display end), clip-relative seconds."""
    out: list[tuple[list[float], float]] = []
    for g in groups:
        starts: list[float] = []
        for w in g:
            s = max(0.0, w["start"] - clip_start - lead_s)
            starts.append(max(s, starts[-1]) if starts else s)
        end = max(g[-1]["end"] - clip_start + hold_s - lead_s, starts[-1] + MIN_EVENT_S)
        out.append((starts, end))
    for i in range(len(out) - 1):  # a group never runs into the next one
        starts, end = out[i]
        nxt = out[i + 1][0][0]
        out[i] = (starts, max(min(end, nxt), starts[-1] + MIN_EVENT_S))
    return out


def _arrange(
    texts: list[str],
    flags: list[bool],
    look: CaptionLook,
    style: AssStyle,
    band: SafeBand,
    play_w: int,
    pop_boost: float,
) -> tuple[list[list[str]], str]:
    scales = [look.emphasis_scale / 100 if f else 1.0 for f in flags]
    lines, size = layout_lines(
        texts,
        max_width=play_w - style.margin_l - style.margin_r,
        base_size=style.size,
        max_height=band.bottom - band.top,
        pop_boost=pop_boost,
        scales=scales,
    )
    return lines, ("" if size == style.size else f"{{\\fs{size}}}")


def _fit_to_band(
    texts: list[str],
    flags: list[bool],
    look: CaptionLook,
    style: AssStyle,
    band: SafeBand,
    play_w: int,
    pop_boost: float,
    measure: Callable[[str], float] | None = None,
) -> tuple[list[list[str]], str]:
    """Wrap and shrink captions, reserving room for outlines and pop animation."""
    scales: list[float] = []
    if measure is not None:
        try:
            for text in [*texts, " "]:
                value = measure(escape_text(text))
                if not math.isfinite(value) or value < 0:
                    raise ValueError("Invalid caption width")
        except Exception:
            measure = None
    for text, flag in zip(texts, flags, strict=True):
        if measure is not None:
            scales.append(look.emphasis_scale / 100 if flag else 1.0)
            continue
        scale = (look.emphasis_scale / 100 if flag else 1.0) * FIT_CHAR_WIDTH / CHAR_WIDTH
        if text:
            wide = sum(1 for c in text if c in "MW@")
            scale *= 1 + 0.5 * wide / len(text)
        scales.append(scale)

    padding = 2 * style.outline + 8
    max_width = max(1.0, play_w - style.margin_l - style.margin_r - padding)
    max_height = max(1.0, band.bottom - band.top - padding)
    lines, size = layout_lines(
        texts,
        max_width=max_width,
        base_size=style.size,
        max_height=max_height * LINE_HEIGHT / FIT_LINE_HEIGHT,
        pop_boost=pop_boost,
        scales=scales,
        measure=measure,
    )

    # The general layout stops shrinking at MIN_SIZE. Ensure even unusually
    # long captions fit inside the band.
    widest = 0.0
    offset = 0
    for line in lines:
        sc = scales[offset : offset + len(line)]
        offset += len(line)
        if line:
            widest = max(widest, _line_width(line, sc, size, pop_boost, measure))
    height = len(lines) * size * FIT_LINE_HEIGHT
    ratio = min(
        1.0,
        max_width / widest if widest > 0 else 1.0,
        max_height / height if height > 0 else 1.0,
    )
    if ratio < 1.0:
        size = max(1, int(size * ratio))
    return lines, ("" if size == style.size else f"{{\\fs{size}}}")


def _pop_text(lines: list[list[str]], active: int, flags: list[bool], look: CaptionLook) -> str:
    hi, base = ass_color(look.highlight), ass_color(look.base)
    rest = f"{{\\1c{base}&\\fscx100\\fscy100}}"
    i = 0
    rendered: list[str] = []
    for line in lines:
        words = []
        for text in line:
            safe = escape_text(text)
            start = look.emphasis_scale if flags[i] else 100
            if i == active:
                end = round(start * look.pop_scale / 100)
                tag = (
                    f"{{\\1c{hi}&\\fscx{start}\\fscy{start}"
                    f"\\t(0,{look.pop_ms},\\fscx{end}\\fscy{end})}}"
                )
                words.append(f"{tag}{safe}{rest}")
            elif flags[i]:
                words.append(f"{{\\1c{hi}&\\fscx{start}\\fscy{start}}}{safe}{rest}")
            else:
                words.append(safe)
            i += 1
        rendered.append(" ".join(words))
    return "\\N".join(rendered)


def _karaoke_text(
    lines: list[list[str]], durations_cs: list[int], flags: list[bool], look: CaptionLook
) -> str:
    i = 0
    rendered: list[str] = []
    for line in lines:
        words = []
        for text in line:
            safe = escape_text(text)
            if flags[i]:
                e = look.emphasis_scale
                words.append(
                    f"{{\\kf{durations_cs[i]}\\fscx{e}\\fscy{e}}}{safe}{{\\fscx100\\fscy100}}"
                )
            else:
                words.append(f"{{\\kf{durations_cs[i]}}}{safe}")
            i += 1
        rendered.append(" ".join(words))
    return "\\N".join(rendered)


def build_caption_ass(
    words: list[dict],
    *,
    preset: str,
    play_w: int = REF_W,
    play_h: int = REF_H,
    band: SafeBand | None = None,
    clip_start: float = 0.0,
    look: CaptionLook | None = None,
    lead_s: float = LEAD_S,
    hold_s: float = HOLD_S,
    group_size: int = GROUP_SIZE,
    max_gap_s: float = MAX_GAP_S,
    emphasis: Iterable[str] | None = None,
    fit_band: bool = False,
    measure: Callable[[str], float] | None = None,
) -> str:
    """The ASS document for speech `words` (`{word, start, end[, emphasis]}`, source seconds).

    `clip_start` is the source time at which the output clip begins, so event times come
    out relative to the clip, like `edits.caption_filters`. `emphasis` is a set of words
    (any case, punctuation ignored) to render gold and larger; a word dict can also carry
    `"emphasis": True`. Hand-written cards use `caption_line.build_line_ass` instead.
    """
    if preset == "line":
        raise ValueError("preset 'line' is for hand-written cards: use build_line_ass, not words")
    if preset not in WORD_PRESETS:
        raise ValueError(f"unknown caption preset {preset!r}; expected one of {PRESETS}")
    look = look or CaptionLook()
    band = band or hud_safe_band().scaled(play_h / REF_H)
    pop = preset == "pop"
    style = make_style(
        "Pop" if pop else "Karaoke",
        look,
        play_w,
        play_h,
        band,
        primary=look.base if pop else look.highlight,
        secondary=look.base,
    )
    center_tag = ""
    if fit_band:
        style = replace(style, alignment=5, margin_v=0)
        center_y = round((band.top + band.bottom) / 2)
        center_tag = f"{{\\an5\\pos({round(play_w / 2)},{center_y})}}"
    eset = emphasis_set(emphasis)
    live = [w for w in words if float(w["end"]) > clip_start]
    groups = group_words(live, group_size, max_gap_s)
    events: list[AssEvent] = []
    for g, (starts, end) in zip(
        groups, _group_times(groups, clip_start, lead_s, hold_s), strict=True
    ):
        flags = [w["emphasis"] or normalize_word(w["word"]) in eset for w in g]
        texts = [(w["word"].upper() if look.uppercase else w["word"]) for w in g]
        if fit_band:
            lines, size_tag = _fit_to_band(
                texts, flags, look, style, band, play_w, POP_BOOST if pop else 0.0, measure
            )
            size_tag = center_tag + size_tag
        else:
            lines, size_tag = _arrange(
                texts, flags, look, style, band, play_w, POP_BOOST if pop else 0.0
            )
        if pop:
            bounds = [*starts[1:], end]
            for i, (a, b) in enumerate(zip(starts, bounds, strict=True)):
                text = size_tag + _pop_text(lines, i, flags, look)
                events.append(AssEvent(a, max(b, a + MIN_EVENT_S), style.name, text))
        else:
            edges = [*starts, end]
            cum = [round((e - edges[0]) * 100) for e in edges]
            durations = [cum[i + 1] - cum[i] for i in range(len(g))]
            text = size_tag + _karaoke_text(lines, durations, flags, look)
            events.append(AssEvent(starts[0], end, style.name, text))
    return render_ass(play_w, play_h, [style], events)
