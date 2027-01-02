"""Valorant storyboard shapes, frozen to `WORKSPACE/plays/<asset_id>.json`.

Every field is a number, a flag or a closed vocabulary: there is no free-text
field, so no other player's name or tag can be stored. Unknown keys are ignored.
Chapters live under `rounds`, not `plays`, so the League readers of the same
path see an empty game instead of failing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Side = Literal["attack", "defense"]
Buy = Literal["pistol", "eco", "full"]
Result = Literal["won", "lost"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Event(_Model):
    """One recorder event; `t_s` is seconds into the recording, `n` its counter."""

    type: str
    t_s: float
    n: int | None = None


class Score(_Model):
    """Rounds won before this round starts."""

    ally: int = Field(..., ge=0, le=99)
    enemy: int = Field(..., ge=0, le=99)


class Kda(_Model):
    kills: int = 0
    deaths: int = 0
    assists: int = 0


class ScoreRead(_Model):
    """A score read off the HUD, from second `t_s` on."""

    t_s: float
    score: Score


class KdaRead(_Model):
    """The owner's K/D/A read off the Tab scoreboard at second `t_s`."""

    t_s: float
    kda: Kda


class Kill(_Model):
    t_s: float
    headshot: bool = False
    knife: bool = False


class Burst(_Model):
    """A multi-kill burst from `candidates.overwolf_events`."""

    size: int
    first_s: float
    last_s: float


class Outcome(_Model):
    clutch: bool = False
    clutch_size: int | None = Field(None, ge=1, le=5)  # the X in 1vX
    clutch_s: float | None = None
    defuse: bool = False  # the owner was alive for the defuse
    spike: bool = False  # the owner planted, or was alive for his side's detonation
    ace: bool = False
    knife: bool = False
    objective_s: float | None = None


class Window(_Model):
    """The cut window of a round's play, in recording seconds."""

    start_s: float
    payoff_s: float
    end_s: float
    source: Literal["events", "vlm"] = "events"


class Verdict(_Model):
    """Jev's answers about a round; None where it had no opinion."""

    is_clutch: bool | None = None
    won: bool | None = None
    hype: int | None = Field(None, ge=1, le=5)
    funny: int | None = Field(None, ge=1, le=5)
    teammate_talking: bool | None = None


class Round(_Model):
    id: str
    number: int  # 1-based; a lower bound when `number_exact` is False
    number_exact: bool = False
    start_s: float
    end_s: float
    score: Score | None = None
    side: Side | None = None
    buy: Buy | None = None
    result: Result | None = None
    match_point: bool = False
    kills: list[Kill] = Field(default_factory=list)
    assists: int = 0
    death_s: float | None = None
    bursts: list[Burst] = Field(default_factory=list)
    outcome: Outcome = Field(default_factory=Outcome)
    kda_before: Kda | None = Field(default_factory=Kda)  # None: OCR did not read it
    kda_after: Kda | None = None  # OCR only: the last read of the round
    window: Window | None = None
    rank: int | None = None
    verdict: Verdict | None = None

    @property
    def multikill(self) -> int:
        return len(self.kills) if len(self.kills) >= 2 else 0


class RoundNote(_Model):
    """What a person or another tool knows about a round that the log does not.

    `start_s`/`end_s` bound the round; every other field is optional."""

    number: int = Field(..., ge=1, le=99)
    start_s: float = Field(..., ge=0)
    end_s: float = Field(..., gt=0)
    score: Score | None = None
    side: Side | None = None
    buy: Buy | None = None
    result: Result | None = None
    clutch_size: int | None = Field(None, ge=1, le=5)
    clutch_s: float | None = None
    knife_kills_s: list[float] = Field(default_factory=list)


class Storyboard(_Model):
    version: int = 1
    game: Literal["valorant"] = "valorant"
    asset_id: str
    source: str = "outplayed_log"
    duration_s: float
    won: bool = False  # the log saw a victory; False is not proof of a loss
    events: list[Event] = Field(default_factory=list)
    rounds: list[Round] = Field(default_factory=list)
    ocr: bool = False  # score and K/D/A come from the HUD only
    final_score: ScoreRead | None = None
    kda_reads: list[KdaRead] = Field(default_factory=list)
    # Kept separate so enabling the fix during analysis cannot change legacy rendering.
    strip_defeat_s: float | None = Field(default=None, exclude_if=lambda v: v is None)

    def round_at(self, t: float) -> Round | None:
        return next((r for r in self.rounds if r.start_s <= t <= r.end_s), None)
