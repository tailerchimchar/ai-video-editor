"""Take anchors (spec-clip-edits-phase2 §4.8, edge 15): every take on a joined
video remembers the chapter (or hook pick) it starts over, so a re-join that
moves, splits, trims or drops chapters relocks each take onto its own footage."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.narration import targets
from ai_video_editor.narration.anchors import anchor_at, resolve
from ai_video_editor.narration.models import TakeAnchor
from ai_video_editor.story.join_map import JoinMap

GOLDEN_MAP = json.loads(
    (Path(__file__).parent / "fixtures" / "chapter_edits_golden.json").read_text(encoding="utf-8")
)["map"]
BASE = "/api/v1/narration/joined/joined_t"
WEBM = {"Content-Type": "video/webm"}


def _raw() -> dict:
    return copy.deepcopy(GOLDEN_MAP)


def _chapters(raw: dict, round_: str) -> list[dict]:
    return next(g for g in raw["games"] if g["round"] == round_)["chapters"]


def _ch(raw: dict, chapter_id: str) -> dict:
    return next(c for g in raw["games"] for c in g["chapters"] if c["id"] == chapter_id)


def _jm(raw: dict) -> JoinMap:
    return JoinMap.model_validate(raw)


def _longer_early(raw: dict) -> dict:
    """r1's opening chapter gained 5 s at its end: everything after it in r1 moves 5 s."""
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


def _split_p02(raw: dict) -> dict:
    """r1:p02 (rec 300-330, video 190-220) split at rec 312 (left piece keeps the
    id) and the right piece trimmed to start at rec 315."""
    chs = _chapters(raw, "r1")
    i = next(n for n, c in enumerate(chs) if c["id"] == "r1:p02")
    left = {**chs[i], "rec_end_s": 312.0, "video_end_s": 202.0}
    right = {
        **chs[i],
        "id": "r1:fight@315.0",
        "play_id": None,
        "split_from": "r1:p02",
        "rec_start_s": 315.0,
        "video_start_s": 202.0,
        "video_end_s": 217.0,
    }
    chs[i : i + 1] = [left, right]
    return raw


# -- pure: video second -> anchor ----------------------------------------------
def test_anchor_at_a_chapter_second():
    a = anchor_at(_jm(_raw()), 25.0)
    assert a == TakeAnchor(chapter_id="r1:early@50.0", offset_s=5.0, round="r1", rec_s=55.0)


def test_anchor_at_a_hook_second():
    a = anchor_at(_jm(_raw()), 5.0)
    assert a is not None and a.hook is True
    assert (a.chapter_id, a.offset_s, a.round, a.rec_s) == ("hk000001", 5.0, "r1", None)


def test_anchor_at_a_card_or_after_the_last_game_is_none():
    raw = _raw()
    _ch(raw, "r1:p01")["video_start_s"] = 172.0  # a 2 s card at 170-172
    jm = _jm(raw)
    assert anchor_at(jm, 171.0) is None
    assert anchor_at(jm, 420.5) is None  # outro / past the end


def test_anchor_resolves_to_the_same_second_in_the_same_map():
    jm = _jm(_raw())
    for t in (5.0, 25.0, 200.0, 380.0):
        a = anchor_at(jm, t)
        assert a is not None and resolve(a, jm) == pytest.approx(t)


# -- pure: anchor -> video second in a new map ---------------------------------
def test_resolve_follows_a_chapter_that_moved():
    a = anchor_at(_jm(_raw()), 200.0)  # r1:p02, 10 s in
    assert resolve(a, _jm(_longer_early(_raw()))) == pytest.approx(205.0)


def test_resolve_dropped_chapter_is_none():
    a = anchor_at(_jm(_raw()), 200.0)
    assert resolve(a, _jm(_drop_p02(_raw()))) is None


def test_resolve_split_follows_the_piece_holding_the_recording_second():
    a = anchor_at(_jm(_raw()), 210.0)  # rec 320: the right piece after the split
    assert resolve(a, _jm(_split_p02(_raw()))) == pytest.approx(207.0)
    b = anchor_at(_jm(_raw()), 195.0)  # rec 305: still in the left piece
    assert resolve(b, _jm(_split_p02(_raw()))) == pytest.approx(195.0)


def test_resolve_trimmed_away_offset_is_none():
    raw = _raw()
    p02 = _ch(raw, "r1:p02")
    p02["rec_end_s"], p02["video_end_s"] = 310.0, 200.0
    a = anchor_at(_jm(_raw()), 215.0)  # rec 325
    assert resolve(a, _jm(raw)) is None


def test_resolve_chapter_whose_id_changed_by_rec_s():
    raw = _raw()
    early = _ch(raw, "r1:early@50.0")
    early.update(id="r1:early@60.0", rec_start_s=60.0, video_end_s=160.0)
    a = anchor_at(_jm(_raw()), 100.0)  # rec 130
    assert resolve(a, _jm(raw)) == pytest.approx(90.0)


def test_resolve_hook_pick_by_id_and_gone_pick_is_none():
    a = anchor_at(_jm(_raw()), 5.0)
    raw = _raw()
    raw["hook"]["picks"][0].update(video_start_s=2.0, video_end_s=22.0)
    assert resolve(a, _jm(raw)) == pytest.approx(7.0)
    raw["hook"]["picks"] = []
    assert resolve(a, _jm(raw)) is None


# -- HTTP: backfill, new takes, relock by anchor -------------------------------
def _story_dir() -> Path:
    d = Path(settings.workspace_dir) / "story"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(raw: dict, video_bytes: bytes = b"v1") -> Path:
    d = _story_dir()
    video = d / "joined_t.mp4"
    video.write_bytes(video_bytes)
    (d / "joined_t.join.json").write_text(
        json.dumps({**raw, "video": str(video)}), encoding="utf-8"
    )
    return video


