"""Glue for the Shorts overlays: the KDA bar and the top title banner.

The pure parts live in `kda_bar` and `title_banner`; this module checks a request
against the flags (SHORTS_KDA_BAR_ENABLED, SHORTS_TITLE_BANNER_ENABLED, both default
off), writes the title's `.title.ass` sidecar next to the output and returns the
`ass=` filter for it. Fonts come from the caption code (CAPTION_IMPACT_FONT_PATH).
"""

from __future__ import annotations

from pathlib import Path

from .caption_ass import hud_safe_band
from .caption_ass_wire import ass_filter, fonts_dir_and_family
from .kda_bar import KdaBarLayout, kda_bar_rect
from .title_banner import TitleLook, TitleSpec, build_title_ass, check_title

GAP = 8  # px of air (720x1280) between the title, the KDA bar and the caption band


def check_short_overlays(
    *,
    kda_bar: bool,
    title: TitleSpec | None,
    game: str | None,
    kda_enabled: bool,
    title_enabled: bool,
) -> None:
    """Raise ValueError (the router turns it into a 400) for a request we cannot honour."""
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


def title_banner_vf(
    spec: TitleSpec,
    *,
    duration: float,
    out_path: str,
    kda_bar: bool,
    play_w: int = 720,
    play_h: int = 1280,
) -> str:
    """Write `<out>.title.ass` beside the output and return its `ass=` filter.

    The sidecar is kept (a few KB, shows exactly what was burned in)."""
    folder, family = fonts_dir_and_family()
    doc = build_title_ass(
        spec,
        duration=duration,
        bottom=title_bottom(kda_bar),
        play_w=play_w,
        play_h=play_h,
        look=TitleLook(font=family),
    )
    out = Path(out_path)
    sidecar = out.with_name(out.stem + ".title.ass")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(doc, encoding="utf-8")
    return ass_filter(sidecar.as_posix(), folder)
