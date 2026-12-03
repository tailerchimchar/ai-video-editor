"""Shared assets (spec-every-stage-travels T2): `assets-push` / `assets-pull`
by manifest; owner-recorded music never travels."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.fake_s3 import MemS3

from ai_video_editor import assets_sync as sync
from ai_video_editor.config import settings


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    monkeypatch.setattr(settings, "workspace_dir", root)
    monkeypatch.setattr(settings, "storage_max_total_gb", 100.0)
    _write(root / "sfx" / "kaching.wav", b"kaching")
    _write(root / "sfx" / "kaching.json", b'{"hit_s": 0.05, "source": "CC0"}')
    _write(root / "sfx" / "gong.wav", b"gong")
    _write(root / "sfx" / "kaching.full.wav", b"variant, stays")
    _write(root / "sfx" / "_downloads" / "raw.wav", b"raw download, stays")
    _write(root / "music" / "outro.mp3", b"outro")
    _write(root / "music" / "outro.json", b'{"track": "x"}')
    _write(root / "music" / "owner_recs" / "song.mp3", b"owner music")
    _write(root / "music" / "other.mp3", b"not the outro")
    _write(root / "assets" / "subscribe_animation" / "subscribe_alpha.mov", b"sub")
    _write(root / "assets" / "hook" / "face.png", b"the owner's face, stays")
    return root


def _push(s3=None, **kw):
    out: list[str] = []
    s3 = s3 if s3 is not None else MemS3()
    rc = sync.push(s3=s3, out=out.append, hostname="PC", now=lambda: "2026-12-03T10:00:00Z", **kw)
    return rc, out, s3


def _pull(s3, **kw):
    out: list[str] = []
    return sync.pull(s3=s3, out=out.append, **kw), out


def test_local_assets_are_the_allowlist(ws):
    assert sorted(sync.local_assets(ws)) == [
        "music/outro.json",
        "music/outro.mp3",
        "overlays/subscribe_alpha.mov",
        "sfx/gong.wav",
        "sfx/kaching.json",
        "sfx/kaching.wav",
    ]


@pytest.mark.parametrize(
    "name",
    [
        "music/owner_recs/song.mp3",
        "music/other.mp3",
        "sfx/../x.wav",
        "sfx/_downloads/raw.wav",
        "sfx/kaching.full.wav",
        "overlays/face.png",
        "fonts/impact.ttf",
        "../.env",
    ],
)
def test_asset_path_refuses_off_list(ws, name):
    with pytest.raises(ValueError):
        sync.asset_path(ws, name)


def test_dry_run_lists_no_forbidden_file(ws):
    rc, out, s3 = _push(dry_run=True)
    assert rc == 0
    text = "\n".join(out)
    assert "owner_recs" not in text and "face.png" not in text and "full" not in text
    assert "upload assets/sfx/kaching.wav" in text
    assert s3.uploads == []


def test_push_uploads_and_writes_the_manifest(ws):
    rc, out, s3 = _push()
    assert rc == 0, out
    man = s3.json("assets", sync.MANIFEST_KEY)
    assert man["files"]["sfx/kaching.wav"]["sha256"] == sync.sha256_of(ws / "sfx" / "kaching.wav")
    assert man["files"]["sfx/kaching.wav"]["machine"] == "PC"
    assert "sfx/gong.wav" in s3.keys("assets")


def test_push_twice_uploads_nothing(ws):
    _, _, s3 = _push()
    n = len(s3.uploads)
    rc, _out, _ = _push(s3)
    assert rc == 0 and len(s3.uploads) == n


def test_push_never_drops_another_machines_asset(ws):
    _, _, s3 = _push()
    (ws / "sfx" / "gong.wav").unlink()
    _push(s3)
    assert "sfx/gong.wav" in s3.json("assets", sync.MANIFEST_KEY)["files"]
    assert s3.deletes == []


def test_round_trip(ws):
    _, _, s3 = _push()
    (ws / "sfx" / "gong.wav").unlink()
    (ws / "assets" / "subscribe_animation" / "subscribe_alpha.mov").unlink()
    rc, out = _pull(s3)
    assert rc == 0, out
    assert (ws / "sfx" / "gong.wav").read_bytes() == b"gong"
    assert (ws / "assets" / "subscribe_animation" / "subscribe_alpha.mov").read_bytes() == b"sub"


def test_pull_is_idempotent(ws):
    _, _, s3 = _push()
    rc, _out = _pull(s3)
    assert rc == 0 and s3.downloads == []


def test_pull_keeps_a_local_change_unless_replace(ws):
    _, _, s3 = _push()
    (ws / "sfx" / "kaching.wav").write_bytes(b"tuned here")
    _pull(s3)
    assert (ws / "sfx" / "kaching.wav").read_bytes() == b"tuned here"
    _pull(s3, replace=True)
    assert (ws / "sfx" / "kaching.wav").read_bytes() == b"kaching"


def test_pull_refuses_a_tampered_manifest(ws):
    _, _, s3 = _push()
    man = s3.json("assets", sync.MANIFEST_KEY)
    man["files"]["music/owner_recs/x.mp3"] = {"bytes": 1, "sha256": "0"}
    import json

    s3.data[("assets", sync.MANIFEST_KEY)] = json.dumps(man).encode()
    rc, _out = _pull(s3)
    assert rc == 1


def test_pull_without_a_manifest_says_so(ws):
    rc, out = _pull(MemS3())
    assert rc == 1 and "assets-push" in out[-1]


def test_over_budget_refuses(ws, monkeypatch):
    monkeypatch.setattr(settings, "storage_max_total_gb", 1e-9)
    rc, _out, s3 = _push()
    assert rc == 1 and s3.uploads == []


def test_scripts_registered():
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'assets-push = "ai_video_editor.assets_sync:main_push"' in text
    assert 'assets-pull = "ai_video_editor.assets_sync:main_pull"' in text
