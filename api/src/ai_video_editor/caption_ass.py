"""Word-by-word captions as an ASS document (pure; not wired into a render path).

Two looks, picked by name:

- `pop`: 3-word groups; the spoken word turns gold and pops to ~115%.
- `karaoke`: 3-word groups; a gold sweep runs across each word as it is said.

Captions sit in a band of the 720x1280 `9:16_hud` frame that is clear of the
score HUD (top-right) and the minimap (bottom-right), at most 2 lines, never
dropping a word. The caller (a later PR) writes the text to a file and points
ffmpeg's `ass` filter at it; nothing here touches files, ffmpeg or the clock.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ass_core import AssEvent, AssStyle, ass_color, escape_text, render_ass

PRESETS = ("pop", "karaoke")

REF_W, REF_H = 720, 1280  # the HUD frame every constant below is measured in
MINIMAP_SIZE = 240  # cropped_hud_9x16: scale=240:240, overlay=W-w-16:H-h-40
MINIMAP_BOTTOM_MARGIN = 40
BAND_GAP = 12  # px of air between a HUD element and the caption band

GROUP_SIZE = 3
MAX_GAP_S = 0.7  # a longer pause starts a new group
LEAD_S = 0.04  # show a word slightly early; eyes read before the ear hears
HOLD_S = 0.15  # keep the last word up briefly
MIN_EVENT_S = 0.06
MAX_LINES = 2
LINE_HEIGHT = 1.2
MIN_SIZE = 20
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
    size: int = 64  # at the 1280-high reference frame
    base: str = "#FFFFFF"
    highlight: str = "#FFD84A"
    outline_color: str = "#000000"
    outline: float = 5.0
    margin_x: int = 40
    uppercase: bool = True
    pop_scale: int = 115
    pop_ms: int = 80


def hud_safe_band(zoom_out: float | None = None) -> SafeBand:
    """Below the LoL scoreline, above the minimap, in 720x1280 coordinates."""
    from .edits import lol_scoreline_overlay_rect

    _x, y, _w, h = lol_scoreline_overlay_rect(zoom_out)
    return SafeBand(
        top=y + h + BAND_GAP,
        bottom=REF_H - MINIMAP_BOTTOM_MARGIN - MINIMAP_SIZE - BAND_GAP,
    )


def words_from_segments(segments: list[dict]) -> list[dict]:
    """Caption segments -> flat `{word, start, end}` list (word timings, else even split)."""
    from .edits import explode_segments_to_words

    return [
        {"word": s["text"], "start": s["start_seconds"], "end": s["end_seconds"]}
        for s in explode_segments_to_words(segments)
    ]


def group_words(
    words: list[dict], size: int = GROUP_SIZE, max_gap_s: float = MAX_GAP_S
) -> list[list[dict]]:
    """Split into groups of at most `size` words, breaking on long pauses.

    Returns copies; blank words are dropped; input is never modified.
    """
    clean = [
        {"word": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"])}
        for w in words
        if str(w.get("word", "")).strip()
    ]
    groups: list[list[dict]] = []
    for w in clean:
        prev = groups[-1][-1] if groups else None
        if prev is None or len(groups[-1]) >= size or w["start"] - prev["end"] >= max_gap_s:
            groups.append([])
        groups[-1].append(w)
    return groups


def _line_width(words: list[str], size: int, pop_boost: float) -> float:
    """Estimated px width; `pop_boost` reserves room for the widest word growing."""
    base = len(" ".join(words)) * size * CHAR_WIDTH
    return base + pop_boost * max(len(w) for w in words) * size * CHAR_WIDTH


def _best_split(words: list[str], size: int, pop_boost: float) -> list[list[str]]:
    splits = [[words[:i], words[i:]] for i in range(1, len(words))]
    return min(
        splits,
        key=lambda s: max(_line_width(s[0], size, pop_boost), _line_width(s[1], size, pop_boost)),
    )


def layout_lines(
    words: list[str],
    *,
    max_width: float,
    base_size: int,
    max_height: float,
    pop_boost: float = 0.0,
) -> tuple[list[list[str]], int]:
    """Largest font size (<= base) at which the words fit in <= 2 lines.

    One line is preferred at a given size, then two, then a smaller size.
    Never drops a word: if nothing fits, the floor size is returned anyway.
    """
    size = base_size
    while size >= MIN_SIZE:
        if size * LINE_HEIGHT <= max_height and _line_width(words, size, pop_boost) <= max_width:
            return [list(words)], size
        if len(words) > 1 and size * LINE_HEIGHT * MAX_LINES <= max_height:
            lines = _best_split(words, size, pop_boost)
            if all(_line_width(ln, size, pop_boost) <= max_width for ln in lines):
                return lines, size
        size -= 2
    if len(words) > 1:
        return _best_split(words, MIN_SIZE, pop_boost), MIN_SIZE
    return [list(words)], MIN_SIZE


# ---------- events ----------


def _style(preset: str, look: CaptionLook, play_w: int, play_h: int, band: SafeBand) -> AssStyle:
    k = play_h / REF_H
    return AssStyle(
        name="Pop" if preset == "pop" else "Karaoke",
        font=look.font,
        size=round(look.size * k),
        primary=look.base if preset == "pop" else look.highlight,
        secondary=look.base,  # karaoke: the colour before the sweep reaches a word
        outline_color=look.outline_color,
        outline=look.outline * k,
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
    group: list[dict],
    look: CaptionLook,
    style: AssStyle,
    band: SafeBand,
    play_w: int,
    pop_boost: float,
):
    texts = [(w["word"].upper() if look.uppercase else w["word"]) for w in group]
    max_w = play_w - style.margin_l - style.margin_r
    lines, size = layout_lines(
        texts,
        max_width=max_w,
        base_size=style.size,
        max_height=band.bottom - band.top,
        pop_boost=pop_boost,
    )
    return lines, ("" if size == style.size else f"{{\\fs{size}}}")


def _pop_text(lines: list[list[str]], active: int, look: CaptionLook) -> str:
    hi, base = ass_color(look.highlight), ass_color(look.base)
    popped = (
        f"{{\\1c{hi}&\\fscx100\\fscy100"
        f"\\t(0,{look.pop_ms},\\fscx{look.pop_scale}\\fscy{look.pop_scale})}}"
    )
    rest = f"{{\\1c{base}&\\fscx100\\fscy100}}"
    i = 0
    rendered: list[str] = []
    for line in lines:
        words = []
        for text in line:
            safe = escape_text(text)
            words.append(f"{popped}{safe}{rest}" if i == active else safe)
            i += 1
        rendered.append(" ".join(words))
    return "\\N".join(rendered)


def _karaoke_text(lines: list[list[str]], durations_cs: list[int]) -> str:
    i = 0
    rendered: list[str] = []
    for line in lines:
        words = []
        for text in line:
            words.append(f"{{\\kf{durations_cs[i]}}}{escape_text(text)}")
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
) -> str:
    """The ASS document for `words` (`{word, start, end}`, source-video seconds).

    `clip_start` is the source time at which the output clip begins, so event
    times come out relative to the clip, like `edits.caption_filters`.
    """
    if preset not in PRESETS:
        raise ValueError(f"unknown caption preset {preset!r}; expected one of {PRESETS}")
    look = look or CaptionLook()
    band = band or hud_safe_band().scaled(play_h / REF_H)
    style = _style(preset, look, play_w, play_h, band)
    live = [w for w in words if float(w["end"]) > clip_start]
    groups = group_words(live, group_size, max_gap_s)
    events: list[AssEvent] = []
    for g, (starts, end) in zip(
        groups, _group_times(groups, clip_start, lead_s, hold_s), strict=True
    ):
        pop_boost = POP_BOOST if preset == "pop" else 0.0
        lines, size_tag = _arrange(g, look, style, band, play_w, pop_boost)
        if preset == "pop":
            bounds = [*starts[1:], end]
            for i, (a, b) in enumerate(zip(starts, bounds, strict=True)):
                text = size_tag + _pop_text(lines, i, look)
                events.append(AssEvent(a, max(b, a + MIN_EVENT_S), style.name, text))
        else:
            edges = [*starts, end]
            cum = [round((e - edges[0]) * 100) for e in edges]
            durations = [cum[i + 1] - cum[i] for i in range(len(g))]
            events.append(
                AssEvent(starts[0], end, style.name, size_tag + _karaoke_text(lines, durations))
            )
    return render_ass(play_w, play_h, [style], events)
