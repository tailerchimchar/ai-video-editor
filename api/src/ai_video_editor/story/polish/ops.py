"""The op vocabulary and the plan file (`narration/ops.json`).

Every op is a pydantic model discriminated on `op`. The values the owner
fixed (vault: Narration.md "After the narrated export") are defaults here so a
plan only says *where*. `game_level` and `duck` are reserved: they re-mix the
voice/game stems the export writes (`narration/stems/`), and that re-mix is not
built yet, so they are refused with a message."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

RESERVED_OPS: tuple[str, ...] = ("game_level", "duck")


class PolishError(ValueError):
    """A plan the renderer cannot carry out; the message says what and where."""


def _check_span(at: float, until: float, op: str) -> None:
    if until <= at:
        raise ValueError(f"{op}: until_s ({until}) must be after at_s ({at})")


class CaptionWords(BaseModel):
    """Word-by-word captions for the transcript words inside a window."""

    op: Literal["caption_words"] = "caption_words"
    from_s: float
    until_s: float
    fixes: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _span(self):
        _check_span(self.from_s, self.until_s, "caption_words")
        return self


class Label(BaseModel):
    """A short tag at the top ("LESSON #1", "CHEATER RECALL")."""

    op: Literal["label"] = "label"
    text: str
    at_s: float
    until_s: float
    color: Literal["gold", "white"] = "gold"
    size: int = 70  # a long note wraps to lines within 1700 px at a smaller size

    @model_validator(mode="after")
    def _span(self):
        _check_span(self.at_s, self.until_s, "label")
        return self


class ZoomHold(BaseModel):
    """Punch in on an outplay and hold (owner: 5 s, not 3)."""

    op: Literal["zoom_hold"] = "zoom_hold"
    at_s: float
    until_s: float
    crop: tuple[int, int, int, int] = (1370, 771, 215, 215)

    @model_validator(mode="after")
    def _span(self):
        _check_span(self.at_s, self.until_s, "zoom_hold")
        return self


class Wasted(BaseModel):
    """GTA-style death (owner 2026-12-03, once or twice a video, on his own
    deaths): from `at_s` the picture runs at half speed in full colour; when
    the horn of the wasted sound rises (`grey_after_s`) it turns grey and
    grainy and a small red lowercase "wasted" lands. `until_s` defaults to
    `at_s + 4.8` (2.4 s of real footage at `slow` 2.0)."""

    op: Literal["wasted"] = "wasted"
    at_s: float
    until_s: float | None = None  # default at_s + 4.8
    text: str = "wasted"
    text_size: int = 120
    grey_after_s: float = 2.35  # the horn in sfx/wasted.wav
    slow: float = 2.0
    sound: str | None = "wasted"  # a library sound; None = silent
    volume: float = 0.8

    @model_validator(mode="after")
    def _span(self):
        if self.until_s is None:
            self.until_s = self.at_s + 4.8
        _check_span(self.at_s, self.until_s, "wasted")
        return self


class ItemPop(BaseModel):
    """The item's icon, top centre, with its name and a ka-ching; never the shop."""

    op: Literal["item_pop"] = "item_pop"
    item: str
    at_s: float
    until_s: float | None = None
    kaching: bool = True

    @model_validator(mode="after")
    def _defaults(self):
        if self.until_s is None:
            self.until_s = self.at_s + 3.0
        _check_span(self.at_s, self.until_s, "item_pop")
        return self


class Sticker(BaseModel):
    """A big sticker that fades in and out: the side-eye dog (`image`, owner
    2026-12-03) or an emoji. `image` is a PNG path, absolute or relative to
    the workspace (`stickers/side_eye_dog.png`); `alpha` defaults to 0.38 for
    an emoji and 0.9 for an image."""

    op: Literal["sticker"] = "sticker"
    emoji: str = "\U0001f612"
    image: str | None = None
    at_s: float
    until_s: float
    size_px: int = 620
    alpha: float | None = None
    x: int | None = None  # None = centred
    y: int | None = None  # None = centre, 60 px up

    @model_validator(mode="after")
    def _span(self):
        _check_span(self.at_s, self.until_s, "sticker")
        return self


class Attribution(BaseModel):
    """A quote's source revealed after the last word, optionally a second line
    (the "(probably)") and a gong."""

    op: Literal["attribution"] = "attribution"
    text: str
    at_s: float
    until_s: float
    second_text: str | None = None
    second_at_s: float | None = None
    gong: bool = False

    @model_validator(mode="after")
    def _defaults(self):
        _check_span(self.at_s, self.until_s, "attribution")
        if self.second_text is not None and self.second_at_s is None:
            self.second_at_s = self.at_s + 2.0
        return self


class SfxAt(BaseModel):
    """A sound from the library at a second."""

    op: Literal["sfx_at"] = "sfx_at"
    name: str
    at_s: float
    volume: float = 0.7


class EndCardLp(BaseModel):
    """The LP thermometer on the end card: start, now, Grandmaster, Challenger."""

    op: Literal["end_card_lp"] = "end_card_lp"
    start: int
    now: int
    gm: int
    chall: int
    at_s: float
    until_s: float | None = None

    @model_validator(mode="after")
    def _span(self):
        if self.until_s is not None:
            _check_span(self.at_s, self.until_s, "end_card_lp")
        return self


Op = Annotated[
    CaptionWords | Label | ZoomHold | Wasted | ItemPop | Sticker | Attribution | SfxAt | EndCardLp,
    Field(discriminator="op"),
]


class PolishPlan(BaseModel):
    version: Literal[1] = 1
    stem: str
    ops: list[Op]


def _reserved(raw: dict) -> str | None:
    for op in raw.get("ops", []) if isinstance(raw, dict) else []:
        name = op.get("op") if isinstance(op, dict) else None
        if name in RESERVED_OPS:
            return name
    return None


def load_plan(path: Path) -> PolishPlan:
    """Read a plan file; every refusal is a PolishError naming the file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolishError(f"{path.name}: {exc}") from exc
    name = _reserved(raw)
    if name:
        raise PolishError(
            f"{path.name}: {name} needs the re-mix from the voice/game stems "
            "(spec-every-stage-travels); not available yet"
        )
    try:
        return PolishPlan.model_validate(raw)
    except ValidationError as exc:
        raise PolishError(f"{path.name}: {exc}") from exc


def save_plan(plan: PolishPlan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(plan.model_dump_json(indent=1), encoding="utf-8")
