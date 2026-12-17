"""Doublelift-style KDA bar for vertical Shorts (pure filter strings).

A live crop of League's own score strip (team kills vs enemy kills, the player's
K/D/A, CS and the game clock), scaled up and laid at the top centre of the 9:16
frame so it reads on a phone. It is the game's HUD, not generated text, so it
updates with the footage. Nothing here touches files, ffmpeg or settings.
"""

from __future__ import annotations

from dataclasses import dataclass

REF_W, REF_H = 720, 1280  # the vertical frame the layout numbers are measured in


@dataclass(frozen=True)
class HudStrip:
    """A HUD region as fractions of the 16:9 source frame."""

    x: float
    y: float
    w: float
    h: float

    def crop(self) -> str:
        return f"crop=iw*{self.w:.6f}:ih*{self.h:.6f}:iw*{self.x:.6f}:ih*{self.y:.6f}"

    @property
    def aspect(self) -> float:
        """Width / height in pixels on a 16:9 source."""
        return (self.w * 16) / (self.h * 9)


# Measured on 1280x720 League footage: the score panel spans x 1028-1280, y 0-21
# (text at x 1038-1264, y 6-13). The FPS / ping row under it (y 26+) is left out.
LOL_SCORE_STRIP = HudStrip(x=1028 / 1280, y=0.0, w=252 / 1280, h=22 / 720)


@dataclass(frozen=True)
class KdaBarLayout:
    """Where the bar sits, in 720x1280 pixels (scaled for other frame sizes)."""

    width: int = 600
    top: int = 140  # bottom edge ~192: above the caption band (starts at 204)


def _even(v: float) -> int:
    return max(2, round(v / 2.0) * 2)


def kda_bar_rect(
    play_w: int = REF_W,
    play_h: int = REF_H,
    layout: KdaBarLayout | None = None,
    strip: HudStrip = LOL_SCORE_STRIP,
) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the bar on a play_w x play_h frame, centred horizontally."""
    layout = layout or KdaBarLayout()
    w = _even(layout.width * play_w / REF_W)
    h = _even(w / strip.aspect)
    return ((play_w - w) // 2, round(layout.top * play_h / REF_H), w, h)


def kda_bar_graph(
    src: str,
    base: str,
    out: str,
    *,
    play_w: int = REF_W,
    play_h: int = REF_H,
    layout: KdaBarLayout | None = None,
    strip: HudStrip = LOL_SCORE_STRIP,
) -> str:
    """filter_complex fragment: crop the strip from [src] (the 16:9 source), scale it,
    overlay it on [base] (the composed vertical frame) and label the result [out]."""
    x, y, w, h = kda_bar_rect(play_w, play_h, layout, strip)
    return (
        f"[{src}]{strip.crop()},scale={w}:{h}:flags=lanczos,unsharp=5:5:0.6,setsar=1[kdabar];"
        f"[{base}][kdabar]overlay={x}:{y}[{out}]"
    )
