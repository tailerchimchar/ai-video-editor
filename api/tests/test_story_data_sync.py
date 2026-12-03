"""story/data_sync.py: allowlist, asset-id mapping, copy plans, git wrapper."""

from __future__ import annotations

import fnmatch
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from ai_video_editor import config
from ai_video_editor.config import settings
from ai_video_editor.database import _SCHEMA
from ai_video_editor.story import data_sync as ds
from ai_video_editor.story.join_map import JoinGame, JoinMap

R1 = "2026-11-26_0033_xayah_5-0-2"
STEM = "joined_2026-11-26_xayah"
S = "LoL_11-26-2026_0-50-1-483"
PATH = rf"C:\Users\x\Videos\Overwolf\Outplayed\League of Legends\{S}\{S}.mp4"


def _assets_ddl() -> str:
    """Only the assets table: the full schema needs the sqlite-vec extension."""
    start = _SCHEMA.index("CREATE TABLE IF NOT EXISTS assets")
    end = _SCHEMA.index(");", start) + 2
    return _SCHEMA[start:end]


def _insert_asset(asset_id: str, path: str) -> None:
    conn = sqlite3.connect(settings.database_path)
    conn.execute(
        "INSERT INTO assets (id, filename, path, created_at, indexed_at) VALUES (?,?,?,?,?)",
        (asset_id, Path(path.replace("\\", "/")).name, path, "t", "t"),
    )
    conn.commit()
    conn.close()


def _delete_assets() -> None:
    conn = sqlite3.connect(settings.database_path)
    conn.execute("DELETE FROM assets")
    conn.commit()
    conn.close()


