"""Optional weighted Valorant ranking: impressiveness + relevance - uncertainty
+ optional Jev terms. Pure and free; a missing Jev answer takes the shortlist mean."""

from __future__ import annotations

import math

from .models import Round


def uncertainty(r: Round) -> float:
    """0 for a well-read round, up to 1 when the OCR and recorder data disagree
    or are missing."""
    o = r.outcome
    u = 0.0
    if r.score is None:
        u += 0.30
    if not r.number_exact:
        u += 0.25
    if r.result is None:
        u += 0.15
    if o.clutch and o.clutch_size is None:
        u += 0.20
    before, after = r.kda_before, r.kda_after
    if before is not None and after is not None:
        seen = after.kills - before.kills
        died = after.deaths - before.deaths
        if seen != len(r.kills) or died != int(r.death_s is not None):
            u += 0.35
    else:
        # Tab is only sometimes held, so a missing K/D/A read is a small doubt.
        u += 0.05 if before is not None or after is not None else 0.10
    if not (r.kills or o.clutch or o.defuse or o.spike or o.ace or o.knife):
        u += 0.20
    return min(1.0, u)


SCALE = 5.0  # impressiveness and relevance are both intended to run from 0 to 5
COMEBACK_DEFICIT = 3
COMEBACK_AFTER = 2  # rounds that still get a comeback bonus after recovering


def _fill_jev(rounds: list[Round], shortlist: list[Round] | None) -> dict[str, float | None]:
    """Mean of each Jev answer among the judged shortlisted rounds, on 0..1.
    None when no round has that answer."""
    pool = rounds if shortlist is None else shortlist
    means: dict[str, float | None] = {}
    for name in ("hype", "funny"):
        values = [
            getattr(r.verdict, name)
            for r in pool
            if r.verdict is not None and getattr(r.verdict, name) is not None
        ]
        means[name] = sum(values) / len(values) / 5 if values else None
    return means


def score_rounds(
    rounds: list[Round], shortlist: list[Round] | None = None
) -> dict[int, dict[str, float]]:
    """Weighted components per round, keyed by id(round). They sum to the score.

    Default scales:
    - impressiveness, 0-5: the mechanics of the play. Kills count once (0 for
      none, 0.2 for one, 1.2 to 2.4 for two to four, 3.0 for an ace); clutch,
      knife and objectives add to that. The sum saturates smoothly toward 5.
    - relevance, 0-5: match context. With defaults the sum is at most 3.2
      (match point 1, pistol 0.8, comeback 0.8, close late game 0.4, won 0.2);
      capped at 5.
    - confidence, -1.5 to 0: uncertainty from 0 to 1 times its weight.
    - jev_hype, 0-1.5 and jev_funny, 0-1: Jev's 1-5 answers scaled by 5. A
      shortlisted round without an answer gets the mean of the answered ones;
      when no round was judged both are 0.

    \`confidence\` is zero or negative: the penalty for an uncertain round."""
    from ..config import settings

    w = settings.valorant_rank_weights
    out: dict[int, dict[str, float]] = {}
    comeback = False
    grace = 0
    means = _fill_jev(rounds, shortlist)
    fill_ids = {id(r) for r in (rounds if shortlist is None else shortlist)}
    for r in sorted(rounds, key=lambda x: x.start_s):
        o = r.outcome
        n = len(r.kills)
        imp = 0.0
        if o.clutch:
            size = o.clutch_size or 1
            imp += w.clutch + w.clutch_size * (size - 1)
        if o.ace:
            # An ace replaces the kill and five-kill terms; it does not add them.
            imp += w.ace + 1.5 * w.multikill
        elif n >= 2:
            imp += w.multikill * 0.6 * min(n, 5)
        else:
            imp += w.single_kill * n
        # Defuse and spike credit only the larger objective.
        imp += w.knife * (o.knife or any(k.knife for k in r.kills))
        imp += max(w.defuse * o.defuse, w.spike * o.spike)
        # Linear near zero, approaching SCALE; a raw 3.5 becomes about 3.2.
        imp = SCALE * (1.0 - math.exp(-imp / 3.5))

        rel = w.match_point * r.match_point + w.pistol * (r.buy == "pistol")
        rel += w.won * (r.result == "won")
        if r.score is not None:
            a, e = r.score.ally, r.score.enemy
            bonus = 0.0
            if e - a >= COMEBACK_DEFICIT:
                comeback = True
                grace = 0
            if e > a:
                if r.result == "won":
                    bonus = w.comeback * min(1.0, (e - a) / 5)
                    if comeback and a + 1 >= e:
                        comeback = False
                        grace = COMEBACK_AFTER
            elif comeback:
                # An earlier recovery was not seen; this is the first recovered round.
                comeback = False
                grace = COMEBACK_AFTER
            if e <= a and grace > 0:
                if r.result == "won":
                    bonus = w.comeback * 0.5
                grace -= 1
            rel += bonus
            if max(a, e) >= 8 and abs(a - e) <= 2:
                rel += w.close_game
        elif grace > 0:
            grace -= 1
        rel = min(rel, SCALE)

        v = r.verdict
        jev = {}
        for name, weight in (("hype", w.jev_hype), ("funny", w.jev_funny)):
            value = getattr(v, name) if v is not None else None
            if value is not None:
                jev[name] = weight * (value / 5)
            elif id(r) in fill_ids and means[name] is not None:
                jev[name] = weight * means[name]
            else:
                jev[name] = 0.0
        out[id(r)] = {
            "impressiveness": round(imp, 4),
            "relevance": round(rel, 4),
            "confidence": round(-w.uncertainty * uncertainty(r), 4),
            "jev_hype": round(jev["hype"], 4),
            "jev_funny": round(jev["funny"], 4),
        }
    return out


def weighted_order(rounds: list[Round], shortlist: list[Round] | None = None) -> list[Round]:
    """Best first; earlier first on a tie. Context comes from every round given."""
    scores = score_rounds(rounds, shortlist)
    return sorted(
        (r for r in rounds if r.window is not None),
        key=lambda r: (-round(sum(scores[id(r)].values()), 4), r.start_s),
    )
