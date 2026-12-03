"""story/catalog.py: the per-game catalog that travels with story-push
(spec-finished-archive F4/F6): Riot summary, digest speech scan, highlight
list, month pool index with recording stems."""

from __future__ import annotations

import json
from pathlib import Path

from ai_video_editor.story import catalog

KALISTA = {
    "metadata": {"matchId": "NA1_5687000000"},
    "info": {
        "gameDuration": 1935,
        "gameVersion": "16.23.841.8428",
        "queueId": 420,
        "participants": [
            {
                "puuid": "OWNER-PUUID",
                "riotIdGameName": "Noodlz",
                "summonerName": "Noodlz",
                "championName": "Kalista",
                "kills": 19,
                "deaths": 11,
                "assists": 18,
                "win": True,
            },
            {
                "puuid": "OTHER-PUUID",
                "riotIdGameName": "SomeoneElse",
                "summonerName": "SomeoneElse",
                "championName": "Garen",
                "kills": 2,
                "deaths": 9,
                "assists": 1,
                "win": True,
            },
        ],
    },
}
ASSET = {
    "id": "a1",
    "filename": "League of Legends_11-28-2026_18-17-9-133.mp4",
    "duration_seconds": 1961.1,
}


def _riot_dir(tmp_path: Path) -> Path:
    d = tmp_path / "riot" / "a1"
    d.mkdir(parents=True)
    (d / "match.json").write_text(json.dumps(KALISTA), encoding="utf-8")
    (d / "meta.json").write_text(
        json.dumps(
            {
                "match_id": "NA1_5687000000",
                "owner_puuid": "OWNER-PUUID",
                "riot_id": "Noodlz#NA1",
                "offset_s": 8.2,
                "confidence": "high",
            }
        ),
        encoding="utf-8",
    )
    return d


def test_match_summary_has_no_identity_fields(tmp_path):
    out = catalog.match_summary(_riot_dir(tmp_path), ASSET)
    assert out["champion"] == "Kalista" and out["kills"] == 19 and out["win"] is True
    assert out["recorded_at"] == "2026-11-28T18:17:09"
    assert out["duration_s"] == 1961.1
    assert out["match_id"] == "NA1_5687000000"
    text = json.dumps(out)
    for bad in ("PUUID", "Noodlz", "SomeoneElse", "Garen", "participants", "riot_id"):
        assert bad not in text


def test_match_summary_none_without_cache(tmp_path):
    assert catalog.match_summary(tmp_path / "riot" / "none", ASSET) is None


def test_digest_ok_finds_speech_keys_at_depth():
    assert catalog.digest_ok({"clips": [{"panel": {"transcript": "hi"}}]}) == [
        "clips[0].panel.transcript"
    ]
    assert catalog.digest_ok({"clips": [{"voice": "calm", "commentary": []}]}) == []
    assert catalog.digest_ok({"text": "x", "a": {"words": []}}) == ["text", "a.words"]


def test_highlights_index_keeps_the_five_fields():
    index = {
        "source_recording": ASSET["filename"],
        "clips": [
            {
                "file": "01_kill_1m05s.mp4",
                "event": "kill",
                "start_seconds": 60.0,
                "end_seconds": 75.0,
                "hype_score": 7,
                "reason": "ranker prose",
                "ok": True,
            },
            {"file": None, "event": "kill", "start_seconds": 1, "end_seconds": 2, "ok": False},
        ],
    }
    assert catalog.highlights_index(index) == [
        {"file": "01_kill_1m05s.mp4", "event": "kill", "start_s": 60.0, "end_s": 75.0, "hype": 7}
    ]


def test_find_highlights_index_by_source_recording(tmp_path):
    base = tmp_path / "highlights" / "League of Legends"
    for sess, rec in (("s1", "other.mp4"), ("s2", ASSET["filename"])):
        d = base / sess
        d.mkdir(parents=True)
        (d / "index.json").write_text(json.dumps({"source_recording": rec, "clips": []}))
    found = catalog.find_highlights_index(tmp_path, ASSET["filename"])
    assert found == base / "s2" / "index.json"
    assert catalog.find_highlights_index(tmp_path, "nope.mp4") is None


