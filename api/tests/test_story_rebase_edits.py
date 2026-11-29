"""rebase_edits: carry a stale edits file over to the current join map
(spec-clip-edits-phase2 §4.9, edge 18)."""

from __future__ import annotations

import copy

from tests.test_story_chapter_edits import GOLDEN

from ai_video_editor.story.hook_edits import EditChapter, EditPick, HookEdits, base_digest
from ai_video_editor.story.join_map import JoinMap
from ai_video_editor.story.rebase_edits import rebase_edits


def _map_without(round_: str, chapter_id: str) -> JoinMap:
    """The golden map re-joined for an unrelated reason: one chapter is gone."""
    m = copy.deepcopy(GOLDEN["map"])
    for g in m["games"]:
        if g["round"] == round_:
            g["chapters"] = [c for c in g["chapters"] if c["id"] != chapter_id]
    return JoinMap.model_validate(m)


def _stale(chapters: dict, picks: list[EditPick] | None = None) -> HookEdits:
    e = HookEdits.model_validate({**GOLDEN["edits"], "base_digest": "sha256:000000000000"})
    if picks is not None:
        e.hook.picks = picks
    e.chapters = chapters
    return e


def test_unrelated_rejoin_keeps_surviving_ids_lists_others_refreshes_digest():
    jm = _map_without("r2", "r2:p01")
    edits = _stale(
        {
            "r1": [
                EditChapter(id="r1:p01", end_s=-2.0),
                EditChapter(id="r1:p02", end_s=-3.0),
                EditChapter(id="a0000001", split_from="r1:p02", rec_split_s=327.0),
            ],
            "r2": [EditChapter(id="r2:p01", start_s=1.0)],
        }
    )
    out, dropped = rebase_edits(jm, edits)
    assert out.base_digest == base_digest(jm.hook, jm) != edits.base_digest
    assert [p.id for p in out.hook.picks] == ["hk000001"]
    assert [e.id for e in out.chapters["r1"]] == ["r1:p01", "r1:p02", "a0000001"]
    assert out.chapters["r1"][0].end_s == -2.0
    assert "r2" not in out.chapters
    assert [(d.kind, d.id, d.round) for d in dropped] == [("chapter", "r2:p01", "r2")]
    assert dropped[0].reason


def test_hook_pick_on_a_gone_chapter_is_left_out():
    jm = _map_without("r2", "r2:p01")
    picks = [
        EditPick(id="hk000001", chapter_id="r1:p02"),
        EditPick(id="hk000002", chapter_id="r2:p01", at_s=30.0),
    ]
    out, dropped = rebase_edits(jm, _stale({}, picks))
    assert [p.id for p in out.hook.picks] == ["hk000001"]
    assert [(d.kind, d.id, d.round) for d in dropped] == [("hook", "hk000002", None)]


def test_split_piece_whose_parent_is_gone_is_left_out_with_its_children():
    jm = _map_without("r2", "r2:p01")
    edits = _stale(
        {
            "r2": [
                EditChapter(id="r2:p01", end_s=-5.0),
                EditChapter(id="b0000001", split_from="r2:p01", rec_split_s=190.0),
                EditChapter(id="b0000002", split_from="b0000001", rec_split_s=195.0),
            ]
        }
    )
    out, dropped = rebase_edits(jm, edits)
    assert out.chapters == {}
    assert [d.id for d in dropped] == ["r2:p01", "b0000001", "b0000002"]


def test_entry_the_rules_refuse_now_is_left_out_with_the_rule():
    # the hook now uses r1:p02 and the stale file dropped it: the hook wins
    jm = JoinMap.model_validate(GOLDEN["map"])
    edits = _stale({"r1": [EditChapter(id="r1:p02", dropped=True)]})
    out, dropped = rebase_edits(jm, edits)
    assert out.chapters == {}
    assert [(d.id, d.reason) for d in dropped] == [("r1:p02", "remove it from the hook first")]


def test_offsets_are_clamped_against_the_current_map():
    jm = JoinMap.model_validate(GOLDEN["map"])
    out, dropped = rebase_edits(jm, _stale({"r1": [EditChapter(id="r1:p01", start_s=100.0)]}))
    assert dropped == []
    assert out.chapters["r1"][0].start_s == 39.5  # stops 0.5 s after the opening


def test_v2_map_drops_every_chapter_edit_keeps_the_hook():
    jm = JoinMap.model_validate({**GOLDEN["map"], "schema_version": 2})
    out, dropped = rebase_edits(jm, _stale({"r1": [EditChapter(id="r1:p01", end_s=-2.0)]}))
    assert out.chapters == {} and [p.id for p in out.hook.picks] == ["hk000001"]
    assert [(d.id, d.reason) for d in dropped] == [("r1:p01", "re-join on master to edit chapters")]
