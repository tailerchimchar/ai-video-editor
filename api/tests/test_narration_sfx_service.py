"""The SFX lane's server side (spec-narrate-sfx-lane §6.3.3-6.3.4): cues are
seeded from the join map + the story plans exactly where the render put the
sounds, only for events the lane has not seen, and relocked through anchors
after a re-join."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from ai_video_editor.narration import sfx_service as svc
from ai_video_editor.narration.models import NarrationSession, SfxCue, TakeAnchor
from ai_video_editor.story.join_map import JoinInsert, JoinMap
from ai_video_editor.story.planner import Chapter, ChapterEffect, StoryPlan

GOLDEN_MAP = json.loads(
    (Path(__file__).parent / "fixtures" / "chapter_edits_golden.json").read_text(encoding="utf-8")
)["map"]


def _raw() -> dict:
    return copy.deepcopy(GOLDEN_MAP)


def _jm(raw: dict) -> JoinMap:
    return JoinMap.model_validate(raw)


def _ch(raw: dict, chapter_id: str) -> dict:
    return next(c for g in raw["games"] for c in g["chapters"] if c["id"] == chapter_id)


def _chapters(raw: dict, round_: str) -> list[dict]:
    return next(g for g in raw["games"] if g["round"] == round_)["chapters"]


def _plan(asset: str, chapters: list[tuple]) -> StoryPlan:
    """chapters: (start_s, end_s, kills, deaths[, effects])."""
    chs = [
        Chapter(
            title="t",
            start_s=c[0],
            end_s=c[1],
            kind="fight",
            kill_times_s=list(c[2]),
            death_times_s=list(c[3]),
            effects=list(c[4]) if len(c) > 4 else [],
        )
        for c in chapters
    ]
    return StoryPlan(asset_id=asset, chapters=chs, total_s=1.0, mic_stream=None, audio="mixed")


def _plans(r1_p02_kills=(305.0,), r1_p02_effects=()) -> dict[str, StoryPlan]:
    return {
        "r1": _plan(
            "a1",
            [
                (50.0, 200.0, (), ()),
                (240.0, 260.0, (250.0,), ()),
                (300.0, 330.0, r1_p02_kills, (), r1_p02_effects),
                (400.0, 420.0, (), (415.0,)),
            ],
        ),
        "r2": _plan(
            "a2", [(20.0, 150.0, (), ()), (180.0, 200.0, (190.0,), ()), (380.0, 410.0, (), ())]
        ),
    }


ids = iter(f"cue{n:04d}" for n in range(1000))


def _seed(jm: JoinMap, plans=None, seen=(), whoosh=True):
    return svc.seed_cues(jm, plans or _plans(), seen, whoosh=whoosh, new_id=lambda: next(ids))


def _kills(cues: list[SfxCue]) -> list[tuple[str, float]]:
    return [(c.kind, c.at_s) for c in cues if c.kind in ("kill", "death")]


# -- seeding -------------------------------------------------------------------
def test_seed_places_kill_in_chapter():
    cues, keys = _seed(_jm(_raw()), whoosh=False)
    kill = next(c for c in cues if c.at_s == 195.0)
    assert kill.kind == "kill" and kill.volume == 0.8 and kill.muted is False
    assert kill.anchor == TakeAnchor(chapter_id="r1:p02", offset_s=5.0, round="r1", rec_s=305.0)
    assert "r1:kill:305.000" in keys
    # hook pick event -> 10, r1:p01 kill 250 -> 180, r1:close death 415 -> 235, r2:p01 190 -> 380
    assert _kills(cues) == [
        ("kill", 10.0),
        ("kill", 180.0),
        ("kill", 195.0),
        ("death", 235.0),
        ("kill", 380.0),
    ]
    assert [c.at_s for c in cues] == sorted(c.at_s for c in cues)


def test_seed_slowmo_shifts_later_kills():
    fx = [ChapterEffect(kind="slowmo", start_s=305.0, end_s=310.0, params={"factor": 0.5})]
    cues, _ = _seed(_jm(_raw()), _plans(r1_p02_kills=(320.0,), r1_p02_effects=fx), whoosh=False)
    assert ("kill", 215.0) in _kills(cues)  # 190 + 20 + 5 s of slow-mo stretch


def test_seed_contiguous_chapters_use_the_piece_own_chapter():
    # after a split applied as a cut the plan holds (240, 300) and (300, 330) back to back
    plans = dict(_plans())
    plans["r1"] = _plan(
        "a1",
        [(50.0, 200.0, (), ()), (240.0, 300.0, (250.0,), ()), (300.0, 330.0, (305.0,), ())],
    )
    cues, _ = _seed(_jm(_raw()), plans, whoosh=False)
    assert ("kill", 195.0) in _kills(cues)


def test_seed_drops_events_outside_the_piece():
    raw = _raw()
    _ch(raw, "r1:p02")["rec_end_s"] = 304.0  # trimmed before the kill
    _ch(raw, "r1:p02")["video_end_s"] = 194.0
    cues, keys = _seed(_jm(raw), whoosh=False)
    assert ("kill", 195.0) not in _kills(cues) and "r1:kill:305.000" not in keys


def test_seed_skips_seen_keys():
    cues, keys = _seed(_jm(_raw()), seen=["r1:kill:305.000"], whoosh=False)
    assert ("kill", 195.0) not in _kills(cues)
    assert "r1:kill:305.000" not in keys and "r1:kill:250.000" in keys


def test_seed_hook_pick_events():
    cues, keys = _seed(_jm(_raw()), whoosh=False)
    hook = next(c for c in cues if c.anchor and c.anchor.hook)
    assert (hook.kind, hook.at_s) == ("kill", 10.0)  # pick rec 305-325 at video 0, event 315
    assert hook.anchor.chapter_id == "hk000001"
    assert "hook:hk000001:kill:315.000" in keys


def test_seed_whoosh_after_fixed_intro():
    cues, keys = _seed(_jm(_raw()))  # intro_s 20: game 1 starts at 20, game 2 at 240
    wh = [(c.at_s, c.at_game) for c in cues if c.kind == "whoosh"]
    assert wh == [(20.25, "r1"), (240.25, "r2")]
    assert {"whoosh:r1", "whoosh:r2"} <= set(keys)
    assert all(c.volume == 1.0 for c in cues if c.kind == "whoosh")
    assert not [c for c in _seed(_jm(_raw()), whoosh=False)[0] if c.kind == "whoosh"]


def test_seed_whoosh_outro():
    jm = _jm(_raw())
    jm.inserts.append(JoinInsert(kind="outro", at_s=400.0, dur_s=20.0, asset="o.mp4"))
    cues, keys = _seed(jm)
    assert (400.25, "outro") in [(c.at_s, c.at_game) for c in cues if c.kind == "whoosh"]
    assert "whoosh:outro" in keys


def test_seed_session_adds_once():
    s = NarrationSession(target={"kind": "joined", "key": "j"})
    assert svc.seed_session(s, _jm(_raw()), _plans(), whoosh=True) is True
    n = len(s.sfx)
    assert n > 0 and len(s.sfx_seen) == n
    assert svc.seed_session(s, _jm(_raw()), _plans(), whoosh=True) is False
    assert len(s.sfx) == n


# -- relock --------------------------------------------------------------------
def _longer_early(raw: dict) -> dict:
    early = _ch(raw, "r1:early@50.0")
    early["rec_end_s"] += 5
    early["video_end_s"] += 5
    for c in _chapters(raw, "r1")[1:]:
        c["video_start_s"] += 5
        c["video_end_s"] += 5
    return raw


def _drop_p02(raw: dict) -> dict:
    g = next(g for g in raw["games"] if g["round"] == "r1")
    g["chapters"] = [c for c in g["chapters"] if c["id"] != "r1:p02"]
    return raw


def _cue(**kw) -> SfxCue:
    return SfxCue(**{"id": "c1", "kind": "kill", "at_s": 195.0, **kw})


def test_relock_moves_anchored_cue():
    cue = _cue(anchor=TakeAnchor(chapter_id="r1:p02", offset_s=5.0, round="r1", rec_s=305.0))
    moved, gone = svc.relock_cues([cue], _jm(_longer_early(_raw())), 0.0)
    assert moved[0].at_s == 200.0 and moved[0].anchor.chapter_id == "r1:p02" and gone == []


def test_relock_keeps_over_removed_cue():
    cue = _cue(anchor=TakeAnchor(chapter_id="r1:p02", offset_s=5.0, round="r1", rec_s=305.0))
    moved, gone = svc.relock_cues([cue], _jm(_drop_p02(_raw())), 3.0)
    assert moved[0].at_s == 195.0 and gone == ["c1"]
    assert svc.over_removed([cue], _jm(_drop_p02(_raw()))) == ["c1"]


def test_relock_whoosh_follows_game_start():
    raw = _raw()
    g2 = next(g for g in raw["games"] if g["round"] == "r2")
    g2["video_start_s"] = 250.0
    cue = _cue(kind="whoosh", at_s=240.25, at_game="r2")
    moved, gone = svc.relock_cues([cue], _jm(raw), 0.0)
    assert moved[0].at_s == 250.25 and gone == []


def test_relock_shifts_plain_cue():
    moved, _ = svc.relock_cues([_cue(at_s=1.0)], _jm(_raw()), 2.0)
    assert moved[0].at_s == 3.0
    moved, _ = svc.relock_cues([_cue(at_s=1.0)], _jm(_raw()), -5.0)
    assert moved[0].at_s == 0.0


# -- model ---------------------------------------------------------------------
def test_sfx_cue_rejects_volume_above_2():
    with pytest.raises(ValidationError):
        _cue(volume=2.5)


def test_old_session_without_sfx_loads():
    s = NarrationSession.model_validate({"target": {"kind": "story", "key": "r1"}})
    assert s.sfx == [] and s.sfx_seen == []
