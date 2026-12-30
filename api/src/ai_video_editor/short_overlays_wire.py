"""Glue for the Shorts overlays: the KDA bar and the top title banner.

The pure parts live in `kda_bar` and `title_banner`; this module checks a request
against the flags (SHORTS_KDA_BAR_ENABLED, SHORTS_TITLE_BANNER_ENABLED, both default
off), writes the title's `.title.ass` sidecar next to the output and returns the
`ass=` filter for it. Fonts come from the caption code (CAPTION_IMPACT_FONT_PATH).
"""

from __future__ import annotations

import re
from pathlib import Path

from .caption_ass import hud_safe_band
from .caption_ass_wire import ass_filter, fonts_dir_and_family
from .kda_bar import KdaBarLayout, kda_bar_rect
from .title_banner import TitleLook, TitleSpec, build_title_ass, check_title, trailing_emoji
from .title_emoji import EmojiSlot, emoji_overlay_graph, place_emoji

GAP = 8  # px of air (720x1280) between the title, the KDA bar and the caption band
PRESET_TITLE_S = 4.0  # the Shorts preset's title length


def check_short_overlays(
    *,
    kda_bar: bool,
    title: TitleSpec | None,
    game: str | None,
    kda_enabled: bool,
    title_enabled: bool,
    valorant_enabled: bool = False,
    callouts: bool = False,
) -> None:
    """Raise ValueError (the router turns it into a 400) for a request we cannot honour.

    With `valorant_enabled` (VALORANT_OVERLAYS_ENABLED) `kda_bar` on Valorant means
    the Valorant score strip, and `callouts` adds its banners and multi-kill pops."""
    if callouts or (valorant_enabled and kda_bar and game and "valorant" in game.lower()):
        if not valorant_enabled:
            raise ValueError("valorant_callouts requires VALORANT_OVERLAYS_ENABLED=true")
        if not (game and "valorant" in game.lower()):
            raise ValueError("valorant_callouts is only available for Valorant")
        if title is None:
            return
        kda_bar = False
    if not kda_bar and title is None:
        raise ValueError("nothing to draw: ask for kda_bar and/or a title")
    if kda_bar and not kda_enabled:
        raise ValueError("kda_bar requires SHORTS_KDA_BAR_ENABLED=true")
    if kda_bar and game and "valorant" in game.lower():
        raise ValueError("kda_bar reads League's score strip; it is not available for Valorant")
    if title is not None:
        if not title_enabled:
            raise ValueError("title requires SHORTS_TITLE_BANNER_ENABLED=true")
        check_title(title)


def title_bottom(kda_bar: bool, layout: KdaBarLayout | None = None) -> int:
    """Lowest px (720x1280) the title may reach: above the KDA bar, else the caption band."""
    if kda_bar:
        return kda_bar_rect(layout=layout)[1] - GAP
    return hud_safe_band().top - GAP


def _impact_font_path() -> str | None:
    from . import fonts
    from .config import settings

    return fonts.resolve("impact", settings.caption_impact_font_path)


def _emoji_font_path() -> str | None:
    from . import fonts
    from .config import settings

    return fonts.resolve("emoji", settings.caption_emoji_font_path)


def title_banner(
    spec: TitleSpec,
    *,
    duration: float,
    out_path: str,
    kda_bar: bool,
    play_w: int = 720,
    play_h: int = 1280,
    title_font: str | None = None,
) -> tuple[str, EmojiSlot | None]:
    """Write `<out>.title.ass` (and `<out>.title_emoji.png` when a colour emoji is drawn)
    beside the output; return the `ass=` filter and the emoji slot (None = no colour emoji).

    A trailing emoji becomes a full-colour image laid right after the text, and the ASS
    text leaves it out so libass draws no outline glyph behind it. When the colour emoji
    can't be drawn, the emoji stays in the text as libass's outlined glyph (fail safe).
    Sidecars are kept (a few KB, they show exactly what was burned in)."""
    if title_font:
        from .caption_ass_wire import _family_of

        if not Path(title_font).is_file():
            raise ValueError(f"title font not found: {title_font}")
        folder, family = str(Path(title_font).parent), _family_of(title_font)
    else:
        folder, family = fonts_dir_and_family()
    look = TitleLook(font=family)
    bottom = title_bottom(kda_bar)
    out = Path(out_path)
    slot = None
    font_path = title_font or _impact_font_path()
    if trailing_emoji(spec.text)[1] and font_path:
        lines, size = title_lines_for(spec, bottom, play_w, play_h, look)
        slot = place_emoji(
            spec.text,
            lines[-1],
            size=size,
            n_lines=len(lines),
            top=round(look.top * play_h / 1280),
            center_x=round(play_w / 2),
            font_path=font_path,
            emoji_font=_emoji_font_path(),
            out_png=out.with_name(out.stem + ".title_emoji.png"),
        )
    doc = build_title_ass(
        spec,
        duration=duration,
        bottom=bottom,
        play_w=play_w,
        play_h=play_h,
        look=look,
        drop_trailing_emoji=slot is not None,
        shift_x=slot.shift_x if slot else 0,
    )
    sidecar = out.with_name(out.stem + ".title.ass")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(doc, encoding="utf-8")
    return ass_filter(sidecar.as_posix(), folder), slot


