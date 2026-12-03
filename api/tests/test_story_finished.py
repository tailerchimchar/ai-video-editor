"""story/finished.py: finished-publish (archive a narrated export to the
Supabase `finished` bucket + a manifest in the data repo) and finished-list.
Fake S3, fake repo, fake Drive uploader; no network (spec-finished-archive)."""

# ruff: noqa: N803 - the fakes mirror boto3 keyword names
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.database import _SCHEMA
from ai_video_editor.story import data_sync as ds
from ai_video_editor.story import finished
from ai_video_editor.story.join_map import JoinGame, JoinMap, JoinOptions

R1 = "2026-11-26_0033_kaisa_7-1-3"
STEM = "joined_2026-11-26_kaisa"
S = "League of Legends_11-26-2026_0-50-1-483"
PATH = rf"C:\x\Outplayed\League of Legends\{S}\{S}.mp4"
EXPORT = b"narrated-bytes"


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
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "storage_max_total_gb", 100.0)
    db = tmp_path / "t.db"
    start = _SCHEMA.index("CREATE TABLE IF NOT EXISTS assets")
    conn = sqlite3.connect(db)
    conn.executescript(_SCHEMA[start : _SCHEMA.index(");", start) + 2])
    conn.execute(
        "INSERT INTO assets (id, filename, path, created_at, indexed_at) VALUES (?,?,?,?,?)",
        ("a1", f"{S}.mp4", PATH, "t", "t"),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(settings, "database_path", db)
    _write(
        root / "story" / R1 / "story.json",
        json.dumps({"asset_id": "a1", "chapters": [{"play_id": "p1"}], "total_s": 10.0}),
    )
    _write(
        root / "riot" / "a1" / "match.json",
        json.dumps(
            {
                "metadata": {"matchId": "NA1_1"},
                "info": {
                    "gameDuration": 913,
                    "participants": [
                        {"puuid": "PUUID", "championName": "Kaisa", "kills": 7, "win": True}
                    ],
                },
            }
        ),
    )
    _write(root / "riot" / "a1" / "meta.json", json.dumps({"owner_puuid": "PUUID"}))
    jm = JoinMap(
        schema_version=3,
        video=str(root / "story" / f"{STEM}.mp4"),
        title="T",
        duration_s=743.91,
        games=[
            JoinGame(
                round=R1,
                label="K",
                video_start_s=0,
                story_start_s=0,
                video_end_s=1,
                story_json=str(root / "story" / R1 / "story.json"),
                digest_json=None,
                chapters=[],
            )
        ],
        options=JoinOptions(sfx="narration"),
    )
    _write(root / "story" / f"{STEM}.join.json", jm.model_dump_json(indent=2))
    nar = root / "story" / "_joined" / STEM / "narration"
    _write(nar / "session.json", '{"takes": []}')
    _write(nar / "narrated.mp4", EXPORT)
    later = time.time() + 5
    os.utime(nar / "narrated.mp4", (later, later))  # exported after the last session save
    return root


class FakeS3:
    def __init__(self, existing: dict[str, int] | None = None) -> None:
        self.objects: dict[tuple[str, str], int] = {
            ("finished", k): v for k, v in (existing or {}).items()
        }
        self.uploads: list[tuple[str, str, Path]] = []
        self.jsons: list[tuple[str, str, dict]] = []
        self.buckets = {"outplayed", "finished"}

    # the storage.py shell calls these boto3 methods
    def head_object(self, Bucket, Key):
        from botocore.exceptions import ClientError

        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": self.objects[(Bucket, Key)]}

    def head_bucket(self, Bucket):
        from botocore.exceptions import ClientError

        if Bucket not in self.buckets:
            raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")
        return {}

    def create_bucket(self, Bucket):
        self.buckets.add(Bucket)

    def get_paginator(self, name):
        objects = self.objects

        class P:
            def paginate(self, Bucket):
                yield {
                    "Contents": [
                        {"Key": k, "Size": v, "LastModified": __import__("datetime").datetime.now()}
                        for (b, k), v in objects.items()
                        if b == Bucket
                    ]
                }

        return P()

    def upload_file(self, path, bucket, key, ExtraArgs=None, Config=None):
        self.uploads.append((bucket, key, Path(path)))
        self.objects[(bucket, key)] = Path(path).stat().st_size

    def put_object(self, Bucket, Key, Body, ContentType):
        self.jsons.append((Bucket, Key, json.loads(Body)))
        self.objects[(Bucket, Key)] = len(Body)
        self.meta = json.loads(Body)

    meta: dict | None = None

    def get_object(self, Bucket, Key):
        from botocore.exceptions import ClientError

        if (Bucket, Key) not in self.objects or self.meta is None:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        import io

        return {"Body": io.BytesIO(json.dumps(self.meta).encode())}


class FakeRepo:
    def __init__(self, root=None, **kw) -> None:
        self.calls: list = []
        self.paths: list[Path] = []

    def ensure_clean(self):
        self.calls.append("clean")

    def pull_ff(self):
        self.calls.append("pull")

    def fetch(self):
        self.calls.append("fetch")

    def behind(self):
        return 0

    def commit_push(self, paths, message):
        self.calls.append(("commit", message))
        self.paths = list(paths)
        return "abc1234"


class FakeUploader:
    def __init__(self, older: list[dict] | None = None) -> None:
        self.uploads: list[tuple[Path, str, str]] = []
        self.older = older or []
        self.deleted: list[str] = []

    def upload(self, path, *, name, subfolder):
        self.uploads.append((Path(path), name, subfolder))
        return "NEWID"

    def list_files(self, *, subfolder, prefix):
        return [{"id": "NEWID", "name": f"{prefix}.narrated.mp4", "size": 1}, *self.older]

    def prune(self, *, subfolder, older_than_days):
        self.deleted.append(subfolder)
        return 0


def _publish(ws, s3=None, repo=None, uploader=None, **kw):
    out: list[str] = []
    s3 = s3 or FakeS3()
    repo = repo or FakeRepo()
    rc = finished.publish(
        STEM,
        s3=s3,
        repo=repo,
        uploader=uploader,
        out=out.append,
        hostname="PC",
        now=lambda: "2026-12-02T08:00:00Z",
        **kw,
    )
    return rc, out, s3, repo


def test_export_and_session_paths(ws):
    assert (
        finished.export_path(ws, STEM)
        == ws / "story" / "_joined" / STEM / "narration" / "narrated.mp4"
    )
    assert finished.export_path(ws, R1) == ws / "story" / R1 / "narration" / "narrated.mp4"
    assert finished.session_file(ws, R1) == ws / "story" / R1 / "narration" / "session.json"


def test_publish_refuses_stale_export(ws):
    export = finished.export_path(ws, STEM)
    old = time.time() - 100
    os.utime(export, (old, old))
    rc, out, s3, repo = _publish(ws)
    assert rc == 1 and out == ["narrated.mp4 is older than the session: export first"]
    assert s3.uploads == [] and repo.calls == ["clean", "pull"]


def test_publish_refuses_missing_export(ws):
    finished.export_path(ws, STEM).unlink()
    rc, out, *_ = _publish(ws)
    assert rc == 1 and out == [f"no narrated export for {STEM}: export first"]


def test_publish_dry_run_touches_nothing(ws):
    rc, out, s3, repo = _publish(ws, dry_run=True)
    assert rc == 0
    assert s3.uploads == [] and s3.jsons == []
    assert repo.calls == ["clean", "fetch"]
    assert not (ds.data_dir() / "finished").exists()
    assert any(f"finished/{STEM}/{STEM}.mp4" in line for line in out)
    assert any(f"finished/{STEM}.json" in line for line in out)


def test_publish_uploads_mp4_and_meta_then_commits_manifest(ws):
    rc, out, s3, repo = _publish(ws)
    assert rc == 0
    assert s3.uploads == [("finished", f"{STEM}/{STEM}.mp4", finished.export_path(ws, STEM))]
    assert s3.jsons[0][:2] == ("finished", f"{STEM}/{STEM}.meta.json")
    man_path = ds.data_dir() / "finished" / f"{STEM}.json"
    man = json.loads(man_path.read_text(encoding="utf-8"))
    assert man["stem"] == STEM and man["kind"] == "joined"
    assert man["rounds"] == [R1] and man["recordings"] == [S]
    assert man["sha256"] == hashlib.sha256(EXPORT).hexdigest()
    assert man["size_bytes"] == len(EXPORT) and man["duration_s"] == 743.91
    assert man["supabase"] == {"bucket": "finished", "key": f"{STEM}/{STEM}.mp4"}
    assert man["drive"] is None and man["youtube_url"] is None and man["title"] is None
    assert man["narration"] == f"joined/{STEM}.session.json"
    assert man["sfx"] == "narration" and man["published_at"] == "2026-12-02T08:00:00Z"
    assert s3.jsons[0][2] == man  # the sidecar is the manifest, verbatim
    assert (ds.data_dir() / "joined" / f"{STEM}.session.json").is_file()
    assert repo.calls == ["clean", "pull", ("commit", f"publish {STEM} from PC")]
    rels = {p.relative_to(ds.data_dir()).as_posix() for p in repo.paths}
    assert rels == {f"finished/{STEM}.json", f"joined/{STEM}.session.json"}
    assert out[-1] == "pushed abc1234"
    assert any(f"finished/{STEM}/{STEM}.mp4" in line and "14 B" in line for line in out)


def test_publish_existing_stem_asks_before_replace(ws):
    s3 = FakeS3({f"{STEM}/{STEM}.mp4": 99})
    rc, out, s3, _repo = _publish(ws, s3=s3, confirm=lambda q: False)
    assert rc == 1 and s3.uploads == []
    assert out[-1] == "kept the existing copy"
    rc, out, s3, _repo = _publish(ws, s3=FakeS3({f"{STEM}/{STEM}.mp4": 99}), replace=True)
    assert rc == 0 and len(s3.uploads) == 1


def test_publish_same_bytes_already_archived_updates_fields_only(ws):
    _publish(ws)
    s3b = FakeS3({f"{STEM}/{STEM}.mp4": len(EXPORT)})
    rc, out, s3b, _repo = _publish(ws, s3=s3b, title="Carried twice", youtube="https://youtu.be/x")
    assert rc == 0 and s3b.uploads == []
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text())
    assert man["title"] == "Carried twice" and man["youtube_url"] == "https://youtu.be/x"
    assert any("already archived" in line for line in out)


