"""story/data_sync.py: allowlist, asset-id mapping, copy plans, git wrapper."""

from __future__ import annotations

import json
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
    _write(sd / "story.json", json.dumps({"asset_id": "a1", "chapters": [], "total_s": 10.0}))
    _write(sd / "requests.json", "{}")
    _write(sd / "story.mp4", b"\x00\x01")
    _write(sd / "parts" / "x.mp4", b"\x00")
    _write(sd / "critique.md", "c")
    for name in ("transcript.json", "paraphrase-debug.json", "gaming-expert.json"):
        _write(root / "panel" / R1 / name, "{}")
    _write(root / "plays" / "a1.json", "[]")
    _write(root / "plays" / "a1.prose.json", "[]")
    _write(root / "mic" / "a1.json", "[]")
    for name in ("match.json", "timeline.json", "early_confirm.json"):
        _write(root / "riot" / "a1" / name, "{}")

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
                digest_json=None,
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
        f"assets/{S}/mic.json",
        f"assets/{S}/plays.json",
        f"rounds/{R1}/requests.json",
        f"rounds/{R1}/story.json",
    ]
    story = next(c for c in ds.push_plan(R1) if c.dst.name == "story.json")
    assert json.loads(story.text)["asset_id"] == S  # no uuid in the repo
    plain = next(c for c in ds.push_plan(R1) if c.dst.name == "mic.json")
    assert plain.text is None


def test_push_plan_joined_adds_the_three_joined_files(ws):
    dsts = {str(c.dst.relative_to(ds.data_dir())).replace("\\", "/") for c in ds.push_plan(STEM)}
    assert {
        f"joined/{STEM}.join.json",
        f"joined/{STEM}.chapters.txt",
        f"joined/{STEM}.edits.json",
    } <= dsts
    assert not any(
        "panel" in d or "prose" in d or "mp4" in d or "critique" in d or "match" in d for d in dsts
    )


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


def test_repo_refuses_dirty_tree_and_wrong_branch(tmp_path):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        out = {"status": " M x\n", "rev-parse": "main\n", "symbolic-ref": "origin/main\n"}
        return subprocess.CompletedProcess(argv, 0, stdout=out.get(argv[3], ""), stderr="")

    with pytest.raises(ds.SyncError, match="not clean"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()
    assert calls[0][:3] == ["git", "-C", str(tmp_path)]


def test_repo_refuses_wrong_branch(tmp_path):
    def run(argv, **kw):
        out = {"status": "", "rev-parse": "feature\n", "symbolic-ref": "origin/main\n"}
        return subprocess.CompletedProcess(argv, 0, stdout=out.get(argv[3], ""), stderr="")

    with pytest.raises(ds.SyncError, match="is on feature, not main"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_repo_accepts_clean_default_branch(tmp_path):
    def run(argv, **kw):
        out = {"status": "", "rev-parse": "main\n", "symbolic-ref": "origin/main\n"}
        return subprocess.CompletedProcess(argv, 0, stdout=out.get(argv[3], ""), stderr="")

    ds.DataRepo(tmp_path, run=run).ensure_clean()


def test_repo_commit_push_returns_hash_and_adds_only_given_paths(tmp_path):
    calls = []

    def run(argv, **kw):
        calls.append(argv[3:])
        return subprocess.CompletedProcess(argv, 0, stdout="abc1234\n", stderr="")

    h = ds.DataRepo(tmp_path, run=run).commit_push(
        [tmp_path / "rounds" / "r" / "story.json"], "push r from PC"
    )
    assert h == "abc1234"
    assert ["add", "--", "rounds/r/story.json"] in calls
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


def test_repo_unset_origin_head_shows_git_stderr(tmp_path):
    msg = "fatal: ref refs/remotes/origin/HEAD is not a symbolic ref"

    def run(argv, **kw):
        if argv[3] == "symbolic-ref":
            return subprocess.CompletedProcess(argv, 128, stdout="", stderr=msg)
        out = "main" + chr(10) if argv[3] == "rev-parse" else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    with pytest.raises(ds.SyncError, match="is not a symbolic ref"):
        ds.DataRepo(tmp_path, run=run).ensure_clean()


class FakeRepo:
    def __init__(self, root, **kw):
        self.calls = []
        self.paths = []

    def ensure_clean(self):
        self.calls.append("clean")

    def pull_ff(self):
        self.calls.append("pull")

    def commit_push(self, paths, message):
        self.calls.append(("commit", message))
        self.paths = list(paths)
        return "abc1234"


def test_dry_run_runs_no_git_writes(ws):
    out, repo = [], FakeRepo(None)
    rc = ds.main_push([R1, "--dry-run"], repo_factory=lambda root: repo, out=out.append)
    assert rc == 0 and repo.calls == ["clean"]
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
    assert all(r.split("/")[0] in ("rounds", "assets", "joined") for r in rels)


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
