"""chapter_edits: the pure body-chapter rules, driven by the golden table.

Golden table format (`fixtures/chapter_edits_golden.json`, also read by the web
mirror `web/src/lib/__tests__/chapterEdits.test.ts`; plain JSON in and out):

- top level: `video` (the stem), `map` (a v3 join map), `edits` (the base edits
  file: hook picks, no chapter edits) and `cases`.
- each case: `name`, `edge` (spec §5 number or null), `op` ("clamp" | "split" |
  "drop" | "restore" | "view") and `args`, plus optional inputs:
  - `map_overrides`: top-level keys merged over `map` (e.g. `schema_version: 2`);
  - `given`: the edits file's `chapters` before the op (round -> entries; an
    entry's omitted fields take the `EditChapter` defaults);
  - `edits`: a whole edits file replacing `edits` (then `given` is ignored).
- `args` per op:
  - clamp: `round, piece_id, start_s, end_s, keep` ("start" | "end");
  - split: `round, piece_id, rec_t, new_id` (the right piece's id);
  - drop / restore: `round, piece_id`; view: `{}`.
- `expect` is one of:
  - `{"error": msg}`: the op raises ValueError with exactly `msg`;
  - clamp: `{"start_s", "end_s", "notes"}` (notes in order);
  - split / drop / restore: `{"chapters": ...}` = the resulting edits file's
    `chapters`, every entry with all six fields, entries chronological, rounds
    without entries left out; optionally `"view"` checked on the result;
  - view (and the optional `"view"` above): a subset of `chapters_view`: any
    top-level key (`editable`, `note`, `dirty`, `change_count`), `games` (a list
    of subsets, by position), and `pieces` (round -> the full piece list in
    order, each a subset of the piece's fields; `gained` as [[start, end], ...]).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from ai_video_editor.story import chapter_edits as ce
from ai_video_editor.story.hook_edits import (
    EditChapter,
    HookEdits,
    base_digest,
    fresh_edits,
)
from ai_video_editor.story.join_map import JoinMap

GOLDEN = json.loads(
    (Path(__file__).parent / "fixtures" / "chapter_edits_golden.json").read_text(encoding="utf-8")
)


def _map(overrides: dict | None = None) -> JoinMap:
    return JoinMap.model_validate({**GOLDEN["map"], **(overrides or {})})


def _edits(chapters: dict | None = None) -> HookEdits:
    return HookEdits.model_validate({**GOLDEN["edits"], "chapters": chapters or {}})


def _inputs(case) -> tuple[JoinMap, HookEdits]:
    jm = _map(case.get("map_overrides"))
    edits = (
        HookEdits.model_validate(case["edits"]) if "edits" in case else _edits(case.get("given"))
    )
    return jm, edits


def _chapters_json(e: HookEdits) -> dict:
    return {r: [c.model_dump(mode="json") for c in lst] for r, lst in e.chapters.items()}


def _check_view(view: ce.ChaptersView, expect: dict) -> None:
    got = view.model_dump(mode="json")
    for key, want in expect.items():
        if key == "pieces":
            by_round = {g["round"]: g["pieces"] for g in got["games"]}
            for rnd, want_pieces in want.items():
                have = by_round[rnd]
                assert [p["id"] for p in have] == [p["id"] for p in want_pieces], rnd
                for h, w in zip(have, want_pieces, strict=True):
                    assert {k: h[k] for k in w} == w, h["id"]
        elif key == "games":
            for h, w in zip(got["games"], want, strict=True):
                assert {k: h[k] for k in w} == w
        else:
            assert got[key] == want, key


def _run(case, jm: JoinMap, edits: HookEdits):
    a = case["args"]
    op = case["op"]
    if op == "clamp":
        return ce.clamp_chapter(
            jm, edits, a["round"], a["piece_id"], a["start_s"], a["end_s"], a["keep"]
        )
    if op == "split":
        return ce.split_chapter(
            jm, edits, a["round"], a["piece_id"], a["rec_t"], new_id=a.get("new_id")
        )
    if op == "drop":
        return ce.drop_chapter(jm, edits, a["round"], a["piece_id"])
    if op == "restore":
        return ce.restore_chapter(jm, edits, a["round"], a["piece_id"])
    if op == "view":
        return ce.chapters_view(jm, GOLDEN["video"], edits)
    raise AssertionError(f"unknown op {op}")


@pytest.mark.parametrize("case", GOLDEN["cases"], ids=[c["name"] for c in GOLDEN["cases"]])
def test_golden(case):
    jm, edits = _inputs(case)
    expect = case["expect"]
    if "error" in expect:
        with pytest.raises(ValueError) as e:
            _run(case, jm, edits)
        assert str(e.value) == expect["error"]
        return
    out = _run(case, jm, edits)
    if case["op"] == "clamp":
        s, e, notes = out
        assert {"start_s": s, "end_s": e, "notes": notes} == expect
    elif case["op"] == "view":
        _check_view(out, expect)
    else:
        assert _chapters_json(out) == expect["chapters"]
        assert out.schema_version == 2
        if "view" in expect:
            _check_view(ce.chapters_view(jm, GOLDEN["video"], out), expect["view"])


def test_golden_covers_the_spec_edges():
    edges = {c["edge"] for c in GOLDEN["cases"]}
    assert {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13, 14, 16, 17} <= edges


# --- edits file v2 ---------------------------------------------------------


def test_v1_edits_file_loads_with_no_chapters(tmp_path, monkeypatch):
    from ai_video_editor.story import hook_edits as he

    monkeypatch.setattr(he.settings, "workspace_dir", tmp_path)
    (tmp_path / "story").mkdir()
    raw = {k: v for k, v in GOLDEN["edits"].items() if k != "chapters"}
    raw["schema_version"] = 1
    (tmp_path / "story" / "j.edits.json").write_text(json.dumps(raw), encoding="utf-8")
    e = he.load_edits("j")
    assert e.schema_version == 1 and e.chapters == {}
    assert HookEdits(video="j", base_digest="d", hook=e.hook).schema_version == 2


def test_edit_chapter_dropped_has_no_offsets():
    with pytest.raises(ValueError, match="dropped"):
        EditChapter(id="x", dropped=True, end_s=1.0)
    assert EditChapter(id="x", dropped=True).start_s == 0.0


def test_edits_with_chapters_round_trip_on_disk(tmp_path, monkeypatch):
    from ai_video_editor.story import hook_edits as he

    monkeypatch.setattr(he.settings, "workspace_dir", tmp_path)
    e = _edits({"r1": [{"id": "r1:p01", "start_s": 2.0}]}).model_copy(update={"video": "j"})
    he.save_edits(e)
    assert he.load_edits("j") == e


# --- base digest (R3) ------------------------------------------------------


def test_digest_of_a_v2_map_is_the_phase1_hook_digest():
    jm = _map({"schema_version": 2})
    assert base_digest(jm.hook, jm) == base_digest(jm.hook)
    jm.games[0].chapters[1].rec_end_s = 999.0
    assert base_digest(jm.hook, jm) == base_digest(jm.hook)


def test_digest_of_a_v3_map_covers_chapter_ids_and_windows():
    jm = _map()
    d = base_digest(jm.hook, jm)
    assert d.startswith("sha256:") and d != base_digest(jm.hook)
    assert base_digest(_map().hook, _map()) == d
    moved = _map()
    moved.games[0].chapters[1].rec_end_s = 261.0
    assert base_digest(moved.hook, moved) != d
    renamed = _map()
    renamed.games[1].chapters[1].id = "r2:p09"
    assert base_digest(renamed.hook, renamed) != d
    other = _map()
    other.games[0].chapters[1].video_start_s = 1.0  # not part of the digest
    other.games[0].chapters[1].title = "x"
    assert base_digest(other.hook, other) == d


def test_fresh_edits_and_view_use_the_map_digest():
    jm = _map()
    assert fresh_edits(jm, "j").base_digest == base_digest(jm.hook, jm)
    e = fresh_edits(jm, "j")
    v = ce.chapters_view(jm, "j", e)
    assert not v.stale_edits and v.base_digest == v.edits_digest == e.base_digest
    assert ce.chapters_view(jm, "j", _edits()).stale_edits  # sha256:golden
    assert ce.chapters_view(jm, "j", None).edits_digest is None


# --- the rest of the pure API -----------------------------------------------


def test_limits_without_a_recording_length_only_stop_at_neighbours():
    jm = _map()
    jm.games[0].rec_duration_s = None
    e = _edits()
    assert ce.limits(jm, e, "r1", "r1:close@400.0") == (330.5, math.inf)
    assert ce.clamp_chapter(jm, e, "r1", "r1:close@400.0", 0.0, 500.0, "start") == (
        0.0,
        500.0,
        [],
    )
    view = ce.chapters_view(jm, "j", e)
    assert view.games[0].pieces[-1].limit_hi_rec_s is None


def test_unknown_round_and_piece():
    jm, e = _map(), _edits()
    with pytest.raises(ValueError, match="unknown round: r9"):
        ce.clamp_chapter(jm, e, "r9", "x", 0, 0, "start")
    with pytest.raises(ValueError, match="unknown chapter id: r1:nope"):
        ce.drop_chapter(jm, e, "r1", "r1:nope")
    with pytest.raises(ValueError, match="not dropped"):
        ce.restore_chapter(jm, e, "r1", "r1:p01")


def test_split_makes_a_random_8_hex_id_by_default_and_nests():
    jm = _map()
    out = ce.split_chapter(jm, _edits(), "r1", "r1:early@50.0", 100.0)
    right = out.chapters["r1"][1]
    assert len(right.id) == 8 and right.split_from == "r1:early@50.0"
    # split the right piece again: the new piece hangs off it, base end = the root's
    out2 = ce.split_chapter(jm, out, "r1", right.id, 150.0, new_id="n0000002")
    ps = ce.pieces(jm, out2)["r1"]
    got = [(p.id, p.parent_id, p.rec_start_s, p.rec_end_s, p.protect_start) for p in ps[:3]]
    assert got == [
        ("r1:early@50.0", "r1:early@50.0", 50.0, 100.0, True),
        (right.id, "r1:early@50.0", 100.0, 150.0, False),
        ("n0000002", "r1:early@50.0", 150.0, 200.0, False),
    ]
    assert [p.title for p in ps[:3]] == ["Early game", "Early game · 2", "Early game · 3"]
    # the inner piece of the opening is a normal chapter: it can be dropped
    dropped = ce.drop_chapter(jm, out2, "r1", right.id)
    assert [c.dropped for c in dropped.chapters["r1"]] == [False, True, False]


def test_split_refuses_a_dropped_piece_and_a_taken_id():
    jm = _map()
    e = _edits({"r1": [{"id": "r1:p01", "dropped": True}]})
    with pytest.raises(ValueError, match="dropped"):
        ce.split_chapter(jm, e, "r1", "r1:p01", 250.0, new_id="a0000001")
    with pytest.raises(ValueError, match="already used"):
        ce.split_chapter(jm, _edits(), "r1", "r1:p01", 250.0, new_id="r1:p02")


def test_restore_without_room_is_refused():
    jm = _map()
    e = _edits({"r1": [{"id": "r1:p01", "dropped": True}, {"id": "r1:early@50.0", "end_s": 99.5}]})
    with pytest.raises(ValueError, match="no room"):
        ce.restore_chapter(jm, e, "r1", "r1:p01")


def test_validate_chapters_rejects_bad_files():
    jm = _map()

    def v(chapters):
        return ce.validate_chapters(
            jm, {r: [EditChapter.model_validate(x) for x in lst] for r, lst in chapters.items()}
        )

    with pytest.raises(ValueError, match="unknown round: r9"):
        v({"r9": []})
    with pytest.raises(ValueError, match="unknown chapter id: zz"):
        v({"r1": [{"id": "zz"}]})
    with pytest.raises(ValueError, match="duplicate chapter id: r1:p01"):
        v({"r1": [{"id": "r1:p01"}, {"id": "r1:p01", "start_s": 1}]})
    with pytest.raises(ValueError, match="unknown split_from: r1:nope"):
        v({"r1": [{"id": "a1", "split_from": "r1:nope", "rec_split_s": 250}]})
    with pytest.raises(ValueError, match="rec_split_s"):
        v({"r1": [{"id": "a1", "split_from": "r1:p01"}]})
    with pytest.raises(ValueError, match="outside"):
        v({"r1": [{"id": "a1", "split_from": "r1:p01", "rec_split_s": 280}]})
    with pytest.raises(ValueError, match="the opening keeps its start"):
        v({"r1": [{"id": "r1:early@50.0", "dropped": True}]})
    with pytest.raises(ValueError, match="remove it from the hook first"):
        v({"r1": [{"id": "r1:p02", "dropped": True}]})
    with pytest.raises(ValueError, match="a hook clip spans this point"):
        v(
            {
                "r1": [
                    {"id": "r1:p02", "end_s": -15},
                    {"id": "a1", "split_from": "r1:p02", "rec_split_s": 315},
                ]
            }
        )
    with pytest.raises(ValueError, match="too close to the edge to split"):
        v(
            {
                "r1": [
                    {"id": "r1:p01", "end_s": -19},
                    {"id": "a1", "split_from": "r1:p01", "rec_split_s": 241},
                ]
            }
        )
    with pytest.raises(ValueError, match="re-join on master"):
        ce.validate_chapters(_map({"schema_version": 2}), {})


def test_validate_chapters_clamps_and_normalises():
    jm = _map()
    out = ce.validate_chapters(
        jm,
        {
            "r1": [
                EditChapter(id="r1:close@400.0", start_s=0, end_s=-5),  # protected end
                EditChapter(id="r1:p01", start_s=0, end_s=100),  # into p02
                EditChapter(id="r1:early@50.0"),  # no change: left out
            ],
            "r2": [],
        },
    )
    assert out == {
        "r1": [
            EditChapter(id="r1:p01", start_s=0.0, end_s=39.5),
        ]
    }


def test_view_skips_pieces_a_stale_file_names():
    e = _edits(
        {
            "r1": [
                {"id": "r1:gone", "start_s": 3.0},
                {"id": "a1", "split_from": "r1:gone", "rec_split_s": 250.0},
            ]
        }
    )
    v = ce.chapters_view(_map(), "j", e)
    assert [p.id for p in v.games[0].pieces] == [
        "r1:early@50.0",
        "r1:p01",
        "r1:p02",
        "r1:close@400.0",
    ]
    assert v.change_count == 0


def test_validate_chapters_an_extend_earlier_never_trims_the_untouched_neighbour():
    out = ce.validate_chapters(_map(), {"r1": [EditChapter(id="r1:p01", start_s=100)]})
    assert out == {"r1": [EditChapter(id="r1:p01", start_s=39.5)]}  # 0.5 s after the opening