def test_publish_over_budget_refuses(ws, monkeypatch):
    monkeypatch.setattr(settings, "storage_max_total_gb", 0.0)
    rc, out, s3, _repo = _publish(ws)
    assert rc == 1 and s3.uploads == [] and "budget" in out[-1]


def test_drive_lists_older_copies_without_deleting(ws):
    up = FakeUploader(older=[{"id": "OLD", "name": f"{STEM}.v6_hook.mp4", "size": 500 * 2**20}])
    rc, out, _s3, _repo = _publish(ws, uploader=up, drive=True)
    assert rc == 0
    assert up.uploads == [
        (finished.export_path(ws, STEM), f"{STEM}.narrated.mp4", "renders/story-join")
    ]
    assert up.deleted == []
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text())
    assert man["drive"] == {"file_id": "NEWID", "path": f"renders/story-join/{STEM}.narrated.mp4"}
    assert any("OLD" in line and "v6_hook" in line and "500 MB" in line for line in out)


def test_drive_id_records_without_upload(ws):
    up = FakeUploader()
    rc, _out, _s3, _repo = _publish(ws, uploader=up, drive_id="GIVEN")
    assert rc == 0 and up.uploads == []
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text())
    assert man["drive"] == {"file_id": "GIVEN", "path": None}


def test_list_prints_champions_from_match_json(ws):
    _publish(ws)
    ds.apply(ds.push_plan(STEM))  # brings assets/<stem>/match.json
    lines = finished.list_finished(ds.data_dir())
    assert len(lines) == 1
    assert "2026-12-02" in lines[0] and STEM in lines[0] and "Kaisa 7" in lines[0]
    assert "unpublished" in lines[0]
    out: list[str] = []
    assert finished.main_list([], out=out.append) == 0 and out == lines