def _write(path: Path, text: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setattr(settings, "workspace_dir", root)
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(_assets_ddl())
    conn.commit()
    conn.close()
    monkeypatch.setattr(settings, "database_path", db)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    _insert_asset("a1", PATH)

    sd = root / "story" / R1
    _write(
        sd / "story.json",
        json.dumps(
            {"asset_id": "a1", "chapters": [{"play_id": "p1", "title": "t"}], "total_s": 10.0}
        ),
    )
    _write(sd / "requests.json", "{}")
    _write(sd / "story.mp4", b"\x00\x01")
    _write(sd / "parts" / "x.mp4", b"\x00")
    _write(sd / "critique.md", "c")
    for name in ("transcript.json", "paraphrase-debug.json", "gaming-expert.json"):
        _write(root / "panel" / R1 / name, "{}")
    _write(root / "panel" / R1 / "digest.json", '{"clips": [{"voice": "calm"}]}')
    _write(
        root / "highlights" / "League of Legends" / "sess" / "index.json",
        json.dumps(
            {
                "source_recording": f"{S}.mp4",
                "clips": [
                    {
                        "file": "01_kill_1m05s.mp4",
                        "event": "kill",
                        "start_seconds": 60.0,
                        "end_seconds": 75.0,
                        "hype_score": 7,
                        "reason": "prose",
                        "ok": True,
                    }
                ],
            }
        ),
    )
    _write(root / "highlights" / "League of Legends" / "sess" / "01_kill_1m05s.mp4", b"\x00")
    _write(
        root / "month_pool" / "2026-11" / "index.json",
        json.dumps(
            [
                {
                    "asset_id": "a1",
                    "play_id": "p1",
                    "type": "teamfight",
                    "rank": 1,
                    "file": "a1_p1.mp4",
                }
            ]
        ),
    )
    _write(root / "month_pool" / "2026-11" / "a1_p1.mp4", b"\x00")
    nar = root / "story" / "_joined" / STEM / "narration"
    _write(nar / "session.json", '{"takes": [{"media": "t1.webm"}]}')
    _write(nar / "takes" / "t1.webm", b"\x00")
    _write(nar / "narrated.mp4", b"\x00")
    _write(root / "plays" / "a1.json", "[]")
    _write(root / "plays" / "a1.prose.json", "[]")
    _write(root / "mic" / "a1.json", "[]")
    for name in ("timeline.json", "early_confirm.json"):
        _write(root / "riot" / "a1" / name, "{}")
    _write(
        root / "riot" / "a1" / "match.json",
        json.dumps(
            {
                "metadata": {"matchId": "NA1_1"},
                "info": {
                    "gameDuration": 913,
                    "participants": [
                        {"puuid": "PUUID", "championName": "Kaisa", "kills": 7, "win": True},
                        {"puuid": "OTHER", "championName": "Garen", "kills": 2, "win": False},
                    ],
                },
            }
        ),
    )
    _write(
        root / "riot" / "a1" / "meta.json",
        json.dumps(
            {
                "match_id": "NA1_1",
                "confidence": "high",
                "offset_s": -10.9,
                "offset_source": "audio",
                "owner_puuid": "PUUID",
                "riot_id": "Owner#NA1",
            }
        ),
    )

    jm = JoinMap(
        schema_version=2,
        video=f"C:\\laptop\\ws\\story\\{STEM}.mp4",
        title="T",
        duration_s=1,
        games=[
            JoinGame(
                round=R1,
                label="X",
                video_start_s=0,
                story_start_s=0,
                video_end_s=1,
                story_json=f"C:\\laptop\\ws\\story\\{R1}\\story.json",
                digest_json=f"C:\\laptop\\ws\\panel\\{R1}\\old_digest.json",
                chapters=[],
            )
        ],
    )
    _write(root / "story" / f"{STEM}.join.json", jm.model_dump_json(indent=2))
    _write(root / "story" / f"{STEM}.chapters.txt", "0:00 X")
    _write(root / "story" / f"{STEM}.edits.json", "{}")
    return root


def test_recording_stem_handles_both_separators():
    assert ds.recording_stem(r"C:\a\b\LoL_11-26-2026_0-50-1-483.mp4") == S
    assert ds.recording_stem("/a/b/LoL_11-26-2026_0-50-1-483.mp4") == S


def test_push_plan_round_is_exactly_the_allowlist(ws):
    dsts = sorted(
        str(c.dst.relative_to(ds.data_dir())).replace("\\", "/") for c in ds.push_plan(R1)
    )
    assert dsts == [
        f"assets/{S}/early_confirm.json",
        f"assets/{S}/highlights.json",
        f"assets/{S}/match.json",
        f"assets/{S}/mic.json",
        f"assets/{S}/offset.json",
        f"assets/{S}/plays.json",
        "pool/2026-11.json",
        f"rounds/{R1}/digest.json",
        f"rounds/{R1}/requests.json",
        f"rounds/{R1}/story.json",
    ]
    pats = [
        a.replace("<round>", "*").replace("<stem>", "*").replace("<month>", "*")
        for a in ds.ALLOWLIST
    ]
    assert all(any(fnmatch.fnmatch(d, p) for p in pats) for d in dsts)
    story = next(c for c in ds.push_plan(R1) if c.dst.name == "story.json")
    assert json.loads(story.text)["asset_id"] == S  # no uuid in the repo
    plain = next(c for c in ds.push_plan(R1) if c.dst.name == "mic.json")
    assert plain.text is None


def test_push_plan_offset_is_the_two_fields_only(ws):
    # The offset belongs to the recording and travels; the rest of meta.json
    # (puuid, match id, riot id) never does.
    offset = next(c for c in ds.push_plan(R1) if c.dst.name == "offset.json")
    assert json.loads(offset.text) == {"offset_s": -10.9, "offset_source": "audio"}
    (Path(settings.workspace_dir) / "riot" / "a1" / "meta.json").unlink()
    assert not any(c.dst.name == "offset.json" for c in ds.push_plan(R1))


def test_pull_plan_writes_the_repo_offset_into_this_machines_meta(ws):
    ds.apply(ds.push_plan(R1))
    meta = Path(settings.workspace_dir) / "riot" / "a1" / "meta.json"
    local = json.loads(meta.read_text())
    local["offset_s"] = -17.0  # this machine fetched under a global override
    local["offset_source"] = "manual_override"
    meta.write_text(json.dumps(local))
    plan = ds.pull_plan(R1)
    patched = next(c for c in plan if c.dst == meta)
    data = json.loads(patched.text)
    assert (data["offset_s"], data["offset_source"]) == (-10.9, "audio")
    assert data["owner_puuid"] == "PUUID" and data["match_id"] == "NA1_1"  # the rest kept
    assert data["offset_note"] == ds.OFFSET_SYNCED_NOTE
    ds.apply(plan)
    assert not any(c.dst == meta for c in ds.pull_plan(R1))  # same offset: nothing to do
    meta.unlink()  # no Riot cache here yet: nothing to patch (the fetch comes first)
    assert not any(c.dst == meta for c in ds.pull_plan(R1))


def test_push_plan_joined_adds_the_three_joined_files(ws):
    dsts = {str(c.dst.relative_to(ds.data_dir())).replace("\\", "/") for c in ds.push_plan(STEM)}
    assert {
        f"joined/{STEM}.join.json",
        f"joined/{STEM}.chapters.txt",
        f"joined/{STEM}.edits.json",
    } <= dsts
    assert not any(
        "panel" in d or "prose" in d or "mp4" in d or "critique" in d or "timeline" in d
        for d in dsts
    )


def test_push_plan_catalog_contents(ws):
    plan = {c.dst.name: c for c in ds.push_plan(R1)}
    match = json.loads(plan["match.json"].text)
    assert match["recorded_at"] == "2026-11-26T00:50:01" and "owner_puuid" not in match
    assert json.loads(plan["highlights.json"].text) == [
        {"file": "01_kill_1m05s.mp4", "event": "kill", "start_s": 60.0, "end_s": 75.0, "hype": 7}
    ]
    assert json.loads(plan["2026-11.json"].text)[0]["recording"] == S
    assert json.loads(plan["digest.json"].text) == {"clips": [{"voice": "calm"}]} or (
        "voice" not in plan["digest.json"].text
    )  # the projection: no prose fields


def test_push_plan_skips_catalog_files_it_cannot_build(ws):
    root = Path(settings.workspace_dir)
    (root / "riot" / "a1" / "match.json").unlink()
    shutil.rmtree(root / "highlights")
    shutil.rmtree(root / "month_pool")
    (root / "panel" / R1 / "digest.json").unlink()
    names = {c.dst.name for c in ds.push_plan(R1)}
    assert not names & {"match.json", "highlights.json", "2026-11.json", "digest.json"}
    assert "story.json" in names


def test_push_plan_joined_adds_session_not_takes(ws):
    dsts = {str(c.dst.relative_to(ds.data_dir())).replace("\\", "/") for c in ds.push_plan(STEM)}
    assert f"joined/{STEM}.session.json" in dsts
    assert not any("webm" in d or "narrated" in d for d in dsts)


def test_pull_session_only_when_absent_or_flag(ws):
    ds.apply(ds.push_plan(STEM))
    local = Path(settings.workspace_dir) / "story" / "_joined" / STEM / "narration" / "session.json"
    local.write_text('{"takes": [{"media": "t1.webm"}, {"media": "t2.webm"}]}')
    assert not any(c.dst == local for c in ds.pull_plan(STEM))
    assert any(c.dst == local for c in ds.pull_plan(STEM, session=True))
    local.unlink()
    assert any(c.dst == local for c in ds.pull_plan(STEM))


def test_push_plan_refuses_unknown_asset(ws):
    (Path(settings.workspace_dir) / "story" / R1 / "story.json").write_text('{"asset_id": "zz"}')
    with pytest.raises(ds.SyncError, match="asset zz is not in this machine's library"):
        ds.push_plan(R1)


def test_push_plan_refuses_missing_story_json(ws):
    (Path(settings.workspace_dir) / "story" / R1 / "story.json").unlink()
    with pytest.raises(ds.SyncError, match=f"no story.json for round {R1}"):
        ds.push_plan(R1)


def test_pull_plan_rewrites_asset_id_and_targets(ws):
    ds.apply(ds.push_plan(STEM))  # seed the repo from this workspace
    f = ds.data_dir() / "rounds" / R1 / "story.json"
    f.write_text(f.read_text().replace('"total_s": 10.0', '"total_s": 11.0'))  # a changed plan
    shutil.rmtree(Path(settings.workspace_dir) / "plays")  # the other machine has none yet
    shutil.rmtree(Path(settings.workspace_dir) / "riot")
    plan = ds.pull_plan(STEM)
    story = next(
        c for c in plan if c.dst == Path(settings.workspace_dir) / "story" / R1 / "story.json"
    )
    assert json.loads(story.text)["asset_id"] == "a1"
    assert Path(settings.workspace_dir) / "plays" / "a1.json" in {c.dst for c in plan}
    assert Path(settings.workspace_dir) / "riot" / "a1" / "early_confirm.json" in {
        c.dst for c in plan
    }


def test_pull_rewrites_map_paths(ws):
    ds.apply(ds.push_plan(STEM))
    m = next(c for c in ds.pull_plan(STEM) if c.dst.name == f"{STEM}.join.json")
    jm = JoinMap.model_validate_json(m.text)
    assert Path(jm.video) == Path(settings.workspace_dir) / "story" / f"{STEM}.mp4"
    assert (
        Path(jm.games[0].story_json) == Path(settings.workspace_dir) / "story" / R1 / "story.json"
    )
    digest = Path(settings.workspace_dir) / "panel" / R1 / "digest.json"
    assert Path(jm.games[0].digest_json) == digest


def test_pull_plan_two_matches_refuses(ws):  # a Recently Deleted copy of the same recording
    _insert_asset("a2", rf"C:\x\Recently Deleted\{S}.mp4")
    ds.apply(ds.push_plan(R1))
    with pytest.raises(ds.SyncError, match="matches 2 assets"):
        ds.pull_plan(R1)


def test_pull_plan_no_match_refuses_with_hint(ws):
    ds.apply(ds.push_plan(R1))
    _delete_assets()
    with pytest.raises(
        ds.SyncError, match="scan the Outplayed folder or pull the VOD from Supabase"
    ):
        ds.pull_plan(R1)


def test_pull_plan_missing_round_refuses(ws):
    with pytest.raises(ds.SyncError, match="round nope is not in the data repo"):
        ds.pull_plan("nope")


def test_apply_writes_text_and_copies_bytes(tmp_path):
    src = tmp_path / "a.bin"
    src.write_bytes(b"xyz")
    ds.apply(
        [ds.Copy(src, tmp_path / "d1" / "a.bin"), ds.Copy(src, tmp_path / "d2" / "t.json", "{}")]
    )
    assert (tmp_path / "d1" / "a.bin").read_bytes() == b"xyz"
    assert (tmp_path / "d2" / "t.json").read_text() == "{}"


def test_data_dir_default_is_beside_the_repo(monkeypatch):
    monkeypatch.setattr(settings, "data_dir", None)
    assert (
        ds.data_dir() == Path(config.__file__).resolve().parents[3].parent / "ai-video-editor-data"
    )


def test_repo_commit_push_returns_hash_and_adds_only_given_paths(tmp_path):
    calls = []

    def run(argv, **kw):
        calls.append(argv[3:])
        return subprocess.CompletedProcess(argv, 0, stdout="abc1234\n", stderr="")

    h = ds.DataRepo(tmp_path, run=run).commit_push(
        [tmp_path / "rounds" / "r" / "story.json"], "push r from PC"
    )
    assert h == "abc1234"
    assert ["add", "-A", "--", "rounds/r/story.json"] in calls
    assert ["commit", "-m", "push r from PC"] in calls
    assert ["push"] in calls


def test_repo_commit_push_nothing_to_commit_returns_none(tmp_path):
    def run(argv, **kw):
        if argv[3] == "commit":
            return subprocess.CompletedProcess(
                argv, 1, stdout="nothing to commit, working tree clean\n", stderr=""
            )
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    assert ds.DataRepo(tmp_path, run=run).commit_push([], "m") is None


def test_repo_pull_ff_failure_shows_git_stderr(tmp_path):
    def run(argv, **kw):
        return subprocess.CompletedProcess(
            argv, 1, stdout="", stderr="fatal: Not possible to fast-forward"
        )

    with pytest.raises(ds.SyncError, match="git pull: fatal: Not possible to fast-forward"):
        ds.DataRepo(tmp_path, run=run).pull_ff()


def test_repo_not_a_git_repo_shows_git_stderr(tmp_path):
    def run(argv, **kw):
        return subprocess.CompletedProcess(
            argv, 128, stdout="", stderr="fatal: not a git repository"
        )

    with pytest.raises(ds.SyncError, match="fatal: not a git repository"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


class FakeRepo:
    behind_n = 0
    nothing = False

    def __init__(self, root, **kw):
        self.calls = []
        self.paths = []

    def fetch(self):
        self.calls.append("fetch")

    def behind(self):
        return self.behind_n

    def ensure_clean(self):
        self.calls.append("clean")

    def pull_ff(self):
        self.calls.append("pull")

    def commit_push(self, paths, message):
        self.calls.append(("commit", message))
        self.paths = list(paths)
        return None if self.nothing else "abc1234"


def test_dry_run_runs_no_git_writes(ws):
    out, repo = [], FakeRepo(None)
    rc = ds.main_push([R1, "--dry-run"], repo_factory=lambda root: repo, out=out.append)
    assert rc == 0 and repo.calls == ["clean", "fetch"]
    assert any(f"rounds/{R1}/story.json" in line and " B" in line for line in out)
    assert not (ds.data_dir() / "rounds").exists()


def test_push_pulls_applies_commits_with_hostname(ws, monkeypatch):
    monkeypatch.setattr(ds.socket, "gethostname", lambda: "TailerJ")
    out, repo = [], FakeRepo(None)
    assert ds.main_push([STEM], repo_factory=lambda root: repo, out=out.append) == 0
    assert repo.calls[:2] == ["clean", "pull"]
    assert repo.calls[2] == ("commit", f"push {STEM} from TailerJ")
    assert (ds.data_dir() / "joined" / f"{STEM}.join.json").is_file()
    assert out[-1] == "pushed abc1234"
    data = ds.data_dir()
    rels = {p.relative_to(data).as_posix() for p in repo.paths}
    assert f"rounds/{R1}/story.json" in rels and f"joined/{STEM}.join.json" in rels
    assert f"assets/{S}/plays.json" in rels
    assert all(r.split("/")[0] in ("rounds", "assets", "joined", "pool") for r in rels)


def test_pull_writes_workspace_and_lists_files(ws):
    ds.apply(ds.push_plan(STEM))
    shutil.rmtree(Path(settings.workspace_dir) / "plays")
    out, repo = [], FakeRepo(None)
    assert ds.main_pull([STEM], repo_factory=lambda root: repo, out=out.append) == 0
    assert repo.calls == ["clean", "pull"]
    assert (Path(settings.workspace_dir) / "plays" / "a1.json").is_file()
    assert any("plays/a1.json" in line for line in out)


def test_refusal_prints_one_line_and_exits_1(ws):
    out = []
    rc = ds.main_pull(["nope"], repo_factory=lambda root: FakeRepo(None), out=out.append)
    assert rc == 1
    assert out == ["round nope is not in the data repo"]


def test_scripts_registered():
    text = Path(__file__).parents[1].joinpath("pyproject.toml").read_text()
    assert 'story-push = "ai_video_editor.story.data_sync:main_push"' in text
    assert 'story-pull = "ai_video_editor.story.data_sync:main_pull"' in text


def test_pull_plans_after_the_fast_forward(ws):
    ds.apply(ds.push_plan(R1))
    shutil.rmtree(ds.data_dir() / "rounds")  # stale checkout: the round is not there yet
    fetched = ds.data_dir()

    class PullBringsRound(FakeRepo):
        def pull_ff(self):
            super().pull_ff()
            _write(
                fetched / "rounds" / R1 / "story.json",
                json.dumps({"asset_id": S, "chapters": [], "total_s": 10.0}),
            )

    shutil.rmtree(Path(settings.workspace_dir) / "story" / R1)
    out, repo = [], PullBringsRound(None)
    assert ds.main_pull([R1], repo_factory=lambda root: repo, out=out.append) == 0
    assert repo.calls == ["clean", "pull"]
    assert (Path(settings.workspace_dir) / "story" / R1 / "story.json").is_file()


# ---- fix wave -------------------------------------------------------------


def _git_run(table, calls=None):
    """Fake git: table maps the argv after `-C <root>` (as a tuple) to (rc, stdout, stderr)."""

    def run(argv, **kw):
        if calls is not None:
            calls.append(tuple(argv[3:]))
        rc, out, err = table.get(tuple(argv[3:]), (0, "", ""))
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=err)

    return run


HEAD = ("rev-parse", "--abbrev-ref", "HEAD")
UP = ("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")


def test_ensure_clean_refuses_dirty_tree(tmp_path):
    run = _git_run({("status", "--porcelain"): (0, " M x\n", "")})
    with pytest.raises(ds.SyncError, match="not clean"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_ensure_clean_unborn_head(tmp_path):
    err = "fatal: ambiguous argument 'HEAD': unknown revision"
    run = _git_run({HEAD: (128, "HEAD\n", err)})
    with pytest.raises(
        ds.SyncError, match=r"empty data repo at .*: commit a README and push it first"
    ):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_ensure_clean_detached_head(tmp_path):
    run = _git_run({HEAD: (0, "HEAD\n", "")})
    with pytest.raises(ds.SyncError, match="is not on a branch: check out main"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_ensure_clean_no_upstream(tmp_path):
    run = _git_run({HEAD: (0, "main\n", ""), UP: (128, "", "fatal: no upstream configured")})
    with pytest.raises(
        ds.SyncError, match="branch main has no upstream: run git push -u origin main"
    ):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_ensure_clean_wrong_branch(tmp_path):
    run = _git_run({HEAD: (0, "feature\n", ""), UP: (0, "origin/main\n", "")})
    with pytest.raises(ds.SyncError, match="is on feature, not main"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_ensure_clean_accepts_branch_with_upstream_and_never_calls_symbolic_ref(tmp_path):
    calls = []
    run = _git_run({HEAD: (0, "main\n", ""), UP: (0, "origin/main\n", "")}, calls)
    ds.DataRepo(tmp_path, run=run).ensure_clean()
    assert not any(c[0] == "symbolic-ref" for c in calls)


def test_git_error_reports_only_the_first_stderr_line(tmp_path):
    run = _git_run({("pull", "--ff-only"): (1, "", "fatal: first\nhint: second\nhint: third")})
    with pytest.raises(ds.SyncError) as e:
        ds.DataRepo(tmp_path, run=run).pull_ff()
    assert str(e.value) == "git pull: fatal: first"


def test_fetch_and_behind_argv(tmp_path):
    calls = []
    run = _git_run({("rev-list", "--count", "HEAD..@{u}"): (0, "3\n", "")}, calls)
    repo = ds.DataRepo(tmp_path, run=run)
    repo.fetch()
    assert repo.behind() == 3
    assert ("fetch", "--quiet") in calls


def test_commit_push_stages_deletions_with_add_dash_a(tmp_path):
    calls = []
    ds.DataRepo(tmp_path, run=_git_run({}, calls)).commit_push(
        [tmp_path / "joined" / "j.edits.json"], "m"
    )
    assert ("add", "-A", "--", "joined/j.edits.json") in calls


# F2 (a) stale marker and skip-identical


def test_pull_unchanged_plans_nothing_and_no_marker(ws):
    ds.apply(ds.push_plan(STEM))
    ds.apply(ds.pull_plan(STEM))  # the first pull only rewrites the laptop paths in the map
    assert ds.pull_plan(STEM) == []


def test_pull_changed_requests_plans_the_stale_marker(ws):
    ds.apply(ds.push_plan(STEM))
    (ds.data_dir() / "rounds" / R1 / "requests.json").write_text('{"requests": []}')
    plan = ds.pull_plan(STEM)
    dsts = {c.dst for c in plan}
    marker = Path(settings.workspace_dir) / "story" / R1 / "story.stale"
    assert marker in dsts
    assert Path(settings.workspace_dir) / "story" / R1 / "story.json" not in dsts  # identical
    ds.apply(plan)
    assert marker.is_file()


def test_pull_changed_story_json_plans_the_stale_marker(ws):
    ds.apply(ds.push_plan(R1))
    f = ds.data_dir() / "rounds" / R1 / "story.json"
    data = json.loads(f.read_text())
    data["total_s"] = 99.0
    f.write_text(json.dumps(data))
    marker = Path(settings.workspace_dir) / "story" / R1 / "story.stale"
    assert marker in {c.dst for c in ds.pull_plan(R1)}


def test_pull_missing_local_story_with_a_render_is_stale(ws):
    ds.apply(ds.push_plan(R1))
    (Path(settings.workspace_dir) / "story" / R1 / "story.json").unlink()
    marker = Path(settings.workspace_dir) / "story" / R1 / "story.stale"
    assert marker in {c.dst for c in ds.pull_plan(R1)}


def test_dry_run_lists_the_stale_marker(ws):
    ds.apply(ds.push_plan(R1))
    (ds.data_dir() / "rounds" / R1 / "requests.json").write_text('{"x": 1}')
    out = []
    ds.main_pull([R1, "--dry-run"], repo_factory=lambda r: FakeRepo(None), out=out.append)
    assert any(f"story/{R1}/story.stale" in line for line in out)


# F2 (b) pending edits


def test_pull_refuses_when_local_edits_differ(ws):
    ds.apply(ds.push_plan(STEM))
    (Path(settings.workspace_dir) / "story" / f"{STEM}.edits.json").write_text('{"new": 1}')
    with pytest.raises(ds.SyncError, match=f"pending hook edits on this machine for {STEM}"):
        ds.pull_plan(STEM)


def test_pull_refuses_when_local_edits_exist_and_repo_has_none(ws):
    ds.apply(ds.push_plan(STEM))
    (ds.data_dir() / "joined" / f"{STEM}.edits.json").unlink()
    with pytest.raises(ds.SyncError, match="apply or discard them first"):
        ds.pull_plan(STEM)


def test_pull_identical_edits_are_fine_and_not_copied(ws):
    ds.apply(ds.push_plan(STEM))
    assert f"{STEM}.edits.json" not in {c.dst.name for c in ds.pull_plan(STEM)}


# F2 (c) removal of an applied edits file


def test_push_removes_an_applied_edits_file_from_the_repo(ws):
    ds.apply(ds.push_plan(STEM))
    (Path(settings.workspace_dir) / "story" / f"{STEM}.edits.json").unlink()
    plan = ds.push_plan(STEM)
    rm = [c for c in plan if c.remove]
    assert [c.dst for c in rm] == [ds.data_dir() / "joined" / f"{STEM}.edits.json"]
    ds.apply(plan)
    assert not rm[0].dst.exists()


def test_dry_run_lists_a_removal(ws):
    ds.apply(ds.push_plan(STEM))
    (Path(settings.workspace_dir) / "story" / f"{STEM}.edits.json").unlink()
    out = []
    ds.main_push([STEM, "--dry-run"], repo_factory=lambda r: FakeRepo(None), out=out.append)
    assert f"joined/{STEM}.edits.json  removed" in out


# F2 (d) skip identical on push; nothing to push


def test_push_twice_second_plan_is_empty_and_prints_nothing_to_push(ws):
    ds.apply(ds.push_plan(STEM))
    assert ds.push_plan(STEM) == []
    out, repo = [], FakeRepo(None)
    repo.nothing = True
    assert ds.main_push([STEM], repo_factory=lambda r: repo, out=out.append) == 0
    assert out == ["nothing to push"]


# F3 plays-only


def test_push_refuses_a_story_not_cut_from_plays(ws):
    sd = Path(settings.workspace_dir) / "story" / R1
    (sd / "story.json").write_text(
        json.dumps({"asset_id": "a1", "chapters": [{"title": "t"}], "total_s": 1.0})
    )
    with pytest.raises(
        ds.SyncError,
        match=f"round {R1} was not cut from plays: re-render with --plays before pushing",
    ):
        ds.push_plan(R1)


# F4 dry-run fetch


def test_dry_run_fetches_does_not_pull_and_warns_when_behind(ws):
    out, repo = [], FakeRepo(None)
    repo.behind_n = 2
    ds.main_push([R1, "--dry-run"], repo_factory=lambda r: repo, out=out.append)
    assert "fetch" in repo.calls and "pull" not in repo.calls
    assert out[0] == (
        "origin is 2 commits ahead: the real run pulls them first; "
        "this listing is from the local checkout"
    )


def test_dry_run_is_quiet_when_not_behind(ws):
    out, repo = [], FakeRepo(None)
    ds.main_push([R1, "--dry-run"], repo_factory=lambda r: repo, out=out.append)
    assert not any("commits ahead" in line for line in out)


# F5 / F6 library lookups


def test_missing_library_is_a_sync_error_and_creates_no_file(ws, tmp_path, monkeypatch):
    missing = tmp_path / "nope.db"
    monkeypatch.setattr(settings, "database_path", missing)
    with pytest.raises(ds.SyncError, match=r"cannot read the library at .*nope\.db"):
        ds.asset_stem("a1")
    with pytest.raises(ds.SyncError, match="cannot read the library at"):
        ds.local_asset_id(S)
    assert not missing.exists()


def test_two_rows_one_file_gone_uses_the_existing_one(ws, tmp_path):
    real = tmp_path / "vods" / f"{S}.mp4"
    real.parent.mkdir()
    real.write_bytes(b"x")
    _insert_asset("a2", str(real))  # a1's path (C:\Users\x\...) does not exist here
    assert ds.local_asset_id(S) == "a2"


# F8


def _property_names(node, acc):
    if isinstance(node, dict):
        acc.update(node.get("properties", {}))
        for v in node.values():
            _property_names(v, acc)
    elif isinstance(node, list):
        for v in node:
            _property_names(v, acc)
    return acc


def test_join_map_carries_no_asset_ids(ws):
    text = (Path(settings.workspace_dir) / "story" / f"{STEM}.join.json").read_text()
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", text)
    assert "asset_id" not in _property_names(JoinMap.model_json_schema(), set())


# --- review fix pass (2026-12-02) -----------------------------------------


def test_push_pool_merges_with_repo_entries(ws):
    repo_pool = ds.data_dir() / "pool" / "2026-11.json"
    repo_pool.parent.mkdir(parents=True)
    repo_pool.write_text(
        json.dumps([{"recording": "OTHER", "play_id": "p9", "type": "closeout", "rank": 2}])
    )
    pool = json.loads(next(c for c in ds.push_plan(R1) if c.dst == repo_pool).text)
    assert [e["recording"] for e in pool] == ["OTHER", S]
    assert "file" not in json.dumps(pool) and "asset_id" not in json.dumps(pool)


def test_push_session_only_from_the_machine_with_takes(ws):
    nar = Path(settings.workspace_dir) / "story" / "_joined" / STEM / "narration"
    assert any(c.dst.name == f"{STEM}.session.json" for c in ds.push_plan(STEM))
    shutil.rmtree(nar / "takes")  # a pulled session on the laptop: no take media here
    assert not any(c.dst.name == f"{STEM}.session.json" for c in ds.push_plan(STEM))


def test_push_digest_is_the_projection(ws):
    (Path(settings.workspace_dir) / "panel" / R1 / "digest.json").write_text(
        json.dumps({"clips": [{"ref": "1m", "voice": "paraphrase", "critic": "prose"}]})
    )
    digest = next(c for c in ds.push_plan(R1) if c.dst.name == "digest.json")
    assert digest.text is not None and "paraphrase" not in digest.text
    assert "prose" not in digest.text and '"ref": "1m"' in digest.text


def test_push_flagged_digest_is_skipped_with_notice(ws):
    (Path(settings.workspace_dir) / "panel" / R1 / "digest.json").write_text(
        '{"clips": [{"panel": {"transcript": "hi"}}]}'
    )
    notes: list[str] = []
    names = {c.dst.name for c in ds.push_plan(R1, notes=notes)}
    assert "digest.json" not in names and "story.json" in names
    assert notes == [
        f"skipped rounds/{R1}/digest.json: may hold speech at clips[0].panel.transcript"
    ]


def test_push_notes_name_each_missing_catalog_file(ws):
    root = Path(settings.workspace_dir)
    (root / "riot" / "a1" / "match.json").unlink()
    shutil.rmtree(root / "highlights")
    (root / "panel" / R1 / "digest.json").unlink()
    notes: list[str] = []
    ds.push_plan(R1, notes=notes)
    assert notes == [
        f"skipped rounds/{R1}/digest.json: no digest",
        f"skipped assets/{S}/match.json: no Riot cache",
        f"skipped assets/{S}/highlights.json: no highlight clips",
    ]
    out, repo = [], FakeRepo(None)
    ds.main_push([R1, "--dry-run"], repo_factory=lambda root: repo, out=out.append)
    assert notes[0] in out


def test_repo_commit_push_pushes_when_ahead_with_nothing_to_commit(tmp_path):
    # review finding 6: a commit whose push failed must go out on the next run
    calls = []

    def run(argv, **kw):
        calls.append(argv[3:])
        if argv[3] == "commit":
            return subprocess.CompletedProcess(argv, 1, stdout="nothing to commit\n", stderr="")
        if argv[3] == "rev-list":
            return subprocess.CompletedProcess(argv, 0, stdout="1\n", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="abc1234\n", stderr="")

    assert ds.DataRepo(tmp_path, run=run).commit_push([], "m") == "abc1234"
    assert ["push"] in calls
