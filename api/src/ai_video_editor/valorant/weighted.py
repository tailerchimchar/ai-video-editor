"""Optional weighted Valorant ranking: impressiveness + relevance - uncertainty
+ optional Jev terms. Pure and free; missing Jev answers add nothing."""

from __future__ import annotations

from ..intensity import IntensityWeights, score_clip
from .models import Round


def intensity(r: Round) -> float:
    """The shared clip intensity score for this round's kills."""
    n = len(r.kills)
    if n == 0:
        events = []
    elif n == 1:
        events = [{"event_type": "kill"}]
    else:
        events = [{"event_type": f"multi_kill_{min(n, 5)}"}]
        events += [{"event_type": "kill"}] * max(0, n - 5)
    if r.death_s is not None:
        events.append({"event_type": "death"})
    return score_clip(events, None, None, IntensityWeights())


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


def score_rounds(rounds: list[Round]) -> dict[int, dict[str, float]]:
    """Weighted components per round, keyed by id(round). They sum to the score.
    \`confidence\` is zero or negative: the penalty for an uncertain round."""
    from ..config import settings

    w = settings.valorant_rank_weights
    out: dict[int, dict[str, float]] = {}
    worst = 0
    for r in sorted(rounds, key=lambda x: x.start_s):
        o = r.outcome
        n = len(r.kills)
        imp = 0.0
        if o.clutch:
            size = o.clutch_size or 1
            imp += w.clutch + w.clutch_size * (size - 1)
        imp += w.multikill * min(r.multikill, 5) if r.multikill else w.single_kill * n
        imp += w.intensity * intensity(r)
        imp += w.ace * o.ace + w.knife * (o.knife or any(k.knife for k in r.kills))
        imp += w.defuse * o.defuse + w.spike * o.spike

        rel = w.match_point * r.match_point + w.pistol * (r.buy == "pistol")
        rel += w.won * (r.result == "won")
        if r.score is not None:
            a, e = r.score.ally, r.score.enemy
            worst = max(worst, e - a)
            if r.result == "won" and e > a:
                rel += w.comeback * min(1.0, (e - a) / 5)
            elif r.result == "won" and worst >= 3 and a + 1 >= e:
                rel += w.comeback * 0.5  # completing or extending a comeback
            if max(a, e) >= 8 and abs(a - e) <= 2:
                rel += w.close_game

        v = r.verdict
        hype = w.jev_hype * (v.hype / 5) if v is not None and v.hype is not None else 0.0
        funny = w.jev_funny * (v.funny / 5) if v is not None and v.funny is not None else 0.0
        out[id(r)] = {
            "impressiveness": round(imp, 4),
            "relevance": round(rel, 4),
            "confidence": round(-w.uncertainty * uncertainty(r), 4),
            "jev_hype": round(hype, 4),
            "jev_funny": round(funny, 4),
        }
    return out


def weighted_order(rounds: list[Round]) -> list[Round]:
    """Best first; earlier first on a tie. Context comes from every round given."""
    scores = score_rounds(rounds)
    return sorted(
        (r for r in rounds if r.window is not None),
        key=lambda r: (-round(sum(scores[id(r)].values()), 4), r.start_s),
    )