def _session_file() -> Path:
    return _story_dir() / "_joined" / "joined_t" / "narration" / "session.json"


def _seed_session(starts: list[float], fingerprint: str) -> None:
    path = _session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    takes = [
        {
            "id": f"t{n}",
            "start_s": s,
            "duration_s": 1.0,
            "media": f"t{n}.webm",
            "created_at": "2026-11-29T00:00:00+00:00",
        }
        for n, s in enumerate(starts)
    ]
    session = {
        "target": {"kind": "joined", "key": "joined_t"},
        "game": "league",
        "video_fingerprint": fingerprint,
        "takes": takes,
        "pinned_intro_s": 20.0,
    }
    path.write_text(json.dumps(session), encoding="utf-8")


def _post_take(client, start: float) -> dict:
    r = client.post(
        f"{BASE}/takes?start_s={start}&duration_s=1.0&has_camera=false",
        content=b"abc",
        headers=WEBM,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_backfill_on_load_from_a_v3_map(client):
    video = _write(_raw())
    _seed_session([5.0, 25.0, 420.5], targets.fingerprint(video))
    body = client.get(BASE).json()
    anchors = {t["id"]: t["anchor"] for t in body["session"]["takes"]}
    assert anchors["t0"] == {
        "chapter_id": "hk000001",
        "offset_s": 5.0,
        "hook": True,
        "round": "r1",
        "rec_s": None,
    }
    assert anchors["t1"]["chapter_id"] == "r1:early@50.0" and anchors["t1"]["rec_s"] == 55.0
    assert anchors["t2"] is None
    assert body["over_removed"] == []
    saved = json.loads(_session_file().read_text(encoding="utf-8"))
    assert saved["takes"][1]["anchor"]["chapter_id"] == "r1:early@50.0"


def test_no_backfill_when_stale_or_on_a_v2_map(client):
    _write(_raw())
    _seed_session([25.0], "old-fingerprint")
    assert client.get(BASE).json()["session"]["takes"][0]["anchor"] is None
    video = _write({**_raw(), "schema_version": 2})
    _seed_session([25.0], targets.fingerprint(video))
    assert client.get(BASE).json()["session"]["takes"][0]["anchor"] is None


def test_new_take_gets_an_anchor(client):
    _write(_raw())
    take = _post_take(client, 200.0)
    assert take["anchor"]["chapter_id"] == "r1:p02"
    assert take["anchor"]["offset_s"] == pytest.approx(10.0)
    assert take["anchor"]["rec_s"] == pytest.approx(310.0)


def test_relock_after_the_chapter_before_got_longer(client):
    _write(_raw())
    take = _post_take(client, 200.0)
    other = _post_take(client, 25.0)
    _write(_longer_early(_raw()), b"v2 re-joined")
    assert client.get(BASE).json()["stale"] is True
    body = client.post(f"{BASE}/relock", json={"shift_s": 0}).json()
    starts = {t["id"]: t["start_s"] for t in body["session"]["takes"]}
    assert starts[take["id"]] == pytest.approx(205.0)
    assert starts[other["id"]] == pytest.approx(25.0)
    assert body["stale"] is False and body["over_removed"] == []


def test_relock_after_its_chapter_was_dropped(client):
    _write(_raw())
    take = _post_take(client, 200.0)
    _write(_drop_p02(_raw()), b"v2 re-joined")
    assert client.get(BASE).json()["over_removed"] == [take["id"]]
    body = client.post(f"{BASE}/relock", json={"shift_s": 3.0}).json()
    assert body["session"]["takes"][0]["start_s"] == pytest.approx(200.0)
    assert body["over_removed"] == [take["id"]]
    assert body["stale"] is False
    # moving the take re-anchors it and clears the flag
    body = client.patch(f"{BASE}/takes/{take['id']}", json={"start_s": 25.0}).json()
    assert body["over_removed"] == []
    assert body["session"]["takes"][0]["anchor"]["chapter_id"] == "r1:early@50.0"


def test_relock_split_chapter_follows_the_piece(client):
    _write(_raw())
    take = _post_take(client, 210.0)
    _write(_split_p02(_raw()), b"v2 re-joined")
    body = client.post(f"{BASE}/relock").json()
    t = body["session"]["takes"][0]
    assert t["start_s"] == pytest.approx(207.0)
    assert t["anchor"]["chapter_id"] == "r1:fight@315.0"  # re-anchored on the new map
    assert body["over_removed"] == [] and t["id"] == take["id"]


def test_relock_without_anchors_uses_the_uniform_shift(client):
    video = _write({**_raw(), "schema_version": 2})
    _seed_session([25.0], targets.fingerprint(video))
    _write({**_raw(), "schema_version": 2}, b"v2 re-joined")
    body = client.post(f"{BASE}/relock", json={"shift_s": 3.0}).json()
    assert body["session"]["takes"][0]["start_s"] == pytest.approx(28.0)
    assert body["session"]["takes"][0]["anchor"] is None
    assert body["over_removed"] == []


def test_anchorless_take_on_a_v3_map_takes_the_uniform_shift(client):
    _write(_raw())
    anchored = _post_take(client, 200.0)
    loose = _post_take(client, 420.5)  # past the last chapter: no anchor
    assert loose["anchor"] is None
    _write(_longer_early(_raw()), b"v2 re-joined")
    body = client.post(f"{BASE}/relock", json={"shift_s": 1.5}).json()
    starts = {t["id"]: t["start_s"] for t in body["session"]["takes"]}
    assert starts[anchored["id"]] == pytest.approx(205.0)
    assert starts[loose["id"]] == pytest.approx(422.0)
