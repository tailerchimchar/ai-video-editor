"""Chapter edit routes (real `joined` target, sandbox workspace, the golden v3 map)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.test_story_chapter_edits import GOLDEN

from ai_video_editor.config import settings

BASE = "/api/v1/narration/joined/joined_t"
RENDERED_PICK = {
    "id": "hk000001",
    "chapter_id": "r1:p02",
    "at_s": 0.0,
    "start_s": 0.0,
    "end_s": 0.0,
}


def _story() -> Path:
    d = Path(settings.workspace_dir) / "story"
    d.mkdir(parents=True, exist_ok=True)
    (d / "joined_t.mp4").write_bytes(b"x")
    return d


def _write_map(d: Path, **overrides) -> None:
    jm = {**GOLDEN["map"], "video": str(d / "joined_t.mp4"), **overrides}
    (d / "joined_t.join.json").write_text(json.dumps(jm), encoding="utf-8")


@pytest.fixture
def v3_map(client):
    d = _story()
    _write_map(d)
    return d


@pytest.fixture
def v2_map(client):
    d = _story()
    _write_map(d, schema_version=2)
    return d


def _file(d: Path) -> dict:
    return json.loads((d / "joined_t.edits.json").read_text(encoding="utf-8"))


def _piece(view: dict, round_: str, piece_id: str) -> dict:
    game = next(g for g in view["games"] if g["round"] == round_)
    return next(p for p in game["pieces"] if p["id"] == piece_id)


def test_get_chapters_returns_the_view(client, v3_map):
    r = client.get(BASE + "/chapters")
    assert r.status_code == 200
    v = r.json()
    assert v["editable"] is True and v["note"] is None and v["change_count"] == 0
    assert [g["round"] for g in v["games"]] == ["r1", "r2"]
    assert _piece(v, "r1", "r1:p02")["in_hook"] is True


def test_get_chapters_404_without_a_map(client):
    _story()
    r = client.get(BASE + "/chapters")
    assert r.status_code == 404 and r.json()["detail"] == "no hook data for this video"


def test_put_offsets_returns_clamped_values_and_writes_v2(client, v3_map):
    r = client.put(
        BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "start_s": 100}]}}
    )
    assert r.status_code == 200
    p = _piece(r.json(), "r1", "r1:p01")
    assert p["start_s"] == 39.5 and p["rec_start_s"] == 200.5  # stops 0.5 s after the opening
    assert r.json()["change_count"] == 1
    f = _file(v3_map)
    assert f["schema_version"] == 2
    assert f["chapters"]["r1"][0]["id"] == "r1:p01" and f["chapters"]["r1"][0]["start_s"] == 39.5


def test_put_a_split_counts_one_change(client, v3_map):
    body = {
        "chapters": {
            "r1": [
                {"id": "r1:p01", "end_s": -10},
                {"id": "a0000001", "split_from": "r1:p01", "rec_split_s": 250.0},
            ]
        }
    }
    r = client.put(BASE + "/chapters", json=body)
    assert r.status_code == 200 and r.json()["change_count"] == 1


def test_put_unknown_id_422_names_it(client, v3_map):
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:nope"}]}})
    assert r.status_code == 422 and "r1:nope" in r.json()["detail"]


def test_put_drop_of_the_ending_422(client, v3_map):
    body = {"chapters": {"r1": [{"id": "r1:close@400.0", "dropped": True}]}}
    r = client.put(BASE + "/chapters", json=body)
    assert r.status_code == 422 and r.json()["detail"] == "the ending keeps its end"
    assert not (v3_map / "joined_t.edits.json").exists()


def test_put_stale_edits_409(client, v3_map):
    stale = {
        "schema_version": 2,
        "video": "joined_t",
        "base_digest": "sha256:000000000000",
        "hook": {"mode": "play", "title": None, "picks": []},
        "chapters": {},
    }
    (v3_map / "joined_t.edits.json").write_text(json.dumps(stale), encoding="utf-8")
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    assert r.status_code == 409
    assert r.json()["detail"] == "the video was re-joined since these changes: discard or rebase"
    assert client.get(BASE + "/chapters").json()["stale_edits"] is True


def test_put_hook_keeps_chapters(client, v3_map):
    client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    moved = {**RENDERED_PICK, "end_s": -3.0}
    r = client.put(BASE + "/hook", json={"picks": [moved]})
    assert r.status_code == 200 and r.json()["dirty"] is True
    f = _file(v3_map)
    assert f["chapters"]["r1"][0]["end_s"] == -2.0
    assert f["hook"]["picks"][0]["end_s"] == -3.0


def test_put_chapters_keeps_the_hook(client, v3_map):
    moved = {**RENDERED_PICK, "end_s": -3.0}
    assert client.put(BASE + "/hook", json={"picks": [moved]}).status_code == 200
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    assert r.status_code == 200
    f = _file(v3_map)
    assert f["hook"]["picks"][0]["end_s"] == -3.0 and f["chapters"]["r1"][0]["end_s"] == -2.0
    assert client.get(BASE + "/hook").json()["dirty"] is True


def test_hook_back_to_rendered_with_chapter_edits_keeps_the_file(client, v3_map):
    client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    r = client.put(BASE + "/hook", json={"picks": [RENDERED_PICK]})
    assert r.status_code == 200 and r.json()["dirty"] is False
    assert _file(v3_map)["chapters"]["r1"][0]["end_s"] == -2.0
    r = client.delete(BASE + "/hook")
    assert r.status_code == 200 and r.json()["dirty"] is False
    assert _file(v3_map)["chapters"]["r1"][0]["end_s"] == -2.0


def test_delete_chapters_keeps_the_hook_and_drops_an_empty_file(client, v3_map):
    moved = {**RENDERED_PICK, "end_s": -3.0}
    client.put(BASE + "/hook", json={"picks": [moved]})
    client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    r = client.delete(BASE + "/chapters")
    assert r.status_code == 200 and r.json()["change_count"] == 0
    f = _file(v3_map)
    assert f["chapters"] == {} and f["hook"]["picks"][0]["end_s"] == -3.0
    client.put(BASE + "/hook", json={"picks": [RENDERED_PICK]})
    assert not (v3_map / "joined_t.edits.json").exists()


def test_put_chapters_back_to_rendered_writes_no_file(client, v3_map):
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01"}]}})
    assert r.status_code == 200 and r.json()["dirty"] is False
    assert not (v3_map / "joined_t.edits.json").exists()


def test_v2_map_is_read_only(client, v2_map):
    r = client.get(BASE + "/chapters")
    assert r.status_code == 200
    assert r.json()["editable"] is False
    assert r.json()["note"] == "re-join on master to edit chapters"
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    assert r.status_code == 422 and r.json()["detail"] == "re-join on master to edit chapters"


def test_storyboard_carries_the_chapters_view(client, v3_map):
    client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}})
    sb = client.get(BASE + "/storyboard").json()
    assert sb["chapters"]["editable"] is True and sb["chapters"]["change_count"] == 1
    assert _piece(sb["chapters"], "r1", "r1:p01")["end_s"] == -2.0


def test_put_hook_refuses_a_pick_of_a_dropped_chapter(client, v3_map):
    r = client.put(
        BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "dropped": True}]}}
    )
    assert r.status_code == 200
    pick = {"id": "hk000002", "chapter_id": "r1:p01", "at_s": 30.0}
    r = client.put(BASE + "/hook", json={"picks": [RENDERED_PICK, pick]})
    assert r.status_code == 422
    assert r.json()["detail"] == "that chapter is dropped: restore it first"
    assert [p["id"] for p in _file(v3_map)["hook"]["picks"]] == ["hk000001"]  # unchanged


# -- rebase on 409 (spec §4.9, edge 18) -------------------------------------


def _write_stale(d: Path, chapters: dict, picks: list | None = None) -> None:
    stale = {
        "schema_version": 2,
        "video": "joined_t",
        "base_digest": "sha256:000000000000",
        "hook": {"mode": "play", "title": None, "picks": picks or [RENDERED_PICK]},
        "chapters": chapters,
    }
    (d / "joined_t.edits.json").write_text(json.dumps(stale), encoding="utf-8")


def test_rebase_keeps_surviving_edits_and_lists_the_rest(client, v3_map):
    gone = {"id": "hk000002", "chapter_id": "r9:gone", "at_s": 30.0}
    _write_stale(
        v3_map,
        {
            "r1": [{"id": "r1:p01", "end_s": -2}],
            "r2": [{"id": "r2:nope", "start_s": 1}],
            "r9": [{"id": "r9:x"}],
        },
        picks=[RENDERED_PICK, gone],
    )
    r = client.post(BASE + "/edits/rebase")
    assert r.status_code == 200
    body = r.json()
    assert body["hook"]["stale_edits"] is False and body["chapters"]["stale_edits"] is False
    assert body["chapters"]["change_count"] == 1
    assert body["kept"] == 2  # the rendered pick + the r1:p01 trim
    assert [(d["kind"], d["id"]) for d in body["dropped"]] == [
        ("hook", "hk000002"),
        ("chapter", "r2:nope"),
        ("chapter", "r9:x"),
    ]
    f = _file(v3_map)
    assert f["base_digest"] == body["hook"]["base_digest"]
    assert f["chapters"] == {"r1": [{**f["chapters"]["r1"][0], "end_s": -2.0}]}
    assert [p["id"] for p in f["hook"]["picks"]] == ["hk000001"]
    # the file is fresh: a normal save works again
    r = client.put(BASE + "/chapters", json={"chapters": {"r1": [{"id": "r1:p01", "end_s": -3}]}})
    assert r.status_code == 200


def test_rebase_with_nothing_left_deletes_the_file(client, v3_map):
    _write_stale(v3_map, {"r1": [{"id": "r1:gone"}]})
    r = client.post(BASE + "/edits/rebase")
    assert r.status_code == 200 and r.json()["chapters"]["dirty"] is False
    assert not (v3_map / "joined_t.edits.json").exists()


def test_rebase_404_without_an_edits_file(client, v3_map):
    r = client.post(BASE + "/edits/rebase")
    assert r.status_code == 404 and r.json()["detail"] == "no edits file"


def test_rebase_404_without_a_map(client):
    _story()
    r = client.post(BASE + "/edits/rebase")
    assert r.status_code == 404 and r.json()["detail"] == "no hook data for this video"
