"""Stage sync (spec-every-stage-travels T1): `video-push` / `video-pull`, the
stage ledger in the data repo and the allowlist of what may travel."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.fake_s3 import MemRepo, MemS3

from ai_video_editor.config import settings
from ai_video_editor.story import stages
from ai_video_editor.story.join_map import JoinGame, JoinMap, JoinOptions

STEM = "joined_2026-11-26_xayah-kaisa"
R1 = "2026-11-26_0050_xayah_5-0-2"
R2 = "2026-11-26_0120_kaisa_7-1-3"


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")
    return path


def _game(root: Path, rnd: str) -> JoinGame:
    return JoinGame(
        round=rnd,
        label=rnd,
        video_start_s=0,
        story_start_s=0,
        video_end_s=1,
        story_json=str(root / "story" / rnd / "story.json"),
        digest_json=None,
        chapters=[],
    )


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    monkeypatch.setattr(settings, "workspace_dir", root)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "storage_max_total_gb", 100.0)
    story = root / "story"
    for rnd in (R1, R2):
        _write(story / rnd / "story.mp4", f"render {rnd}".encode())
        _write(story / rnd / "story.json", '{"asset_id": "a1"}')
        _write(story / rnd / "vlm_notes.json", "prose")  # never travels
    jm = JoinMap(
        schema_version=3,
        video=str(story / f"{STEM}.mp4"),
        title="T",
        duration_s=10.0,
        games=[_game(root, R1), _game(root, R2)],
        options=JoinOptions(sfx="narration"),
    )
    _write(story / f"{STEM}.join.json", jm.model_dump_json(indent=2))
    _write(story / f"{STEM}.mp4", b"joined")
    parts = story / "_joined" / STEM
    _write(parts / "hook_1.mp4", b"hook1")
    _write(parts / "outro.mp4", b"outro")
    nar = parts / "narration"
    _write(nar / "session.json", json.dumps({"takes": [{"id": "t1", "media": "t1.webm"}]}))
    _write(nar / "takes" / "t1.webm", b"take one")
    _write(nar / "takes" / "gone.webm", b"deleted take, still on disk")
    _write(nar / "transcript.json", "[]")
    _write(nar / "narrated.mp4", b"narrated")
    _write(nar / "stems" / "voice.m4a", b"voice")
    _write(nar / "stems" / "game.m4a", b"game")
    _write(nar / "stems" / "cues.json", '{"cues": []}')
    _write(nar / "cues.json", "[]")  # owner cue markers: travel with the session
    _write(nar / "cache" / "strip.jpg", b"cache")
    _write(nar / "narrated_polished.mp4", b"one-off")
    # forbidden everywhere
    _write(root / "mic" / "a1.json", "in-game mic transcript")
    _write(root / "music" / "owner_recs" / "song.mp3", b"owner music")
    _write(root / "riot" / "a1" / "match.json", "{}")
    _write(root / ".env", "KEY=1")
    return root


def _push(ws, s3=None, repo=None, **kw):
    out: list[str] = []
    s3 = s3 if s3 is not None else MemS3()
    repo = repo or MemRepo()
    kw.setdefault("hostname", "PC")
    rc = stages.push(
        STEM, s3=s3, repo=repo, out=out.append, now=lambda: "2026-12-03T10:00:00Z", **kw
    )
    return rc, out, s3, repo


def _pull(s3, repo=None, **kw):
    out: list[str] = []
    rc = stages.pull(
        STEM, s3=s3, repo=repo or MemRepo(), out=out.append, story_pull=lambda stem: None, **kw
    )
    return rc, out


def _ledger(ws) -> dict:
    return json.loads(stages.ledger_path(settings.data_dir, STEM).read_text(encoding="utf-8"))


# --- layout and allowlist ------------------------------------------------


def test_stage_names_for_a_joined_stem(ws):
    assert stages.stage_names(ws, STEM) == [
        f"rounds/{R1}",
        f"rounds/{R2}",
        "joined",
        "narration",
        "polished",
    ]


def test_stage_names_for_a_round(ws):
    assert stages.stage_names(ws, R1) == [f"rounds/{R1}", "narration", "polished"]


def test_local_files_only_lists_the_allowlist(ws):
    nar = stages.local_files(ws, STEM, "narration")
    assert sorted(nar) == [
        "cues.json",
        "narrated.mp4",
        "session.json",
        "stems/cues.json",
        "stems/game.m4a",
        "stems/voice.m4a",
        "takes/t1.webm",
        "transcript.json",
    ]
    assert sorted(stages.local_files(ws, STEM, "joined")) == [
        "hook_1.mp4",
        "joined.mp4",
        "outro.mp4",
    ]
    assert sorted(stages.local_files(ws, STEM, f"rounds/{R1}")) == ["story.mp4"]


@pytest.mark.parametrize(
    "stage,name",
    [
        ("narration", "../story.json"),
        ("narration", "takes/../../x.webm"),
        ("narration", "takes/a b.webm"),
        ("narration", "takes/x.exe"),
        ("narration", "cache/strip.jpg"),
        ("narration", "narrated_polished.mp4"),
        ("joined", "hook_x.mp4"),
        ("rounds/../../etc", "story.mp4"),
        ("rounds/" + R1, "story.json"),  # the data repo carries it, ids swapped
        ("bogus", "a.mp4"),
    ],
)
def test_local_path_refuses_anything_off_the_allowlist(ws, stage, name):
    with pytest.raises(ValueError):
        stages.local_path(ws, STEM, stage, name)


def test_dry_run_never_lists_a_forbidden_file_and_touches_nothing(ws):
    rc, out, s3, repo = _push(ws, dry_run=True)
    assert rc == 0
    text = "\n".join(out)
    for bad in (
        "mic",
        "owner_recs",
        "match.json",
        ".env",
        "vlm_notes",
        "cache",
        "narrated_polished",
        "gone.webm",
        "story.json",
    ):
        assert bad not in text
    assert f"upload videos/{STEM}/narration/narrated.mp4" in text
    assert s3.uploads == [] and s3.buckets == set()
    assert not any(isinstance(c, tuple) for c in repo.calls)


# --- push ---------------------------------------------------------------


def test_push_uploads_every_stage_and_writes_the_ledger(ws):
    rc, out, s3, repo = _push(ws)
    assert rc == 0, out
    keys = s3.keys("videos")
    assert f"{STEM}/rounds/{R1}/story.mp4" in keys
    assert f"{STEM}/joined/joined.mp4" in keys
    assert f"{STEM}/narration/takes/t1.webm" in keys
    assert f"{STEM}/narration/stems/voice.m4a" in keys
    led = _ledger(ws)
    nar = led["stages"]["narration"]
    assert nar["machine"] == "PC" and nar["built_at"] == "2026-12-03T10:00:00Z"
    entry = nar["files"]["narrated.mp4"]
    assert entry["key"] == f"{STEM}/narration/narrated.mp4"
    assert entry["bytes"] == len(b"narrated")
    assert entry["sha256"] == stages.sha256_of(
        ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4"
    )
    assert nar["drive_id"] is None
    # the sha rides on the object too
    assert s3.meta[("videos", entry["key"])]["sha256"] == entry["sha256"]
    assert repo.paths == [stages.ledger_path(settings.data_dir, STEM)]
    assert repo.calls[:2] == ["clean", "pull"]


def test_push_again_uploads_nothing_and_keeps_built_at(ws):
    _, _, s3, _ = _push(ws)
    n = len(s3.uploads)
    rc, out, _, _ = _push(ws, s3=s3)
    assert rc == 0
    assert len(s3.uploads) == n
    assert any("unchanged" in line for line in out)


def test_push_one_stage(ws):
    rc, _, s3, _ = _push(ws, stages=["narration"])
    assert rc == 0
    assert all(k.startswith(f"{STEM}/narration/") for k in s3.keys("videos"))
    assert list(_ledger(ws)["stages"]) == ["narration"]


def test_push_changed_file_replaces_it_in_place(ws):
    _, _, s3, _ = _push(ws, stages=["narration"])
    (ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4").write_bytes(b"re-export")
    _push(ws, s3=s3, stages=["narration"])
    assert s3.data[("videos", f"{STEM}/narration/narrated.mp4")] == b"re-export"


def test_push_prunes_a_file_the_builder_removed(ws):
    nar = ws / "story" / "_joined" / STEM / "narration"
    _write(
        nar / "session.json", json.dumps({"takes": [{"media": "t1.webm"}, {"media": "t0.webm"}]})
    )
    _write(nar / "takes" / "t0.webm", b"take zero")
    _, _, s3, _ = _push(ws, stages=["narration"])
    _write(nar / "session.json", json.dumps({"takes": [{"media": "t1.webm"}]}))
    rc, _out, _, _ = _push(ws, s3=s3, stages=["narration"])
    assert rc == 0
    assert ("videos", f"{STEM}/narration/takes/t0.webm") in s3.deletes
    assert "takes/t0.webm" not in _ledger(ws)["stages"]["narration"]["files"]


def test_push_from_another_machine_missing_files_refuses_without_prune(ws):
    _, _, s3, _ = _push(ws, stages=["narration"])
    (ws / "story" / "_joined" / STEM / "narration" / "stems" / "voice.m4a").unlink()
    rc, out, _, _ = _push(ws, s3=s3, stages=["narration"], hostname="LAPTOP")
    assert rc == 1
    assert "stems/voice.m4a" in "\n".join(out)
    assert s3.deletes == []
    rc, _, _, _ = _push(ws, s3=s3, stages=["narration"], hostname="LAPTOP", prune=True)
    assert rc == 0
    assert ("videos", f"{STEM}/narration/stems/voice.m4a") in s3.deletes


def test_push_over_budget_refuses(ws, monkeypatch):
    monkeypatch.setattr(settings, "storage_max_total_gb", 1e-9)
    rc, out, s3, _repo = _push(ws)
    assert rc == 1
    assert "budget" in "\n".join(out)
    assert s3.uploads == []


def test_push_refuses_an_unknown_stage(ws):
    rc, out, *_ = _push(ws, stages=["finished"])
    assert rc == 1
    assert "finished" in out[-1]


# --- pull ---------------------------------------------------------------


def test_round_trip_push_delete_pull_same_bytes(ws):
    _, _, s3, _ = _push(ws)
    nar = ws / "story" / "_joined" / STEM / "narration"
    before = {p: p.read_bytes() for p in (nar / "narrated.mp4", nar / "takes" / "t1.webm")}
    for p in before:
        p.unlink()
    (ws / "story" / R1 / "story.mp4").unlink()
    rc, out = _pull(s3)
    assert rc == 0, out
    for p, b in before.items():
        assert p.read_bytes() == b
    assert (ws / "story" / R1 / "story.mp4").read_bytes() == f"render {R1}".encode()
    assert not list(nar.rglob("*.part"))


def test_pull_skips_what_is_already_here(ws):
    _, _, s3, _ = _push(ws)
    rc, _out = _pull(s3)
    assert rc == 0
    assert s3.downloads == []


def test_pull_keeps_a_local_file_that_differs_unless_replace(ws):
    _, _, s3, _ = _push(ws)
    local = ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4"
    local.write_bytes(b"newer here")
    rc, out = _pull(s3)
    assert rc == 0
    assert local.read_bytes() == b"newer here"
    assert any("kept" in line and "narrated.mp4" in line for line in out)
    rc, _ = _pull(s3, replace=True)
    assert local.read_bytes() == b"narrated"


def test_pull_refuses_a_tampered_ledger_name(ws):
    _, _, s3, _ = _push(ws, stages=["narration"])
    path = stages.ledger_path(settings.data_dir, STEM)
    led = json.loads(path.read_text(encoding="utf-8"))
    led["stages"]["narration"]["files"]["../../../evil.txt"] = {
        "key": "x",
        "bytes": 1,
        "sha256": "0",
    }
    path.write_text(json.dumps(led), encoding="utf-8")
    rc, _out = _pull(s3)
    assert rc == 1
    assert not (ws.parent / "evil.txt").exists()


def test_pull_checks_the_sha(ws):
    _, _, s3, _ = _push(ws, stages=["narration"])
    s3.data[("videos", f"{STEM}/narration/narrated.mp4")] = b"corrupted"
    (ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4").unlink()
    rc, out = _pull(s3)
    assert rc == 1
    assert "sha256" in "\n".join(out)
    assert not (ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4").exists()


def test_pull_without_a_ledger_says_so(ws):
    rc, out = _pull(MemS3())
    assert rc == 1
    assert "video-push" in out[-1]


def test_pull_runs_story_pull_first(ws):
    _, _, s3, _ = _push(ws, stages=["narration"])
    seen = []
    out: list[str] = []
    stages.pull(STEM, s3=s3, repo=MemRepo(), out=out.append, story_pull=seen.append)
    assert seen == [STEM]


# --- auto-publish ---------------------------------------------------------


def test_auto_publish_off_does_nothing(ws, monkeypatch):
    monkeypatch.setattr(settings, "video_auto_publish", False)
    called = []
    msg = stages.auto_publish(STEM, ["narration"], push_fn=lambda *a, **k: called.append(1))
    assert called == [] and "off" in msg


def test_auto_publish_never_raises(ws, monkeypatch):
    monkeypatch.setattr(settings, "video_auto_publish", True)

    def boom(*a, **k):
        raise RuntimeError("no network")

    msg = stages.auto_publish(STEM, ["narration"], push_fn=boom)
    assert "no network" in msg


def test_auto_publish_passes_the_stages(ws, monkeypatch):
    monkeypatch.setattr(settings, "video_auto_publish", True)
    seen = {}

    def fake(stem, *, stages, out):
        seen.update(stem=stem, stages=stages)
        out("pushed")
        return 0

    msg = stages.auto_publish(STEM, ["joined"], push_fn=fake)
    assert seen == {"stem": STEM, "stages": ["joined"]}
    assert "pushed" in msg


def test_scripts_registered():
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'video-push = "ai_video_editor.story.stages:main_push"' in text
    assert 'video-pull = "ai_video_editor.story.stages:main_pull"' in text


def test_push_polished_alone_needs_no_join_map(ws):
    (ws / "story" / f"{STEM}.join.json").unlink()
    nar = ws / "story" / "_joined" / STEM / "narration"
    _write(nar / "polished.mp4", b"polished")
    _write(nar / "ops.json", '{"stem": "x", "ops": []}')
    rc, out, s3, _ = _push(ws, stages=["polished"])
    assert rc == 0, out
    assert s3.keys("videos") == [f"{STEM}/polished/ops.json", f"{STEM}/polished/polished.mp4"]


def test_publish_join_pushes_rounds_and_joined(ws, monkeypatch):
    monkeypatch.setattr(settings, "video_auto_publish", True)
    seen = {}

    def fake(stem, *, stages, out):
        seen["stages"] = stages
        return 0

    stages.publish_join(STEM, push_fn=fake)
    assert seen["stages"] == [f"rounds/{R1}", f"rounds/{R2}", "joined"]
    assert "not a joined" in stages.publish_join(R1, push_fn=fake)


def test_publish_polish_pushes_polished(ws, monkeypatch):
    monkeypatch.setattr(settings, "video_auto_publish", True)
    seen = {}
    stages.publish_polish(STEM, push_fn=lambda stem, *, stages, out: seen.update(s=stages) or 0)
    assert seen == {"s": ["polished"]}
