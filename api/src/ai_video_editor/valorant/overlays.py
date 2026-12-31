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
from .models import Kda, Round, Score, ScoreRead, Storyboard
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


POLISH_CAP_MONTAGE = 3
POLISH_CAP = 2
MAX_SHIFT_S = 1.0  # a callout moved further than this is off its beat
# Higher wins: 1vX > 4K/3K > MATCH POINT > ACE > 2K > ECO.
_TIER = {"4K": 4, "3K": 4, "MATCH POINT": 3, "ACE": 2, "2K": 1, "ECO": 0}


def _priority(c: Callout) -> tuple[int, int]:
    return (_TIER.get(c.text, 5), c.weight)


def _free_start(c: Callout, busy: list[tuple[float, float]], end: float) -> float | None:
    """The earliest start at most MAX_SHIFT_S late that clears every busy span."""
    length = c.end - c.start
    at = c.start
    while True:
        hit = [b for a, b in busy if at < b and a < at + length]
        if not hit:
            return at
        at = max(hit)
        if at - c.start > MAX_SHIFT_S + 1e-6 or at > end - 0.3:
            return None


def plan_callouts(
    board: Storyboard,
    segments: list[tuple[float, float]],
    *,
    busy: list[tuple[float, float]] | None = None,
    montage: bool | None = None,
) -> tuple[list[list[Callout]], list[str]]:
    """Callouts for one Short made of `segments`: (kept per segment, drop notes).

    `busy` spans (title, captions; recording seconds) are never covered. Within a
    tier, callouts in segments that have none yet go first, then the one furthest
    from those already kept."""
    if montage is None:
        montage = len(segments) > 1
    cap = POLISH_CAP_MONTAGE if montage else POLISH_CAP
    offsets, total = [], 0.0
    for a, b in segments:
        offsets.append(total)
        total += b - a
    pool = [
        (i, replace(c, end=min(c.end, b)))
        for i, (a, b) in enumerate(segments)
        for r in _rounds_in(board, a, b)
        for c in _round_callouts(r, a)
        if a <= c.start < b - 0.3
    ]
    kept: list[list[Callout]] = [[] for _ in segments]
    taken: list[float] = []
    notes: list[str] = []

    def where(i: int, c: Callout) -> float:
        return offsets[i] + c.start - segments[i][0]

    def spread(p: tuple[int, Callout]):
        gap = min((abs(where(*p) - t) for t in taken), default=0.0)
        return (not kept[p[0]], gap, -where(*p))

    def note(c: Callout, why: str) -> None:
        notes.append(f"{c.text} at {c.start:.1f}s dropped: {why}")

    while pool:
        if len(taken) >= cap:
            for _i, c in sorted(pool, key=lambda p: where(*p)):
                note(c, f"over the cap of {cap}")
            break
        best = max(_priority(c) for _i, c in pool)
        pick = max((p for p in pool if _priority(p[1]) == best), key=spread)
        pool.remove(pick)
        i, c = pick
        spans = [*(busy or []), *((k.start, k.end) for k in kept[i])]
        at = _free_start(c, spans, segments[i][1])
        if at is None:
            note(c, "overlaps the title, a caption or another callout")
            continue
        moved = replace(c, start=at, end=min(at + c.end - c.start, segments[i][1]))
        kept[i].append(moved)
        taken.append(where(i, moved))
    for row in kept:
        row.sort(key=lambda c: c.start)
    return kept, notes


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


def _segment_final(board: Storyboard, start: float, end: float) -> ScoreRead | None:
    """Switch at the recorded match end. A clip entirely after that end keeps
    the final score; a clip before it keeps its pre-final score."""
    rounds = sorted(board.rounds, key=lambda r: r.start_s)
    events = [(e.t_s, e.type) for e in board.events if e.type in ("victory", "defeat")]
    if board.strip_defeat_s is not None:
        events.append((board.strip_defeat_s, "defeat"))
    if not rounds:
        at = min((t for t, _ in events), default=None)
        if board.final_score is None:
            return None
        at = at if at is not None else board.final_score.t_s
        return ScoreRead(t_s=at, score=board.final_score.score) if at < end else None

    last = rounds[-1]
    if end <= last.start_s:
        return None
    events = [(t, kind) for t, kind in events if t >= last.start_s]
    final = board.final_score
    if final is not None:
        score = final.score
    else:
        source = last.score
        if source is None:
            return None
        if any(kind == "victory" for _, kind in events):
            if source.ally >= 99:
                return None
            score = Score(ally=source.ally + 1, enemy=source.enemy)
        elif any(kind == "defeat" for _, kind in events):
            if source.enemy >= 99:
                return None
            score = Score(ally=source.ally, enemy=source.enemy + 1)
        else:
            return None

    # Older or OCR-only storyboards may have only the final HUD reading.
    at = min((t for t, _ in events), default=final.t_s if final is not None else None)
    if at is None or at >= end:
        return None
    return ScoreRead(t_s=max(start, at), score=score)


