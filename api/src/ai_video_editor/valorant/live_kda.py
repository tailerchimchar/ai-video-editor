"""The strip's K/D/A over time: OCR reads as the base, recorder events in between.

Nothing is shown before the first confident read. Reads are the source of truth:
each read resets the running count, correcting an overcount down or catching up on
missed events. A read lower than an earlier confident read is ignored, as is a read more than
MAX_UNRECORDED ahead of the recorded events in any field. The recorder
logs an event slightly after the HUD shows it, so a read that already includes
such an event takes effect at the event, never before it.
"""

from __future__ import annotations

import logging
from bisect import bisect_right

from .models import Kda, Storyboard
from .rounds import EVENT_LAG_S

# A read may run this far ahead of the recorded events; further is a misread.
MAX_UNRECORDED = 2

# A mid-match offset needs two agreeing reads at least this far apart.
SEED_GAP_S = 3.0

_log = logging.getLogger(__name__)

_FIELD = {"kill": 0, "death": 1, "assist": 2}
Timeline = list[tuple[float, Kda]]
Read = tuple[float, list[int]]


def _kda(v: list[int]) -> Kda:
    return Kda(kills=v[0], deaths=v[1], assists=v[2])


def _lower(seen: list[int], than: list[int]) -> bool:
    return any(s < c for s, c in zip(seen, than, strict=True))


def _confirmed(times: list[float], reads: list[Read], i: int, f: int) -> int | None:
    """How many of the events after read `i` that read already counts, judged by
    the counts of a later read. None when no later read settles it.

    `times` are the sorted times of one field's events."""
    t, seen = reads[i]
    here = bisect_right(times, t)
    pending = bisect_right(times, t + EVENT_LAG_S)
    for later_t, later in reads[i + 1 :]:
        if _lower(later, seen):
            continue
        if here < pending and later_t < times[pending - 1]:
            continue  # taken before every pending event was logged: can't tell yet
        there = bisect_right(times, later_t)
        new = later[f] - seen[f]
        unsure = there < len(times) and times[there] <= later_t + EVENT_LAG_S
        if unsure and new > 0:
            continue  # that read may itself include an event logged after it
        return max(0, (there - here) - new)
    return None


def _seed(board: Storyboard, reads: list[Read], by_field: list[list[float]]) -> list[int]:
    """K/D/A already on the scoreboard when the recording clearly starts mid-match."""
    none = [0, 0, 0]
    if not board.rounds:
        return none
    first = min(board.rounds, key=lambda r: r.start_s)
    if not first.number_exact or first.number <= 1:
        return none
    if first.score is not None and first.score.ally + first.score.enemy == 0:
        return none
    anchor: tuple[float, tuple[int, ...]] | None = None
    for t, seen in reads:
        offset = tuple(seen[f] - bisect_right(by_field[f], t) for f in range(3))
        if anchor is None or anchor[1] != offset:
            anchor = (t, offset)
        elif t - anchor[0] >= SEED_GAP_S:
            return [max(0, v) for v in offset]
    return none


def live_timeline(board: Storyboard) -> Timeline:
    """(second, K/D/A from then on), in time order."""
    events = [(e.t_s, _FIELD[e.type]) for e in board.events if e.type in _FIELD]
    events.sort(key=lambda e: e[0])
    by_field = [[t for t, g in events if g == f] for f in range(3)]
    reads: list[Read] = [
        (r.t_s, [max(0, v) for v in (r.kda.kills, r.kda.deaths, r.kda.assists)])
        for r in sorted(board.kda_reads, key=lambda r: r.t_s)
    ]
    offset = _seed(board, reads, by_field)
    # Drop implausible reads before they can become the floor or confirm another read.
    plausible: list[Read] = []
    for t, seen in reads:
        dropped = False
        for f, field in enumerate(("kills", "deaths", "assists")):
            allowed = offset[f] + bisect_right(by_field[f], t + EVENT_LAG_S) + MAX_UNRECORDED
            if seen[f] > allowed:
                dropped = True
                _log.debug(
                    "live K/D/A dropped read at %.2f s: %s read %d, allowed max %d",
                    t,
                    field,
                    seen[f],
                    allowed,
                )
        if not dropped:
            plausible.append((t, seen))
    reads = plausible
    out: Timeline = []
    count: list[int] | None = None
    highest = [0, 0, 0]  # highest confident read so far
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

    for i, (t_read, seen) in enumerate(reads):
        if count is None:
            count = list(offset)
            while used < len(events) and events[used][0] <= t_read:
                count[events[used][1]] += 1
                used += 1
        else:
            tick_until(t_read)
            if _lower(seen, highest):
                continue
        highest = list(seen)
        # How many lagging events of each field this read already counts.
        quota = [0, 0, 0]
        reach = [t_read + EVENT_LAG_S] * 3
        for f in range(3):
            excess = seen[f] - count[f]
            times = by_field[f]
            j = bisect_right(times, t_read)
            if excess <= 0 or j == len(times) or times[j] > reach[f]:
                continue
            known = _confirmed(times, reads, i, f)
            if known is None:
                quota[f] = excess
            else:
                quota[f] = min(excess, known)
        taken: set[int] = set()
        j = used
        while j < len(events) and events[j][0] <= t_read + EVENT_LAG_S:
            t, f = events[j]
            if quota[f] and t <= reach[f]:
                quota[f] -= 1
                taken.add(j)
            j += 1
        at = t_read
        extra = [0, 0, 0]  # new events logged before the last absorbed one
        last = max(taken, default=used - 1)
        while used <= last:
            at, f = events[used]
            count[f] += 1
            if used not in taken:
                extra[f] += 1
            used += 1
            if out:
                show(at)
        count = [s + x for s, x in zip(seen, extra, strict=True)]
        show(at)
    if count is not None:
        tick_until(float("inf"))
    return out


def live_kda_at(timeline: Timeline, t: float) -> Kda | None:
    i = bisect_right([at for at, _k in timeline], t)
    return timeline[i - 1][1] if i else None