def test_pool_index_rewrites_asset_ids():
    index = [
        {"asset_id": "a1", "play_id": "p08", "type": "teamfight", "rank": 2, "file": "a1_p08.mp4"},
        {"asset_id": "zz", "play_id": "p01", "type": "closeout", "rank": 1, "file": "zz_p01.mp4"},
    ]
    out = catalog.pool_index_with_stems(index, {"a1": "League of Legends_11-28-2026_18-17-9-133"})
    assert out == [
        {
            "recording": "League of Legends_11-28-2026_18-17-9-133",
            "play_id": "p08",
            "type": "teamfight",
            "rank": 2,
        }
    ]
    assert "asset_id" not in json.dumps(out)


def test_digest_catalog_keeps_safe_fields_only():
    # review finding 4: `voice` is an LLM paraphrase of the owner's speech when
    # the publish ran with paraphrase, `critic` is VLM prose: neither travels
    digest = {
        "version": 3,
        "game": "league",
        "round": "r1",
        "built_at": "t",
        "asset_id": "uuid",
        "lane": {"opponent_champion": "Lulu"},
        "commentary": [{"ref": "1m", "voice": "he said something", "energy": "calm"}],
        "clips": [
            {
                "ref": "1m18s",
                "event": "kill",
                "start_s": 78.0,
                "end_s": 90.0,
                "panel": {"gaming_quality": None, "hook_verdict": "weak", "include_p": 0.78},
                "critic": "the VLM thinks this is a clean kill",
                "voice": "paraphrased owner speech",
                "copy": {"hook": "text"},
                "drive": "1abc",
                "events": [{"type": "kill", "t_in_clip": 6.0, "actors": ["you (Corki)"]}],
                "game_state": {"game_time_s": 95.0, "level": 2},
                "energy": "calm",
                "match_confidence": "high",
                "play_id": "p3",
            }
        ],
    }
    out = catalog.digest_catalog(digest)
    assert out == {
        "version": 3,
        "game": "league",
        "round": "r1",
        "built_at": "t",
        "lane": {"opponent_champion": "Lulu"},
        "clips": [
            {
                "ref": "1m18s",
                "event": "kill",
                "start_s": 78.0,
                "end_s": 90.0,
                "panel": {"gaming_quality": None, "hook_verdict": "weak", "include_p": 0.78},
                "events": [{"type": "kill", "t_in_clip": 6.0, "actors": ["you (Corki)"]}],
                "game_state": {"game_time_s": 95.0, "level": 2},
                "energy": "calm",
                "match_confidence": "high",
                "play_id": "p3",
            }
        ],
    }
    text = json.dumps(out)
    for bad in ("paraphrased", "VLM", "commentary", "uuid", "1abc", 'hook": "text'):
        assert bad not in text


def test_pool_index_drops_file_name_with_asset_id():
    # review finding 9 (D3): the clip file name carries the asset uuid
    out = catalog.pool_index_with_stems(
        [{"asset_id": "a1", "play_id": "p1", "type": "teamfight", "rank": 1, "file": "a1_p1.mp4"}],
        {"a1": "REC"},
    )
    assert out == [{"recording": "REC", "play_id": "p1", "type": "teamfight", "rank": 1}]


def test_merge_pool_keeps_other_machines_entries():
    # review finding 2: pushes from two machines must add, never erase
    repo = [
        {"recording": "OTHER", "play_id": "p1", "type": "closeout", "rank": 3},
        {"recording": "REC", "play_id": "p1", "type": "teamfight", "rank": 9},
    ]
    mine = [{"recording": "REC", "play_id": "p1", "type": "teamfight", "rank": 1}]
    assert catalog.merge_pool(repo, mine) == [
        {"recording": "OTHER", "play_id": "p1", "type": "closeout", "rank": 3},
        {"recording": "REC", "play_id": "p1", "type": "teamfight", "rank": 1},
    ]
