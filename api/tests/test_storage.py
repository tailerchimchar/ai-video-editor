from pathlib import Path

import pytest

from ai_video_editor import storage


def test_vod_key_keeps_folder_layout(tmp_path: Path):
    p = tmp_path / "League of Legends" / "rec_1" / "a b.mp4"
    assert storage.vod_key(p, root=tmp_path) == "League of Legends/rec_1/a b.mp4"


def test_vod_key_rejects_paths_outside_root(tmp_path: Path):
    with pytest.raises(ValueError):
        storage.vod_key(tmp_path.parent / "elsewhere.mp4", root=tmp_path)


def test_local_path_for_key_mirrors_layout(tmp_path: Path):
    dest = storage.local_path_for_key("League of Legends/s/v.mp4", root=tmp_path)
    assert dest == (tmp_path / "League of Legends" / "s" / "v.mp4").resolve()


@pytest.mark.parametrize("key", ["../escape.mp4", "a/../../escape.mp4", ""])
def test_local_path_for_key_rejects_escapes(tmp_path: Path, key: str):
    with pytest.raises(ValueError):
        storage.local_path_for_key(key, root=tmp_path)


def test_budget_counts_overwrites_once():
    gb = 1024**3
    # 99 GB stored, re-upload a 2 GB object as a 4 GB file -> 101 GB.
    total = storage.projected_total(99 * gb, 2 * gb, 4 * gb)
    assert total == 101 * gb
    assert storage.over_budget(total, 100)
    assert not storage.over_budget(100 * gb, 100)


# --- labels (the `<key>.meta.json` sidecar) ---------------------------------


def test_meta_key_and_is_meta_key():
    assert storage.meta_key("League of Legends/s/v.mp4") == "League of Legends/s/v.mp4.meta.json"
    assert storage.is_meta_key("x.mp4.meta.json")
    assert not storage.is_meta_key("x.mp4")


def test_recorded_at_from_outplayed_name():
    name = "League of Legends_11-23-2026_21-30-50-0.mp4"
    assert storage.recorded_at_from_name(name) == "2026-11-23T21:30:50"
    assert storage.recorded_at_from_name("clip.mp4") is None


def _asset() -> dict:
    return {
        "id": "a1",
        "filename": "League of Legends_11-23-2026_21-30-50-0.mp4",
        "path": r"C:\x\League of Legends_11-23-2026_21-30-50-0.mp4",
        "game": "League of Legends_11-23-2026_20-56-5-730",
        "duration_seconds": 2073.984,
    }


def test_vod_label_without_riot_cache(tmp_path: Path):
    label = storage.vod_label(_asset(), riot_dir=tmp_path / "missing")
    assert label["asset_id"] == "a1"
    assert label["session"] == "League of Legends_11-23-2026_20-56-5-730"
    assert label["recorded_at"] == "2026-11-23T21:30:50"
    assert label["duration_s"] == 2074.0
    assert label["game"] is None
    assert (
        label["label"]
        == "League of Legends_11-23-2026_21-30-50-0.mp4 \u00b7 35 min \u00b7 2026-11-23"
    )