def _strip_score_at(rounds: list[Round], final: ScoreRead | None, t: float) -> Score | None:
    if final is not None and t >= final.t_s:
        return final.score
    r = next((r for r in reversed(rounds) if r.start_s <= t < r.end_s), None)
    if r is not None:
        return r.score
    if not rounds:
        return None
    first = rounds[0]
    if t < first.start_s:
        initial = first.score is None or (first.score.ally == 0 and first.score.enemy == 0)
        return Score(ally=0, enemy=0) if first.number == 1 and initial else None
    # Between rounds, or after the last round before the recorded finish.
    return next((r.score for r in reversed(rounds) if r.start_s <= t and r.score is not None), None)


def strip_has_score(board: Storyboard, start: float, end: float) -> bool:
    """Whether a fixed strip draws a score at any point in this segment."""
    rounds = sorted(board.rounds, key=lambda r: r.start_s)
    final = _segment_final(board, start, end)
    cuts = {start}
    cuts |= {t for r in rounds for t in (r.start_s, r.end_s) if start < t < end}
    if final is not None and start < final.t_s < end:
        cuts.add(final.t_s)
    return any(_strip_score_at(rounds, final, t) is not None for t in cuts if t < end)


def _fixed_strip_ass(
    board: Storyboard, start: float, end: float, *, font: str, live_kda: bool
) -> str:
    """Draw only intervals with a known score; never fall back to an empty HUD crop."""
    x, y, w, h = strip_rect(False)
    mid = y + h // 2
    panel = AssStyle("Panel", font, 20, primary=PANEL, outline=0, alignment=7)
    text = AssStyle("Strip", font, 54, outline=2, alignment=5, margin_l=0, margin_r=0)
    rounds = sorted(board.rounds, key=lambda r: r.start_s)
    final = _segment_final(board, start, end)
    timeline = None
    if board.ocr and live_kda:
        from .live_kda import live_kda_at, live_timeline

        timeline = live_timeline(board)
    cuts = {start, end}
    cuts |= {t for r in rounds for t in (r.start_s, r.end_s) if start < t < end}
    if board.ocr:
        ticks = [k.t_s for k in board.kda_reads] if timeline is None else [t for t, _ in timeline]
        cuts |= {t for t in ticks if start < t < end}
    else:
        cuts |= {
            e.t_s
            for e in board.events
            if e.type in ("kill", "death", "assist") and start < e.t_s < end
        }
    if final is not None and start < final.t_s < end:
        cuts.add(final.t_s)

    events: list[AssEvent] = []
    panel_start: float | None = None

    def close_panel(b: float) -> None:
        nonlocal panel_start
        if panel_start is not None:
            events.append(AssEvent(panel_start - start, b - start, "Panel", _box(x, y, w, h)))
            panel_start = None

    def put(a: float, b: float, cx: int, body: str) -> None:
        events.append(AssEvent(a - start, b - start, "Strip", f"{{\\pos({cx},{mid})}}{body}", 1))

    for a, b in pairwise(sorted(cuts)):
        s = _strip_score_at(rounds, final, a)
        if s is None:
            close_panel(a)
            continue
        if panel_start is None:
            panel_start = a
        if timeline is not None:
            k = live_kda_at(timeline, a)
        else:
            k = ocr_kda_at(board, a) if board.ocr else kda_at(board.events, a)
        score = f"{{{_c(ALLY)}}}{s.ally}{{{_c('#FFFFFF')}}} - {{{_c(ENEMY)}}}{s.enemy}"
        if k is None:
            put(a, b, x + w // 2, score)
        else:
            label = (
                f"{{{_c(GOLD)}\\fs36}}K/D/A "
                f"{{\\fs54{_c('#FFFFFF')}}}{k.kills}/{k.deaths}/{k.assists}"
            )
            put(a, b, x + 125, score)
            put(a, b, x + w - 150, label)
    close_panel(end)
    return render_ass(REF_W, REF_H, [panel, text], events)


def strip_ass(
    board: Storyboard,
    start: float,
    end: float,
    *,
    font: str = "Impact",
    live_kda: bool = False,
    final_score_fix: bool = False,
) -> str:
    """The strip's ASS document; times are relative to the clip."""
    if final_score_fix:
        return _fixed_strip_ass(board, start, end, font=font, live_kda=live_kda)
    live = needs_live_score(board, start, end)
    x, y, w, h = strip_rect(live)
    dur = end - start
    panel = AssStyle("Panel", font, 20, primary=PANEL, outline=0, alignment=7)
    text = AssStyle("Strip", font, 54, outline=2, alignment=5, margin_l=0, margin_r=0)
    events = [AssEvent(0, dur, "Panel", _box(x, y, w, h))]
    rounds = _rounds_in(board, start, end)
    cuts = {start, end}
    timeline = None
    if board.ocr and live_kda:
        from .live_kda import live_kda_at, live_timeline

        timeline = live_timeline(board)
    if board.ocr:
        ticks = [k.t_s for k in board.kda_reads] if timeline is None else [t for t, _ in timeline]
        cuts |= {t for t in ticks if start < t < end}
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
        if timeline is not None:
            k = live_kda_at(timeline, a)
        else:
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
