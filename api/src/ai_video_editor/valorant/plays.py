"""The free Valorant play ranker, the counterpart of `league.plays.rank_plays`."""

from __future__ import annotations

from .models import Round


def _importance(r: Round) -> int:
    return 2 if r.match_point else 1 if r.buy == "pistol" else 0


def rank_plays(rounds: list[Round], *, jev_shortlist: list[Round] | None = None) -> list[Round]:
    """Best first, strictly in this order: clutch size (a clutch of unknown size
    counts as 1v1), multi-kill count, defuse or spike, knife or ace, round
    importance (match point, then pistol), then earlier first. Only rounds with
    a play window are ranked; sets `rank` 1..n."""

    def key(r: Round):
        o = r.outcome
        return (
            -((o.clutch_size or 1) if o.clutch else 0),
            -r.multikill,
            not (o.defuse or o.spike),
            not (o.knife or o.ace),
            -_importance(r),
            r.start_s,
        )

    for r in rounds:
        r.rank = None
    from ..config import settings

    if settings.valorant_weighted_ranker_enabled:
        from .weighted import weighted_order

        ordered = (
            weighted_order(rounds)
            if jev_shortlist is None
            else weighted_order(rounds, jev_shortlist)
        )
    else:
        ordered = sorted((r for r in rounds if r.window is not None), key=key)
    for rank, r in enumerate(ordered, start=1):
        r.rank = rank
    return ordered


def play_text(r: Round) -> str:
    """`round 5 1-4 attack: 1v1 clutch, 3 kills` for logs and the CLI."""
    o = r.outcome
    bits = []
    if o.clutch:
        bits.append(f"1v{o.clutch_size} clutch" if o.clutch_size else "clutch")
    if r.kills:
        bits.append(f"{len(r.kills)} kill" + ("s" if len(r.kills) > 1 else ""))
    bits += [name for name in ("defuse", "spike", "knife", "ace") if getattr(o, name)]
    if r.match_point:
        bits.append("match point")
    head = [f"round {r.number}" + ("" if r.number_exact else "?")]
    if r.score:
        head.append(f"{r.score.ally}-{r.score.enemy}")
    head += [x for x in (r.side, r.buy, r.result) if x]
    return " ".join(head) + ": " + (", ".join(bits) or "quiet")