def test_vod_label_with_riot_cache_names_the_game_without_ids(tmp_path: Path):
    import json

    match = {
        "metadata": {"matchId": "NA1_1"},
        "info": {
            "gameDuration": 2091,
            "gameVersion": "16.23.1",
            "queueId": 420,
            "participants": [
                {
                    "puuid": "ME-PUUID",
                    "championName": "Zeri",
                    "kills": 8,
                    "deaths": 7,
                    "assists": 12,
                    "win": True,
                },
                {
                    "puuid": "OTHER",
                    "championName": "Jhin",
                    "kills": 1,
                    "deaths": 1,
                    "assists": 1,
                    "win": False,
                },
            ],
        },
    }
    (tmp_path / "match.json").write_text(json.dumps(match), encoding="utf-8")
    meta = {
        "match_id": "NA1_1",
        "confidence": "high",
        "offset_s": -17.0,
        "owner_puuid": "ME-PUUID",
        "riot_id": "name#tag",
    }
    (tmp_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    label = storage.vod_label(_asset(), riot_dir=tmp_path)
    g = label["game"]
    assert (g["champion"], g["kills"], g["deaths"], g["assists"], g["win"]) == (
        "Zeri",
        8,
        7,
        12,
        True,
    )
    assert g["match_id"] == "NA1_1" and g["offset_s"] == -17.0 and g["queue_id"] == 420
    assert label["label"] == "Zeri 8/7/12 WIN \u00b7 35 min \u00b7 2026-11-23"
    dumped = json.dumps(label)
    assert "ME-PUUID" not in dumped and "name#tag" not in dumped


def _log_events() -> list[dict]:
    return [
        {"type": "kill", "time_ms_in_video": 61500, "data": "1"},
        {"type": "headshot", "time_ms_in_video": 61500, "data": "1"},
        {"type": "death", "time_ms_in_video": 90040, "data": "1"},
        {"type": "kill", "time_ms_in_video": 30000, "data": "2"},
        {"type": "assist", "time_ms_in_video": 120000, "data": "1"},
        {"type": "victory", "time_ms_in_video": 2000000, "data": ""},
    ]


def test_events_block_counts_and_sorts_by_time():
    block = storage.events_block(_log_events(), title="Valorant")
    assert block["source"] == "outplayed_log"
    assert block["title"] == "Valorant"
    assert block["counts"] == {"kill": 2, "headshot": 1, "death": 1, "assist": 1, "victory": 1}
    assert [e["t_s"] for e in block["items"]] == [30.0, 61.5, 61.5, 90.0, 120.0, 2000.0]
    assert block["items"][0] == {"type": "kill", "t_s": 30.0, "data": "2"}


@pytest.mark.parametrize("events", [None, [], ()])
def test_events_block_is_none_without_events(events):
    assert storage.events_block(events, title="Valorant") is None


def test_vod_label_with_events_names_the_game_from_the_log(tmp_path: Path):
    block = storage.events_block(_log_events(), title="Valorant")
    label = storage.vod_label(_asset(), riot_dir=tmp_path / "missing", events=block)
    assert label["game"] is None
    assert label["events"] == block
    assert label["label"] == "Valorant 2/1/1 WIN \u00b7 35 min \u00b7 2026-11-23"


def test_vod_label_events_without_victory_claims_no_result(tmp_path: Path):
    events = [e for e in _log_events() if e["type"] != "victory"]
    block = storage.events_block(events, title=None)
    label = storage.vod_label(_asset(), riot_dir=tmp_path / "missing", events=block)
    assert label["label"] == (
        "League of Legends_11-23-2026_21-30-50-0.mp4 2/1/1 \u00b7 35 min \u00b7 2026-11-23"
    )


def test_vod_label_without_events_has_a_null_events_field(tmp_path: Path):
    assert storage.vod_label(_asset(), riot_dir=tmp_path / "missing")["events"] is None


def test_merge_labels_drops_sidecars_and_attaches_labels():
    objects = [
        {"key": "a.mp4", "size": 10},
        {"key": "a.mp4.meta.json", "size": 1},
        {"key": "b.mp4", "size": 20},
    ]
    merged = storage.merge_labels(objects, {"a.mp4": {"label": "Zeri 8/7/12 WIN"}})
    assert [m["key"] for m in merged] == ["a.mp4", "b.mp4"]
    assert merged[0]["label"] == {"label": "Zeri 8/7/12 WIN"}
    assert merged[1]["label"] is None


def test_upload_sync_writes_the_label_sidecar(tmp_path: Path, monkeypatch):
    from ai_video_editor.routers import cloud

    vod = tmp_path / "v.mp4"
    vod.write_bytes(b"x" * 10)
    calls: dict = {}
    monkeypatch.setattr(storage, "client", lambda: object())
    monkeypatch.setattr(storage, "remote_size", lambda s3, b, k: None)
    monkeypatch.setattr(storage, "stored_bytes", lambda s3: 0)
    monkeypatch.setattr(storage, "upload_file", lambda s3, b, k, p: calls.setdefault("upload", k))
    monkeypatch.setattr(storage, "put_json", lambda s3, b, k, d: calls.setdefault("meta", (k, d)))
    result = cloud._upload_sync(vod, "League of Legends/s/v.mp4", _asset())
    assert calls["upload"] == "League of Legends/s/v.mp4"
    assert calls["meta"][0] == "League of Legends/s/v.mp4.meta.json"
    assert result["label"]["asset_id"] == "a1"
    assert result["already_uploaded"] is False


def test_upload_sync_label_failure_does_not_fail_the_upload(tmp_path: Path, monkeypatch):
    from ai_video_editor.routers import cloud

    vod = tmp_path / "v.mp4"
    vod.write_bytes(b"x" * 10)
    monkeypatch.setattr(storage, "client", lambda: object())
    monkeypatch.setattr(storage, "remote_size", lambda s3, b, k: 10)  # already uploaded

    def boom(*a, **k):
        raise RuntimeError("no network")

    monkeypatch.setattr(storage, "put_json", boom)
    result = cloud._upload_sync(vod, "League of Legends/s/v.mp4", _asset())
    assert result["already_uploaded"] is True
    assert result["label"] is None


# --- the finished bucket (spec-finished-archive F1) -------------------------


def test_finished_keys():
    assert storage.finished_key("joined_x", "joined_x.mp4") == "joined_x/joined_x.mp4"
    assert storage.finished_meta_key("joined_x") == "joined_x/joined_x.meta.json"


def test_managed_buckets_include_finished():
    assert "finished" in storage.managed_buckets()


def test_finished_budget_subtracts_replaced():
    assert storage.projected_total(10, 4, 5) == 11


class _BucketlessS3:
    """head_bucket 404s until create_bucket ran."""

    def __init__(self) -> None:
        self.created: list[tuple[str, bool]] = []

    def head_bucket(self, **kw):
        from botocore.exceptions import ClientError

        if (kw["Bucket"], False) in self.created:
            return {}
        raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

    def create_bucket(self, **kw):
        self.created.append((kw["Bucket"], bool(kw.get("ACL") == "public-read")))


def test_ensure_bucket_creates_private_bucket_once():
    s3 = _BucketlessS3()
    storage.ensure_bucket(s3, "finished")
    storage.ensure_bucket(s3, "finished")
    assert s3.created == [("finished", False)]


class _MissingBucketS3:
    """ListObjectsV2 on a bucket that does not exist yet raises NoSuchBucket."""

    def __init__(self, present: dict[str, int]) -> None:
        self.present = present

    def get_paginator(self, name):
        present = self.present

        class P:
            def paginate(self, **kw):
                from botocore.exceptions import ClientError

                bucket = kw["Bucket"]
                if bucket not in present:
                    raise ClientError({"Error": {"Code": "NoSuchBucket"}}, "ListObjectsV2")
                yield {"Contents": [{"Key": "k", "Size": present[bucket], "LastModified": _NOW}]}

        return P()


from datetime import datetime as _dt  # noqa: E402

_NOW = _dt(2026, 12, 2)


def test_stored_bytes_treats_missing_bucket_as_empty():
    # review finding 1: adding `finished` to the budget must not break the VOD
    # routes before the bucket exists
    assert storage.stored_bytes(_MissingBucketS3({"outplayed": 7})) == 7
