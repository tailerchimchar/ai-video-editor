"""Valorant Shorts overlays (pure): the score strip, situation banners and
multi-kill pops.

The strip takes the League KDA bar's place at the top centre. It shows the round
score and the owner's K/D/A. On an OCR storyboard both are only what was read
off the HUD; otherwise the K/D/A ticks with the recorder's events. When the
storyboard does not know the score, the game's own score is cropped live beside
the K/D/A. The only text ever drawn is numbers, `K/D/A`, `1vX`, `MATCH POINT`,
`ECO`, `ACE` and `2K`..`4K`. Nothing here zooms, freezes or retimes the footage.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import pairwise

from ..ass_core import AssEvent, AssStyle, ass_color, render_ass
from ..caption_ass import CaptionLook
from ..caption_line import build_line_ass
from ..kda_bar import REF_H, REF_W, HudStrip, kda_bar_rect
from ..story.suggest.rank import MAX_ITEMS
from .models import Kda, Round, Storyboard
from .rounds import kda_at

MAX_CALLOUTS = MAX_ITEMS  # banners + pops per Short, the League suggestion cap
BANNER_S = 2.0
POP_S = 1.2
CLUTCH_LEAD_S = 4.0  # the 1vX banner shows this long before the clutch is won
BANNER_Y = 0.39  # under the game's own round banner, above centre captions
POP_Y = 0.58  # right side, between centre captions and the game's kill emblem
POP_X = 0.84

ALLY, ENEMY, GOLD, PANEL = "#3DDCB4", "#FF5A64", "#FFD84A", "#10161C"
STRIP_W, STRIP_H = 520, 56
LIVE_W = 360  # width of the live score crop when the score is unknown
KDA_W = 260


@dataclass(frozen=True)
class Callout:
    kind: str  # "banner" | "pop"
    text: str
    start: float  # recording seconds
    end: float
    weight: int


def _c(hex_rgb: str) -> str:
    return f"\\1c{ass_color(hex_rgb)}&"


def strip_rect(live: bool = False) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the strip on the 720x1280 frame, at the KDA bar's height."""
    top = kda_bar_rect()[1]
    w = LIVE_W + KDA_W if live else STRIP_W
    return ((REF_W - w) // 2, top, w, STRIP_H)


def _rounds_in(board: Storyboard, start: float, end: float) -> list[Round]:
    return [r for r in board.rounds if r.start_s < end and r.end_s > start]


def needs_live_score(board: Storyboard, start: float, end: float) -> bool:
    rounds = _rounds_in(board, start, end)
    return not rounds or any(r.score is None for r in rounds)


def _round_callouts(r: Round, start: float) -> list[Callout]:
    o, out = r.outcome, []
    opening = max(start, r.start_s)

    def banner(text, at, weight):
        out.append(Callout("banner", text, at, at + BANNER_S, weight))

    if o.ace:
        banner("ACE", r.kills[4].t_s, 9)
    if o.clutch and o.clutch_size:
        won_at = o.clutch_s if o.clutch_s is not None else r.end_s
        banner(f"1v{o.clutch_size}", max(opening, won_at - CLUTCH_LEAD_S), 4 + o.clutch_size)
    if r.match_point:
        banner("MATCH POINT", opening, 3)
    if r.buy == "eco":
        banner("ECO", opening, 2)
    for n, k in enumerate(r.kills[1:4], start=2):  # the fifth kill is the ACE banner
        out.append(Callout("pop", f"{n}K", k.t_s, k.t_s + POP_S, n))
    return out


def callouts(board: Storyboard, start: float, end: float) -> list[Callout]:
    """The strongest `MAX_CALLOUTS` callouts inside the clip, in time order. Two
    callouts of one kind never overlap: a later one cuts the earlier short, and
    a banner that would start under another waits for it."""
    found = [
        c
        for r in _rounds_in(board, start, end)
        for c in _round_callouts(r, start)
        if start <= c.start < end - 0.3
    ]
    found = sorted(found, key=lambda c: (-c.weight, c.start))[:MAX_CALLOUTS]
    placed: list[Callout] = []
    for kind in ("banner", "pop"):
        row: list[Callout] = []
        for c in sorted((c for c in found if c.kind == kind), key=lambda c: (c.start, -c.weight)):
            if row and c.start < row[-1].end:
                if kind == "banner":
                    c = replace(c, start=row[-1].end, end=row[-1].end + BANNER_S)
                else:
                    row[-1] = replace(row[-1], end=c.start)
            if c.start < end - 0.3:
                row.append(replace(c, end=min(c.end, end)))
        placed += [c for c in row if c.end > c.start]
    return sorted(placed, key=lambda c: c.start)


def callout_cards(items: list[Callout]) -> list[dict]:
    return [
        {
            "text": c.text,
            "start": c.start,
            "end": c.end,
            "position": BANNER_Y if c.kind == "banner" else POP_Y,
        }
        for c in items
    ]


def _box(x: int, y: int, w: int, h: int) -> str:
    return f"{{\\an7\\pos({x},{y})\\p1}}m 0 0 l {w} 0 {w} {h} 0 {h}{{\\p0}}"


def ocr_kda_at(board: Storyboard, t: float) -> Kda | None:
    """The latest HUD read at `t`, if it was taken in or still holds for the
    round being played. None when the HUD gave nothing usable."""
    r = next((r for r in reversed(board.rounds) if r.start_s <= t), None)
    if r is None:
        return None
    inside = [k for k in board.kda_reads if r.start_s <= k.t_s <= t]
    return inside[-1].kda if inside else r.kda_before


def strip_ass(board: Storyboard, start: float, end: float, *, font: str = "Impact") -> str:
    """The strip's ASS document; times are relative to the clip."""
    live = needs_live_score(board, start, end)
    x, y, w, h = strip_rect(live)
    dur = end - start
    panel = AssStyle("Panel", font, 20, primary=PANEL, outline=0, alignment=7)
    text = AssStyle("Strip", font, 54, outline=2, alignment=5, margin_l=0, margin_r=0)
    events = [AssEvent(0, dur, "Panel", _box(x, y, w, h))]
    rounds = _rounds_in(board, start, end)
    cuts = {start, end}
    if board.ocr:
        cuts |= {k.t_s for k in board.kda_reads if start < k.t_s < end}
        if board.final_score and start < board.final_score.t_s < end:
            cuts.add(board.final_score.t_s)
    else:
        cuts |= {
            e.t_s
            for e in board.events
            if e.type in ("kill", "death", "assist") and start < e.t_s < end
        }
    if not live:
        cuts |= {r.start_s for r in rounds[1:] if start < r.start_s < end}
    mid = y + h // 2

    def put(a: float, b: float, cx: int, body: str) -> None:
        events.append(AssEvent(a - start, b - start, "Strip", f"{{\\pos({cx},{mid})}}{body}", 1))

    for a, b in pairwise(sorted(cuts)):
        k = ocr_kda_at(board, a) if board.ocr else kda_at(board.events, a)
        label = ""
        if k is not None:
            kda = f"{k.kills}/{k.deaths}/{k.assists}"
            label = f"{{{_c(GOLD)}\\fs36}}K/D/A {{\\fs54{_c('#FFFFFF')}}}{kda}"
        if live:
            if label:
                put(a, b, x + LIVE_W + KDA_W // 2, label)
            continue
        r = next((r for r in reversed(rounds) if r.start_s <= a), rounds[0])
        s = r.score
        if board.final_score and a >= board.final_score.t_s:
            s = board.final_score.score
        score = f"{{{_c(ALLY)}}}{s.ally}{{{_c('#FFFFFF')}}} - {{{_c(ENEMY)}}}{s.enemy}"
        if not label:
            put(a, b, x + w // 2, score)
            continue
        put(a, b, x + 125, score)
        put(a, b, x + w - 150, label)
    return render_ass(REF_W, REF_H, [panel, text], events)


def callouts_ass(items: list[Callout], start: float, *, font: str = "Impact") -> str:
    """Banners and pops through the shared `line` card preset (one text pop-in)."""
    look = CaptionLook(font=font, base=GOLD, size=96, margin_x=20)
    doc = build_line_ass(callout_cards(items), clip_start=start, look=look)
    y = round(POP_Y * REF_H)
    return doc.replace(f"\\pos({REF_W // 2},{y})", f"\\pos({round(POP_X * REF_W)},{y})")


def overlay_graph(base: str, out: str, *, strip_vf: str, callouts_vf: str,
                  live: HudStrip | None) -> str:  # fmt: skip
    """filter_complex fragment from [base] to [out]. With `live`, the caller
    provides the untouched source as [valsrc]."""
    chain = ",".join(v for v in (strip_vf, callouts_vf) if v) or "null"
    if live is None:
        return f"[{base}]{chain}[{out}]"
    x, y, _w, h = strip_rect(True)
    lh = round(LIVE_W / live.aspect / 2) * 2
    return (
        f"[{base}]{chain}[valtxt];"
        f"[valsrc]{live.crop()},scale={LIVE_W}:{lh}:flags=lanczos,setsar=1[vallive];"
        f"[valtxt][vallive]overlay={x}:{y + (h - lh) // 2}[{out}]"
    )