def title_lines_for(spec, bottom, play_w, play_h, look):
    from .title_banner import title_lines

    return title_lines(
        spec,
        bottom=bottom,
        play_w=play_w,
        play_h=play_h,
        look=look,
        drop_trailing_emoji=True,
    )


def title_banner_vf(
    spec: TitleSpec,
    *,
    duration: float,
    out_path: str,
    kda_bar: bool,
    play_w: int = 720,
    play_h: int = 1280,
) -> str:
    """The `ass=` filter for the title (see `title_banner`)."""
    return title_banner(
        spec, duration=duration, out_path=out_path, kda_bar=kda_bar, play_w=play_w, play_h=play_h
    )[0]


def title_chain(ass_vf: str, slot: EmojiSlot | None, out: str = "out") -> str:
    """See below; `out` is the label the caller's graph expects at the end."""
    chain = _title_chain(ass_vf, slot)
    return chain if slot is None else chain[: -len("[temojid]")] + f"[{out}]"


def _title_chain(ass_vf: str, slot: EmojiSlot | None) -> str:
    """Filter-complex fragment for the title step: the ASS banner, then the colour emoji.

    Starts right after an input label and ends unlabelled (the caller adds `[out]`)."""
    if slot is None:
        return ass_vf
    return f"{ass_vf}[ttxt];" + emoji_overlay_graph("ttxt", slot, "temojid")


def limit_title(chain: str, seconds: float) -> str:
    """Stop a colour emoji with its title; the ASS text already ends on time."""
    return chain.replace(":eof_action=repeat[", f":enable='lt(t,{seconds:g})':eof_action=repeat[")


def ass_spans(doc: str) -> list[tuple[float, float]]:
    """Merged (start, end) seconds covered by an ASS document's events."""

    def sec(v: str) -> float:
        h, m, s = v.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    spans = sorted(
        (sec(f[1]), sec(f[2]))
        for f in (ln.split(",", 3) for ln in doc.splitlines() if ln.startswith("Dialogue:"))
    )
    out: list[tuple[float, float]] = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


# ---------- word-timed caption position ----------

CAPTION_POSITIONS = ("band", "top", "center")  # or a number 0..1, the caption's centre


def check_caption_position(position: object) -> None:
    """ValueError for a caption position the renderer cannot honour."""
    if position is None or position in CAPTION_POSITIONS:
        return
    if isinstance(position, str):
        try:
            position = float(position)
        except ValueError:
            position = None
    if isinstance(position, int | float) and not isinstance(position, bool) and 0 <= position <= 1:
        return
    raise ValueError(
        f"unknown caption position {position!r}; expected {CAPTION_POSITIONS} or a number 0..1"
    )


def _play_res(doc: str) -> tuple[int, int]:
    """The document's own PlayRes (positions are in those coordinates)."""
    w = re.search(r"^PlayResX:\s*(\d+)", doc, re.M)
    h = re.search(r"^PlayResY:\s*(\d+)", doc, re.M)
    return (int(w.group(1)) if w else 720, int(h.group(1)) if h else 1280)


def place_captions(doc: str, position: object) -> str:
    """An ASS caption document with every event moved to `position`.

    Reuses the card placement of the `line` preset (#55): "band" leaves the caption
    band as is, "top" hangs it from the top of the band, "center" centres it in the
    frame, a number 0..1 centres it at that fraction of the height."""
    from .caption_ass import hud_safe_band
    from .caption_line import _placement

    if isinstance(position, str) and position not in CAPTION_POSITIONS:
        position = float(position)
    if position in (None, "band"):
        return doc
    place = _placement(position, hud_safe_band(), *_play_res(doc))
    out = []
    for ln in doc.splitlines():
        if ln.startswith("Dialogue:"):
            head, _, text = ln.rpartition(",,")
            # merge into the event's own opening override block, or open one
            body = place + text[1:] if text.startswith("{") else place + "}" + text
            ln = f"{head},,{{" + body
        out.append(ln)
    return "\n".join(out) + "\n"


def shorts_caption_vf(
    segments: list[dict],
    *,
    preset: str,
    clip_start: float,
    out_path: str,
    emphasis: list[str] | None = None,
    position: object = "center",
) -> str:
    """Word-timed captions for a Short, moved to `position` (default vertical centre)."""
    from .caption_ass_wire import ass_caption_vf

    check_caption_position(position)
    vf = ass_caption_vf(
        segments, preset=preset, clip_start=clip_start, out_path=out_path, emphasis=emphasis
    )
    sidecar = Path(out_path).with_suffix(".ass")
    sidecar.write_text(
        place_captions(sidecar.read_text(encoding="utf-8"), position), encoding="utf-8"
    )
    return vf
