"""Build one chapter per round from the recorder's events (pure).

Outplayed logs kills, deaths, assists, headshots, clutches, spike events and
victory, but no round boundaries, score, side or buy. Without `RoundNote`s the
rounds are inferred from the gaps between events and whatever cannot be known
stays None. Notes (bounds plus optional facts) make the chapters exact.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from itertools import pairwise

from ..candidates.overwolf_events import _cluster_multikills
from .models import (
    Burst,
    Event,
    Kda,
    KdaRead,
    Kill,
    Outcome,
    Round,
    RoundNote,
    Score,
    ScoreRead,
    Side,
    Window,
)

EVENT_TYPES = frozenset(
    {
        "kill",
        "death",
        "assist",
        "headshot",
        "clutch",
        "spike_planted",
        "spike_defused",
        "spike_detonated",
        "victory",
    }
)
_ENDS_ROUND = frozenset({"clutch", "spike_defused", "spike_detonated", "victory"})
_NEEDS_LIFE = frozenset({"kill", "death", "spike_planted", "clutch"})

MAX_GAP_S = 60.0  # a longer silence between events starts a new inferred round
DEAD_GAP_S = 110.0  # after the owner's death the round can run on without events
MAX_SPAN_S = 150.0  # longest a round's action can last (100 s + the spike timer)
POST_ROUND_S = 8.0  # kills still land for a few seconds after a round is decided
TRADE_S = 2.0  # a kill this close after the owner's death is the same trade
LEAD_S = 4.0  # lead-in before the first event of a play
TRAIL_S = 3.0
VICTORY_TRAIL_S = 3.0  # ends on the VICTORY frame; later footage carries comms
MAX_PLAY_S = 40.0
HALF = 12
KNIFE_MATCH_S = 1.5
EVENT_LAG_S = 2.0  # the recorder logs an event a little after the HUD shows it


def parse_events(items: Iterable[dict], *, include_defeat: bool = False) -> list[Event]:
    """`{type, t_s, data}` label items -> events. Unknown types and any `data`
    that is not a plain counter are dropped, so no text survives."""
    out: list[Event] = []
    for item in items or ():
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind not in EVENT_TYPES and not (include_defeat and kind == "defeat"):
            continue
        try:
            t = float(item["t_s"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= t < 86400:
            continue
        data = str(item.get("data") or "")
        n = int(data) if data.isascii() and data.isdigit() and len(data) <= 4 else None
        out.append(Event(type=item["type"], t_s=t, n=n))
    return sorted(out, key=lambda e: e.t_s)


def split_rounds(events: list[Event]) -> list[list[Event]]:
    """Group events into inferred rounds."""
    groups: list[list[Event]] = []
    cur: list[Event] = []
    ended: float | None = None
    died: float | None = None
    for e in events:
        if cur:
            t = e.t_s
            # A spike result after the owner's death most likely closes that round.
            tail = died is not None and e.type in ("spike_defused", "spike_detonated")
            new = (
                t - cur[-1].t_s > (DEAD_GAP_S if tail else MAX_GAP_S)
                or t - cur[0].t_s > MAX_SPAN_S
                or (ended is not None and t - ended > POST_ROUND_S)
                or (died is not None and e.type in _NEEDS_LIFE and t - died > TRADE_S)
            )
            if new:
                groups.append(cur)
                cur, ended, died = [], None, None
        cur.append(e)
        if e.type in _ENDS_ROUND and ended is None:
            ended = e.t_s
        if e.type == "death" and died is None:
            died = e.t_s
    if cur:
        groups.append(cur)
    return groups


def side_for(number: int, first_side: Side) -> Side:
    """Sides swap at half time and every overtime round."""
    other: Side = "defense" if first_side == "attack" else "attack"
    if number <= HALF:
        return first_side
    if number <= 2 * HALF:
        return other
    return first_side if (number - 2 * HALF) % 2 == 1 else other


def is_match_point(score: Score | None) -> bool:
    """One round from the win in regulation; in overtime, leading by one."""
    if score is None:
        return False
    hi, lo = max(score.ally, score.enemy), min(score.ally, score.enemy)
    return (hi == HALF and lo < HALF) or (lo >= HALF and hi == lo + 1)


def _bursts(kills: list[Kill], duration_s: float) -> list[Burst]:
    rows = [{"metadata": {"anchor_seconds": k.t_s, "headshot": k.headshot}} for k in kills]
    return [
        Burst(
            size=r["metadata"]["cluster_size"],
            first_s=r["metadata"]["first_kill_seconds"],
            last_s=r["metadata"]["last_kill_seconds"],
        )
        for r in _cluster_multikills(rows, duration_s)
    ]


def _first(events: list[Event], kind: str) -> Event | None:
    return next((e for e in events if e.type == kind), None)


def _outcome(events: list[Event], kills: list[Kill], death: float | None, side, note) -> Outcome:
    def alive(e: Event | None) -> bool:
        return e is not None and (death is None or e.t_s <= death)

    o = Outcome(ace=len(kills) >= 5, knife=any(k.knife for k in kills))
    clutch = _first(events, "clutch")
    if clutch is not None:
        o.clutch, o.clutch_s = True, clutch.t_s
        # Both clutches of the reference recording carry data "1" and were 1v1s.
        o.clutch_size = clutch.n if clutch.n is not None and 1 <= clutch.n <= 5 else None
    if note is not None and note.clutch_size is not None:
        o.clutch, o.clutch_size = True, note.clutch_size
        o.clutch_s = note.clutch_s if note.clutch_s is not None else o.clutch_s
    defuse = _first(events, "spike_defused")
    if alive(defuse) and side != "attack":
        o.defuse, o.objective_s = True, defuse.t_s
    plant = _first(events, "spike_planted")
    boom = _first(events, "spike_detonated")
    if plant is not None:
        o.spike, o.objective_s = True, o.objective_s or plant.t_s
    elif alive(boom) and side != "defense":
        o.spike, o.objective_s = True, boom.t_s
    return o


def _result(events: list[Event], o: Outcome, side, note):
    if note is not None and note.result is not None:
        return note.result
    if o.clutch or o.ace or _first(events, "victory"):
        return "won"
    if side is not None:
        if _first(events, "spike_defused"):
            return "won" if side == "defense" else "lost"
        if _first(events, "spike_detonated"):
            return "won" if side == "attack" else "lost"
    return None


def _window(r: Round, events: list[Event], duration_s: float) -> Window | None:
    o = r.outcome
    marks = [k.t_s for k in r.kills] + [t for t in (o.clutch_s, o.objective_s) if t is not None]
    if not marks:
        return None
    payoff = max(marks)
    victory = _first(events, "victory")
    end = victory.t_s + VICTORY_TRAIL_S if victory else payoff + TRAIL_S
    start = max(0.0, min(marks) - LEAD_S, end - MAX_PLAY_S)
    return Window(start_s=round(start, 2), payoff_s=payoff, end_s=round(min(end, duration_s), 2))


def kda_at(events: list[Event], t: float, *, inclusive: bool = True) -> Kda:
    seen = [e.type for e in events if e.t_s < t or (inclusive and e.t_s == t)]
    return Kda(kills=seen.count("kill"), deaths=seen.count("death"), assists=seen.count("assist"))


def _chapter(idx, number, exact, start, end, events, all_events, duration_s, first_side, note):
    side = note.side if note is not None and note.side else None
    if side is None and exact and first_side:
        side = side_for(number, first_side)
    buy = note.buy if note is not None and note.buy else None
    if buy is None and exact and number in (1, HALF + 1):
        buy = "pistol"
    heads = [e.t_s for e in events if e.type == "headshot"]
    knives = note.knife_kills_s if note is not None else []
    kills = [
        Kill(
            t_s=e.t_s,
            headshot=any(abs(h - e.t_s) <= 0.2 for h in heads),
            knife=any(abs(k - e.t_s) <= KNIFE_MATCH_S for k in knives),
        )
        for e in events
        if e.type == "kill"
    ]
    death = _first(events, "death")
    death_s = death.t_s if death else None
    outcome = _outcome(events, kills, death_s, side, note)
    score = note.score if note is not None else None
    r = Round(
        id=f"r{idx:02d}",
        number=number,
        number_exact=exact,
        start_s=start,
        end_s=end,
        score=score,
        side=side,
        buy=buy,
        result=_result(events, outcome, side, note),
        match_point=is_match_point(score),
        kills=kills,
        assists=sum(e.type == "assist" for e in events),
        death_s=death_s,
        bursts=_bursts(kills, duration_s),
        outcome=outcome,
        kda_before=kda_at(all_events, start, inclusive=False),
    )
    r.window = _window(r, events, duration_s)
    return r


def _carry_score(rounds: list[Round]) -> None:
    """Fill a missing score from the round before when its result is known."""
    prev: Round | None = None
    for r in rounds:
        if r.score is None:
            if r.number == 1:
                r.score = Score(ally=0, enemy=0)
            elif prev and prev.number == r.number - 1 and prev.score and prev.result:
                won = prev.result == "won"
                r.score = Score(ally=prev.score.ally + won, enemy=prev.score.enemy + (not won))
        r.match_point = is_match_point(r.score)
        prev = r


def build_rounds(
    events: list[Event],
    duration_s: float,
    *,
    notes: list[RoundNote] | None = None,
    first_side: Side | None = None,
) -> list[Round]:
    """Chapters in recording order. With notes, one chapter per note and events
    outside every note are left out of the chapters (they still count for K/D/A)."""
    if notes:
        rounds = [
            _chapter(
                i,
                n.number,
                True,
                n.start_s,
                n.end_s,
                [e for e in events if n.start_s <= e.t_s < n.end_s],
                events,
                duration_s,
                first_side,
                n,
            )
            for i, n in enumerate(sorted(notes, key=lambda n: n.start_s), start=1)
        ]
        _carry_score(rounds)
        return rounds
    rounds = []
    for i, group in enumerate(split_rounds(events), start=1):
        start = max(0.0, group[0].t_s - LEAD_S)
        end = min(duration_s, group[-1].t_s + TRAIL_S)
        rounds.append(
            _chapter(i, i, False, start, end, group, events, duration_s, first_side, None)
        )
    return rounds


# ---------- rounds from the HUD score ----------


def _triple(k: Kda) -> tuple[int, int, int]:
    return k.kills, k.deaths, k.assists


def _offsets(read: KdaRead, events: list[Event]) -> list[tuple[int, ...]]:
    """OCR minus the recorder's count, allowing for the recorder's lag."""
    return [
        tuple(a - b for a, b in zip(_triple(read.kda), _triple(kda_at(events, t)), strict=True))
        for t in (read.t_s + EVENT_LAG_S, read.t_s, read.t_s - 1, read.t_s + 2 * EVENT_LAG_S)
    ]


def checked_kda(reads: list[KdaRead], events: list[Event]) -> list[KdaRead]:
    """Drop reads that contradict the recorder's events. The events only veto:
    no value is ever taken from them. A constant offset (a recording that began
    mid-match) is fine."""
    if not reads:
        return []
    offsets = [_offsets(r, events) for r in reads]
    usual = Counter(o[0] for o in offsets).most_common(1)[0][0]
    return [r for r, o in zip(reads, offsets, strict=True) if usual in o]


def _kda_events(events: list[Event], a: float, b: float) -> bool:
    return any(e.type in ("kill", "death", "assist") and a < e.t_s <= b for e in events)


def _result_between(a: Score, b: Score | None):
    if b is None:
        return None
    step = (b.ally - a.ally, b.enemy - a.enemy)
    return {(1, 0): "won", (0, 1): "lost"}.get(step)


def build_ocr_rounds(
    events: list[Event],
    duration_s: float,
    scores: list[ScoreRead],
    *,
    final: ScoreRead | None = None,
    end_s: float | None = None,
    kda: list[KdaRead] | None = None,
    first_side: Side | None = None,
) -> list[Round]:
    """One chapter per score read off the HUD. A round is decided when the score
    steps up; events in the seconds after that still belong to it. Score, result
    and K/D/A hold only what was read."""
    kda = checked_kda(kda or [], events)
    edges = [s.t_s for s in scores]
    last_end = final.t_s if final else (end_s if end_s is not None else duration_s)
    edges.append(min(duration_s, max(last_end, edges[-1] + 1)))
    out: list[Round] = []
    for i, read in enumerate(scores):
        start, end = edges[i], edges[i + 1]
        lo = start + POST_ROUND_S if i else start
        is_last = i == len(scores) - 1
        hi = end + (2 * POST_ROUND_S if is_last else POST_ROUND_S)
        mine = [e for e in events if lo <= e.t_s < hi]
        number = read.score.ally + read.score.enemy + 1
        r = _chapter(i + 1, number, True, start, end, mine, events, duration_s, first_side, None)
        after = scores[i + 1].score if not is_last else (final.score if final else None)
        r.score = read.score
        r.match_point = is_match_point(r.score)
        r.result = _result_between(r.score, after)
        # Before: a read taken in the opening, or an earlier one nothing has changed since.
        opening = next((e.t_s for e in mine if e.type in ("kill", "death", "assist")), hi)
        before = [k for k in kda if k.t_s < opening - EVENT_LAG_S]
        r.kda_before = None
        if before and not _kda_events(events, before[-1].t_s + EVENT_LAG_S, opening - 0.01):
            r.kda_before = before[-1].kda
        # After: the last read of the round, if nothing happened after it.
        inside = [k for k in kda if lo <= k.t_s < hi]
        r.kda_after = None
        if inside and not _kda_events(mine, inside[-1].t_s + EVENT_LAG_S, hi):
            r.kda_after = inside[-1].kda
        out.append(r)
    # The read that opens the next round also closes this one.
    for r, nxt in pairwise(out):
        if r.kda_after is None and nxt.number == r.number + 1:
            r.kda_after = nxt.kda_before
    return out