def test_scripts_registered():
    text = Path(__file__).parents[1].joinpath("pyproject.toml").read_text()
    assert 'finished-publish = "ai_video_editor.story.finished:main_publish"' in text
    assert 'finished-list = "ai_video_editor.story.finished:main_list"' in text


# --- review fix pass (2026-12-02) -----------------------------------------


class NoBucketS3(FakeS3):
    """The `finished` bucket does not exist yet: head 404s and listing raises."""

    def __init__(self) -> None:
        super().__init__()
        self.buckets = {"outplayed"}

    def get_paginator(self, name):
        buckets = self.buckets

        class P:
            def paginate(self, Bucket):
                from botocore.exceptions import ClientError

                if Bucket not in buckets:
                    raise ClientError({"Error": {"Code": "NoSuchBucket"}}, "ListObjectsV2")
                yield {"Contents": []}

        return P()


def test_first_publish_creates_the_bucket_before_the_budget_check(ws):
    s3 = NoBucketS3()
    rc, _out, s3, _repo = _publish(ws, s3=s3)
    assert rc == 0 and "finished" in s3.buckets and len(s3.uploads) == 1


def test_remote_sidecar_marks_archived_when_the_repo_manifest_is_missing(ws):
    # a run that failed after the upload left no manifest; the sidecar says it is up
    s3 = FakeS3({f"{STEM}/{STEM}.mp4": len(EXPORT)})
    s3.objects[("finished", f"{STEM}/{STEM}.meta.json")] = 1
    s3.meta = {"sha256": hashlib.sha256(EXPORT).hexdigest(), "published_at": "2026-12-01T00:00:00Z"}
    rc, _out, s3, _repo = _publish(ws, s3=s3)
    assert rc == 0 and s3.uploads == []
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text())
    assert man["published_at"] == "2026-12-01T00:00:00Z"


