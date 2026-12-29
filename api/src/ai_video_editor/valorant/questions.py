"""Jev question set for one Valorant round, in the style of `story.suggest`.

All five questions share one state, so Jev answers them in one request per
round. The state holds facts and speech timings; the owner's own words ride
under `transcript`, which the decision audit log drops. Teammates' words are
never sent.
"""

from __future__ import annotations

from collections.abc import Callable

from ..decisions import Answer, BoolQuestion, ScoreQuestion, TypedQuestion
from .models import Round, Verdict

_STATE = (
    "The state is one round of a Valorant game from the recording owner's side: round "
    "number, score before the round, side, buy (pistol, eco, full), the owner's kills and "
    "whether he died, what the game client logged (clutch and its size, defuse, spike, ace, "
    "knife), the known result, and speech in the clip window: seconds the owner spoke, "
    "seconds of other voices, and the owner's words. Null means unknown.\n\n"
)

QUESTIONS: dict[str, TypedQuestion] = {
    "is_clutch": BoolQuestion(
        prompt=_STATE + "Is this a clutch: the owner is the last one alive on his team and "
        "wins the round?"
    ),
    "won": BoolQuestion(prompt=_STATE + "Did the owner's team win this round?"),
    "hype": ScoreQuestion(
        prompt=_STATE + "How hype is this for a Short? 1 = routine, 3 = solid multi-kill, "
        "5 = ace or big clutch that decides the match. Be stingy with 4 and 5.",
        lo=1,
        hi=5,
    ),
    "funny": ScoreQuestion(
        prompt=_STATE + "How funny is this for a Short? 1 = not funny, 3 = a smile, "
        "5 = a clear joke or absurd moment, such as a knife kill or a misread round.",
        lo=1,
        hi=5,
    ),
    "teammate_talking": BoolQuestion(
        prompt=_STATE + "Is a teammate talking during the clip window?"
    ),
}

AskMany = Callable[[list[tuple[TypedQuestion, dict]]], list[Answer]]
MAX_TRANSCRIPT = 600


def _overlap(seg: dict, a: float, b: float) -> float:
    return max(0.0, min(b, seg["end_seconds"]) - max(a, seg["start_seconds"]))


def other_voice_ranges(segments: list[dict], a: float, b: float) -> list[tuple[float, float]]:
    """Mixed-track speech inside [a, b] that the owner's mic track does not cover.
    Empty without an owner track: the two can't be told apart."""
    owner = [s for s in segments if s.get("speaker") == "owner"]
    if not owner:
        return []
    out = []
    for s in segments:
        if s.get("speaker") is not None or _overlap(s, a, b) <= 0:
            continue
        span = s["end_seconds"] - s["start_seconds"]
        covered = sum(_overlap(o, s["start_seconds"], s["end_seconds"]) for o in owner)
        if span > 0 and covered < span / 2:
            out.append((max(a, s["start_seconds"]), min(b, s["end_seconds"])))
    return out


def state_for(r: Round, segments: list[dict]) -> dict:
    a, b = r.window.start_s, r.window.end_s
    owner = [s for s in segments if s.get("speaker") == "owner" and _overlap(s, a, b) > 0]
    o = r.outcome
    return {
        "game": "valorant",
        "round_number": r.number,
        "score": f"{r.score.ally}-{r.score.enemy}" if r.score else None,
        "side": r.side,
        "buy": r.buy,
        "match_point": r.match_point,
        "kills": len(r.kills),
        "died": r.death_s is not None,
        "clutch_logged": o.clutch,
        "clutch_size": o.clutch_size,
        "defuse": o.defuse,
        "spike": o.spike,
        "ace": o.ace,
        "knife": o.knife,
        "result": r.result,
        "window_s": round(b - a, 1),
        "owner_speech_s": round(sum(_overlap(s, a, b) for s in owner), 1),
        "other_voice_s": round(sum(y - x for x, y in other_voice_ranges(segments, a, b)), 1),
        "transcript": " ".join(s.get("text") or "" for s in owner)[:MAX_TRANSCRIPT],
    }


def _value(answer: Answer):
    # The rules backend says yes to every yes/no question: that is no opinion here.
    if answer.backend == "rules" or answer.probability <= 0:
        return None
    return answer.value


def judge_rounds(rounds: list[Round], segments: list[dict], ask: AskMany) -> None:
    """Fill `verdict` on each round from one batched ask."""
    if not rounds:
        return
    items = []
    for r in rounds:
        state = state_for(r, segments)
        items += [(q, state) for q in QUESTIONS.values()]
    answers = ask(items)
    n = len(QUESTIONS)
    for i, r in enumerate(rounds):
        chunk = answers[i * n : (i + 1) * n]
        r.verdict = Verdict(**{k: _value(a) for k, a in zip(QUESTIONS, chunk, strict=False)})


def rerank(rounds: list[Round]) -> list[Round]:
    """Higher of hype and funny first; the free rank breaks ties. Without any
    score for any round the free order stands."""

    def score(r: Round) -> int:
        v = r.verdict
        return max(v.hype or 0, v.funny or 0) if v else 0

    if not all(score(r) for r in rounds):
        return list(rounds)
    return sorted(rounds, key=lambda r: (-score(r), r.rank or 0))
