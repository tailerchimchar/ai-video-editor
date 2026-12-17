"""Glue between `caption_ass` (pure) and `edits.apply_caption`.

Everything `apply_caption` needs to burn pop/karaoke captions through libass:
the style gate (flag + aspect), the font folder, the sidecar `.ass` file next to
the output, and the `ass=` filter string. Only reached when a caller asks for a
style AND CAPTION_ASS_ENABLED is on; the legacy drawtext path never imports this.
"""

from __future__ import annotations

from pathlib import Path

from . import fonts
from .caption_ass import PRESETS, CaptionLook, build_caption_ass, words_from_segments
from .caption_line import build_line_ass
from .config import settings
from .edits import _escape_fontfile_path

ASS_ASPECTS = ("9:16", "9:16_hud")  # captions are laid out for the 720x1280 frame
DEFAULT_FAMILY = "Impact"


def check_ass_style(style: str | None, aspect: str, *, enabled: bool) -> str | None:
    """None for the legacy drawtext path, else the validated preset name.

    Raises ValueError (the router turns it into a 400) for a style that cannot
    be honoured, rather than quietly drawing something else.
    """
    if style in (None, "", "default"):
        return None
    if style not in PRESETS:
        raise ValueError(f"unknown caption style {style!r}; expected 'default' or one of {PRESETS}")
    if not enabled:
        raise ValueError(
            f"caption style {style!r} requires CAPTION_ASS_ENABLED=true "
            "(set the flag in config / .env to enable word-by-word captions)"
        )
    if aspect not in ASS_ASPECTS:
        raise ValueError(
            f"caption style {style!r} needs a vertical aspect {ASS_ASPECTS}, got {aspect!r}"
        )
    return style


def fonts_dir_and_family() -> tuple[str, str]:
    """Folder libass should search and the family name to ask for.

    The Impact face when one resolves (configured, else the per-OS stand-ins in
    `fonts`), otherwise the folder of the regular caption font. The family is
    read from the font file so a stand-in such as Anton is requested by its own
    name; unreadable files fall back to "Impact".
    """
    path = fonts.resolve("impact", settings.caption_impact_font_path)
    if path is None:
        return str(Path(settings.caption_font_path).parent), DEFAULT_FAMILY
    return str(Path(path).parent), _family_of(path)


_PLAIN_STYLES = ("", "Regular", "Bold", "Italic", "Bold Italic")


def face_family(name: tuple[str, str]) -> str:
    """The family name to ask libass for, from a font's (family, style) pair.

    A weight such as ExtraBold or SemiBold is its own family name in the font ("Barlow
    Condensed ExtraBold"); asking for the plain family would draw the Regular face instead.
    """
    family, style = name
    if not family:
        return DEFAULT_FAMILY
    return family if style in _PLAIN_STYLES else f"{family} {style}"


def _family_of(path: str) -> str:
    try:
        from PIL import ImageFont

        return face_family(ImageFont.truetype(path, 20).getname())
    except (OSError, ImportError):
        return DEFAULT_FAMILY


def ass_filter(ass_path: str, fonts_dir: str) -> str:
    """`ass='<file>':fontsdir='<dir>'`, quoted and escaped like the drawtext font path."""
    if "'" in ass_path or "'" in fonts_dir:
        raise ValueError("single quotes in the caption sidecar or fonts path are not supported")
    return f"ass='{_escape_fontfile_path(ass_path)}':fontsdir='{_escape_fontfile_path(fonts_dir)}'"


def _segment_emphasis(segments: list[dict]) -> list[str]:
    """Words the segments themselves mark for emphasis (`emphasis`: a word or a list)."""
    out: list[str] = []
    for seg in segments:
        value = seg.get("emphasis")
        out += [value] if isinstance(value, str) else list(value or [])
    return out


def _cards(segments: list[dict]) -> list[dict]:
    """One card per segment; `role` and `position` ride along when a segment has them."""
    return [
        {
            "start": s["start_seconds"],
            "end": s["end_seconds"],
            "text": s.get("text") or "",
            **{k: s[k] for k in ("role", "position") if s.get(k) is not None},
        }
        for s in segments
    ]


def with_card_defaults(
    segments: list[dict], *, role: str | None, position: str | float | None
) -> list[dict]:
    """Copies of the segments with a request-wide role/position where a segment has none."""
    given = {"role": role, "position": position}
    return [
        {**{k: v for k, v in given.items() if v is not None and k not in s}, **s} for s in segments
    ]


def check_card_options(
    style: str | None, *, role: str | None, position: str | float | None
) -> None:
    """Raise ValueError (a 400) for a role/position the `line` style cannot honour."""
    if role is None and position is None:
        return
    if style != "line":
        raise ValueError("role and position apply to the hand-written cards of style 'line'")
    # the builder owns the rules; one throwaway card checks them
    build_line_ass([{"text": "x", "start": 0, "end": 1, "role": role, "position": position}])


def ass_caption_vf(
    segments: list[dict],
    *,
    preset: str,
    clip_start: float,
    out_path: str,
    emphasis: list[str] | None = None,
) -> str:
    """Write `<out>.ass` beside the output and return the `ass=` filter for it.

    `pop` / `karaoke` are speech presets (word groups, from the segments' word timings).
    `line` is for hand-written cards: each segment shows whole, never chunked into words.
    `emphasis` (and a segment's own `emphasis` word or list) marks words to render gold
    and larger; at most one word per `line` card.

    The sidecar is kept: it is a few KB, shows exactly what was burned in, and
    nothing here deletes anything.
    """
    folder, family = fonts_dir_and_family()
    look = CaptionLook(font=family)
    marked = [*(emphasis or []), *_segment_emphasis(segments)]
    if preset == "line":
        doc = build_line_ass(_cards(segments), clip_start=clip_start, look=look, emphasis=marked)
    else:
        doc = build_caption_ass(
            words_from_segments(segments),
            preset=preset,
            clip_start=clip_start,
            look=look,
            emphasis=marked,
        )
    sidecar = Path(out_path).with_suffix(".ass")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(doc, encoding="utf-8")
    return ass_filter(sidecar.as_posix(), folder)
