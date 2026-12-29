"""Blank the areas that show player names before a Valorant frame leaves the box.

The measured regions are used whatever VALORANT_CALIBRATED_PROFILE_ENABLED says:
that flag picks the regions the rest of the app reads, and privacy must not
depend on it. With the flag off the guessed kill feed box is blanked as well.
A missing region raises, so an unmasked frame is never sent.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PIL import Image, ImageDraw

from ..config import settings

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 as fractions

NAME_REGIONS = ("killfeed", "tab_names")
SOURCE_ASPECT = 16 / 9
OUT_W, OUT_H = 720, 1280
PAD = 0.01


def _rect(r) -> Rect:
    return (max(0.0, r.x - PAD), max(0.0, r.y - PAD),
            min(1.0, r.x + r.w + PAD), min(1.0, r.y + r.h + PAD))  # fmt: skip


def source_rects() -> list[Rect]:
    """Name areas on a 16:9 source frame."""
    from ..profiles import load_profile

    profile = load_profile("valorant")
    rects = []
    for name in NAME_REGIONS:
        region = profile.calibrated_regions.get(name)
        if region is None:
            raise ValueError(f"no calibrated region {name!r} to mask")
        rects.append(_rect(region))
    if not settings.valorant_calibrated_profile_enabled and "killfeed" in profile.regions:
        rects.append(_rect(profile.regions["killfeed"]))
    return rects


def short_rects(*, overlays: bool, cut_top: float = 0.0) -> list[Rect]:
    """The same areas where the 9:16 layout of `apply_short_overlays` puts them:
    `plain_hud_9x16` with overlays, else the Valorant layout and its kill feed inset."""
    zoom = float(settings.shorts_zoom_out)
    crop_w = 9 / 16 * zoom / SOURCE_ASPECT  # fraction of the source width
    left = (1 - crop_w) / 2
    fg_h = OUT_W * (1 - cut_top) / (crop_w * SOURCE_ASPECT)
    fg_y = (OUT_H - fg_h) / 2

    def y_of(v: float) -> float:
        return (fg_y + (max(v, cut_top) - cut_top) / (1 - cut_top) * fg_h) / OUT_H

    out = []
    for x0, y0, x1, y1 in source_rects():
        a, b = max(0.0, (x0 - left) / crop_w), min(1.0, (x1 - left) / crop_w)
        if a < b and y1 > cut_top:
            out.append((a, y_of(y0), b, y_of(y1)))
    if not overlays:
        # edits._cropped_hud_valorant: a 0.22 x 0.12 crop, 420 wide, at right 16, top 110.
        inset_h = 420 * 0.12 / (0.22 * SOURCE_ASPECT)
        out.append(((OUT_W - 436 - 8) / OUT_W, 102 / OUT_H, 1.0, (118 + inset_h) / OUT_H))
    return out


def blank(frames: Iterable[Path], rects: list[Rect]) -> None:
    """Paint `rects` black in each frame, in place."""
    for path in frames:
        with Image.open(path) as im:
            img = im.convert("RGB")
        w, h = img.size
        draw = ImageDraw.Draw(img)
        for x0, y0, x1, y1 in rects:
            draw.rectangle((int(x0 * w), int(y0 * h), round(x1 * w), round(y1 * h)), fill=0)
        img.save(path, format="JPEG", quality=90)


def blank_short(frames: Iterable[Path], *, overlays: bool, cut_top: float = 0.0) -> None:
    """Mask frames of the rendered montage; a landscape frame is masked as source."""
    tall, wide = short_rects(overlays=overlays, cut_top=cut_top), source_rects()
    for path in frames:
        with Image.open(path) as im:
            w, h = im.size
        blank([path], tall if h > w else wide)
