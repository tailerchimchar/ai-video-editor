"""ASS (Advanced SubStation Alpha) building blocks for libass / ffmpeg's `ass` filter.

Pure string helpers: no files, no ffmpeg, no settings. Callers build styles and
events, `render_ass` returns the document text and the caller decides where it
goes. Written from the public ASS format description.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEX = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

STYLE_FORMAT = (
    "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
    "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
EVENT_FORMAT = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def fmt_time(seconds: float) -> str:
    """`H:MM:SS.cc` (centiseconds). Negative input clamps to zero."""
    cs = round(max(0.0, float(seconds)) * 100)
    h, rest = divmod(cs, 360_000)
    m, rest = divmod(rest, 6_000)
    s, c = divmod(rest, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def ass_color(hex_rgb: str, alpha: float = 0.0) -> str:
    """`#RRGGBB` -> ASS `&HAABBGGRR`. `alpha` is 0 (opaque) to 1 (invisible)."""
    m = _HEX.match(hex_rgb.strip())
    if not m:
        raise ValueError(f"color must be #RRGGBB, got {hex_rgb!r}")
    rr, gg, bb = m.group(1)[0:2], m.group(1)[2:4], m.group(1)[4:6]
    a = round(min(1.0, max(0.0, alpha)) * 255)
    return f"&H{a:02X}{bb}{gg}{rr}".upper()


def escape_text(text: str) -> str:
    """Make caption text inert inside a Dialogue line.

    ASS has no escape for braces or a backslash, so they become look-alike
    characters instead: a word can never open an override block.
    """
    out = text.replace("\r\n", "\n").replace("\r", "\n")
    out = out.replace("\\", "/").replace("{", "(").replace("}", ")")
    out = _CONTROL.sub("", out)
    return out.replace("\n", "\\N")


@dataclass(frozen=True)
class AssStyle:
    name: str
    font: str
    size: int
    primary: str = "#FFFFFF"
    secondary: str = "#FFFFFF"
    outline_color: str = "#000000"
    back: str = "#000000"
    bold: bool = False
    outline: float = 4.0  # with border_style 3 this is the box padding
    outline_alpha: float = 0.0  # 0 opaque .. 1 invisible; with border_style 3 it is the box's
    border_style: int = 1  # 1 = outline + shadow, 3 = opaque box behind the text
    shadow: float = 0.0
    alignment: int = 2  # numpad layout: 2 = bottom centre
    margin_l: int = 40
    margin_r: int = 40
    margin_v: int = 0

    def line(self) -> str:
        fields = [
            self.name.replace(",", " "),
            self.font.replace(",", " "),
            str(int(self.size)),
            ass_color(self.primary),
            ass_color(self.secondary),
            ass_color(self.outline_color, alpha=self.outline_alpha),
            ass_color(self.back, alpha=0.5),
            "-1" if self.bold else "0",
            "0", "0", "0", "100", "100", "0", "0",  # italic..angle
            str(self.border_style),
            f"{self.outline:g}",
            f"{self.shadow:g}",
            str(self.alignment),
            str(self.margin_l),
            str(self.margin_r),
            str(self.margin_v),
            "1",
        ]  # fmt: skip
        return "Style: " + ",".join(fields)


@dataclass(frozen=True)
class AssEvent:
    start: float
    end: float
    style: str
    text: str  # already ASS text: tags allowed, use escape_text for raw words
    layer: int = 0

    def line(self) -> str:
        return (
            f"Dialogue: {self.layer},{fmt_time(self.start)},{fmt_time(self.end)},"
            f"{self.style.replace(',', ' ')},,0,0,0,,{self.text}"
        )


def render_ass(play_w: int, play_h: int, styles: list[AssStyle], events: list[AssEvent]) -> str:
    """The whole document. Events are emitted in time order (stable)."""
    ordered = sorted(events, key=lambda e: (e.start, e.layer))
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {int(play_w)}",
        f"PlayResY: {int(play_h)}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        f"Format: {STYLE_FORMAT}",
        *[s.line() for s in styles],
        "",
        "[Events]",
        f"Format: {EVENT_FORMAT}",
        *[e.line() for e in ordered],
        "",
    ]
    return "\n".join(lines)
