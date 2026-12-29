"""The strip's K/D/A over time: OCR reads as the base, recorder events in between.

Nothing is shown before the first confident read. Each read replaces the running
count. The recorder logs an event slightly after the HUD shows it, so a read that
already includes such an event takes effect at the event, never before it.
"""

from __future__ import annotations

from bisect import bisect_right

from .models import Kda, Storyboard
from .rounds import EVENT_LAG_S

_FIELD = {"kill": 0, "death": 1, "assist": 2}
Timeline = list[tuple[float, Kda]]


def _kda(v: list[int]) -> Kda:
    return Kda(kills=v[0], deaths=v[1], assists=v[2])


def live_timeline(board: Storyboard) -> Timeline:
    """(second, K/D/A from then on), in time order."""
    events = [(e.t_s, _FIELD[e.type]) for e in board.events if e.type in _FIELD]
    events.sort(key=lambda e: e[0])
    out: Timeline = []
    count: list[int] | None = None
    used = 0  # events[:used] are already in the count
    now = 0.0

    def show(t: float) -> None:
        nonlocal now
        now = max(now, t)
        k = _kda(count)
        if out and out[-1][1] == k:
            return
        if out and out[-1][0] == now:
            out.pop()
        out.append((now, k))

    def tick_until(t: float) -> None:
        nonlocal used
        while used < len(events) and events[used][0] <= t:
            at, f = events[used]
            count[f] += 1
            used += 1
            show(at)

    for read in sorted(board.kda_reads, key=lambda r: r.t_s):
        seen = [read.kda.kills, read.kda.deaths, read.kda.assists]
        if count is None:
            count = [0, 0, 0]
            while used < len(events) and events[used][0] <= read.t_s:
                count[events[used][1]] += 1
                used += 1
        else:
            tick_until(read.t_s)
        at = read.t_s
        # Absorb lagging events the read already counts.
        while used < len(events) and events[used][0] <= read.t_s + EVENT_LAG_S:
            t, f = events[used]
            if count[f] >= seen[f]:
                break
            count[f] += 1
            used += 1
            at = t
            if out:
                show(t)
        count = seen
        show(at)
    if count is not None:
        tick_until(float("inf"))
    return out


def live_kda_at(timeline: Timeline, t: float) -> Kda | None:
    i = bisect_right([at for at, _k in timeline], t)
    return timeline[i - 1][1] if i else None
