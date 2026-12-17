"""Full-colour emoji images for the title banner (I/O: font files and PNGs).

The colour emoji come from the emoji font already installed on the machine
(`settings.caption_emoji_font_path`: Segoe UI Emoji on Windows, Noto Color Emoji on
Linux, Apache-2.0 / OFL-1.1), drawn with PIL `embedded_color=True`. No font or image
is kept in the repo. Everything here fails safe: when the font is missing or cannot
draw an emoji, the caller gets None and the banner keeps libass's outlined glyph.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .title_banner import trailing_emoji

NOTO_COLOR_PX = 109  # Noto Color Emoji is a bitmap font: it only loads at this size
EMOJI_HEIGHT = 0.98  # emoji height vs the text line's ink height
EMOJI_GAP = 0.22  # gap between the text and the emoji, in emoji heights
LINE_BOX = 1.2  # ASS line box, in font sizes


@dataclass(frozen=True)
class EmojiImage:
    path: str
    width: int
    height: int


def _tables(data: bytes) -> dict[bytes, int]:
    n = struct.unpack(">H", data[4:6])[0]
    return {
        data[12 + 16 * i : 16 + 16 * i]: struct.unpack(">I", data[20 + 16 * i : 24 + 16 * i])[0]
        for i in range(n)
    }


def libass_scale(font_path: str) -> float:
    """How much smaller than its nominal size libass draws a face.

    libass sizes a font so its OS/2 win ascent + descent equal the ASS font size, while
    PIL (and FreeType) use the em square. Falls back to 1.0 if the file can't be read."""
    try:
        data = Path(font_path).read_bytes()
        t = _tables(data)
        upem = struct.unpack(">H", data[t[b"head"] + 18 : t[b"head"] + 20])[0]
        win_a, win_d = struct.unpack(">HH", data[t[b"OS/2"] + 74 : t[b"OS/2"] + 78])
        return upem / (win_a + win_d) if win_a + win_d else 1.0
    except (OSError, KeyError, struct.error):
        return 1.0


def render_emoji(chars: str, px: int, font_path: str | None, out_png: Path) -> EmojiImage | None:
    """Draw `chars` in colour, `px` tall, into `out_png`. None when it can't be drawn."""
    if not font_path or not Path(font_path).is_file() or px < 2:
        return None
    try:
        font = ImageFont.truetype(font_path, NOTO_COLOR_PX)
        canvas = Image.new("RGBA", (NOTO_COLOR_PX * 3 * len(chars), NOTO_COLOR_PX * 3))
        ImageDraw.Draw(canvas).text(
            (NOTO_COLOR_PX // 2, NOTO_COLOR_PX // 2), chars, font=font, embedded_color=True
        )
        box = canvas.getbbox()
        if box is None or canvas.getchannel("A").getextrema()[1] == 0:
            return None
        im = canvas.crop(box)
        if len(set(im.convert("RGB").getdata())) < 8:
            return None  # a monochrome outline, not a colour emoji
        w = max(1, round(px * im.width / im.height))
        im = im.resize((w, px), Image.LANCZOS)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        im.save(out_png)
        return EmojiImage(out_png.as_posix(), w, px)
    except (OSError, ValueError):
        return None


def text_ink(line: str, size: int, font_path: str) -> tuple[float, float, float] | None:
    """(ink width, ink top, ink bottom) of `line` as libass draws it at ASS `size`.

    Top/bottom are px below the line's top anchor. None if the font can't be read."""
    try:
        font = ImageFont.truetype(font_path, size)
        left, top, right, bottom = font.getbbox(line)
    except (OSError, ValueError):
        return None
    s = libass_scale(font_path)
    return (right - left) * s, top * s, bottom * s


@dataclass(frozen=True)
class EmojiSlot:
    """Where the colour emoji goes, and how far to move the text to keep it centred."""

    x: int
    y: int
    shift_x: int
    image: EmojiImage


def place_emoji(
    title_text: str,
    last_line: list[str],
    *,
    size: int,
    n_lines: int,
    top: int,
    center_x: int,
    font_path: str,
    emoji_font: str | None,
    out_png: Path,
) -> EmojiSlot | None:
    """Slot for the trailing emoji of `title_text` after `last_line`, or None (fail safe)."""
    emoji = trailing_emoji(title_text)[1]
    if not emoji:
        return None
    ink = text_ink(" ".join(last_line), size, font_path)
    if ink is None:
        return None
    text_w, ink_top, ink_bottom = ink
    px = max(2, round((ink_bottom - ink_top) * EMOJI_HEIGHT))
    image = render_emoji("".join(emoji), px, emoji_font, out_png)
    if image is None:
        return None
    gap = round(px * EMOJI_GAP)
    group = text_w + gap + image.width
    text_left = center_x - group / 2
    line_top = top + (n_lines - 1) * size * LINE_BOX
    y = round(line_top + (ink_top + ink_bottom) / 2 - image.height / 2)
    return EmojiSlot(round(text_left + text_w + gap), y, -round((gap + image.width) / 2), image)


def emoji_overlay_graph(base: str, slot: EmojiSlot, out: str, tag: str = "temoji") -> str:
    """filter_complex fragment: lay the emoji PNG on [base] and label the result [out]."""
    path = slot.image.path
    if "'" in path:
        raise ValueError("single quotes in the emoji image path are not supported")
    esc = path.replace("\\", "/").replace(":", "\\:")
    return (
        f"movie='{esc}',format=rgba[{tag}];"
        f"[{base}][{tag}]overlay={slot.x}:{slot.y}:eof_action=repeat[{out}]"
    )