def test_sidecar_is_written_right_after_the_upload(ws):
    class FailingRepo(FakeRepo):
        def commit_push(self, paths, message):
            raise ds.SyncError("git push: rejected")

    rc, out, s3, _repo = _publish(ws, repo=FailingRepo())
    assert rc == 1 and out[-1] == "git push: rejected"
    assert s3.jsons and s3.jsons[0][1] == f"{STEM}/{STEM}.meta.json"


def test_drive_failure_is_one_line_not_a_traceback(ws):
    from ai_video_editor.grokbot.drive import DriveError

    class BrokenUploader(FakeUploader):
        def upload(self, path, *, name, subfolder):
            raise DriveError("Drive upload failed: HTTP 403")

    rc, out, s3, _repo = _publish(ws, uploader=BrokenUploader(), drive=True)
    assert rc == 1 and out[-1] == "Drive upload failed: HTTP 403"
    assert len(s3.uploads) == 1 and s3.jsons  # the archive side is complete and recorded


def test_drive_skips_the_upload_when_already_archived_with_an_id(ws):
    up = FakeUploader()
    _publish(ws, uploader=up, drive=True)
    rc, out, _s3, _repo = _publish(
        ws, s3=FakeS3({f"{STEM}/{STEM}.mp4": len(EXPORT)}), uploader=up, drive=True
    )
    assert rc == 0 and len(up.uploads) == 1
    assert any("Drive copy already recorded" in line for line in out)


def test_title_edit_after_reopening_the_page_needs_no_reexport(ws):
    _publish(ws)
    session = finished.session_file(ws, STEM)
    later = time.time() + 50
    os.utime(session, (later, later))  # opening the narrate page re-saves the session
    rc, _out, s3, _repo = _publish(
        ws, s3=FakeS3({f"{STEM}/{STEM}.mp4": len(EXPORT)}), youtube="https://youtu.be/y"
    )
    assert rc == 0 and s3.uploads == []
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text())
    assert man["youtube_url"] == "https://youtu.be/y"


def test_publish_polished_uploads_polished_file_and_marks_source(ws):
    nar = finished.export_path(ws, STEM).parent
    _write(nar / "polished.mp4", b"polished-bytes")
    rc, _out, s3, _repo = _publish(ws, polished=True)
    assert rc == 0
    assert s3.uploads == [("finished", f"{STEM}/{STEM}.mp4", nar / "polished.mp4")]
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text(encoding="utf-8"))
    assert man["source"] == "polished"
    assert man["sha256"] == hashlib.sha256(b"polished-bytes").hexdigest()
    assert man["size_bytes"] == len(b"polished-bytes")


def test_publish_default_source_is_narrated(ws):
    rc, _out, _s3, _repo = _publish(ws)
    assert rc == 0
    man = json.loads((ds.data_dir() / "finished" / f"{STEM}.json").read_text(encoding="utf-8"))
    assert man["source"] == "narrated"


def test_publish_polished_without_the_file_is_an_error(ws):
    rc, out, s3, _repo = _publish(ws, polished=True)
    assert rc == 1 and "polished.mp4" in out[-1] and s3.uploads == []


def test_main_publish_polished_flag(ws, monkeypatch):
    seen = {}

    def fake_publish(stem, **kw):
        seen.update(kw)
        return 0

    monkeypatch.setattr(finished, "publish", fake_publish)
    rc = finished.main_publish(
        [STEM, "--polished"], s3_factory=lambda: object(), repo_factory=lambda d: object()
    )
    assert rc == 0 and seen["polished"] is True
