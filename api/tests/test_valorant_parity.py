"""Valorant parity pipeline: explicit storage, windows, captions and renders.
Every transcript here is synthetic."""

import json
import logging
import sqlite3
from itertools import pairwise

import pytest

from ai_video_editor.config import Settings, settings
from ai_video_editor.valorant import cli, ingest, parity, pipeline
from ai_video_editor.valorant.models import Event, Kill, Outcome, Round, Storyboard
from ai_video_editor.valorant.plays import rank_plays
from ai_video_editor.valorant.understand import StoryboardError, save_storyboard


@pytest.fixture
def store(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    db = ws / "test.db"
    monkeypatch.setenv("WORKSPACE_DIR", str(ws))
    monkeypatch.setenv("DATABASE_PATH", str(db))
    monkeypatch.setattr(settings, "workspace_dir", ws)
    monkeypatch.setattr(settings, "database_path", db)
    video = tmp_path / "synthetic.mp4"
    video.write_bytes(b"synthetic video")
    return ingest.Storage(ws, db), video


def _rows(db, sql):
    with sqlite3.connect(db) as c:
        return c.execute(sql).fetchall()


@pytest.mark.parametrize(
    "missing", [("WORKSPACE_DIR",), ("DATABASE_PATH",), ("WORKSPACE_DIR", "DATABASE_PATH")]
)
def test_ingest_refuses_to_fall_back(tmp_path, monkeypatch, missing):
    fallback_ws = tmp_path / "fallback"
    fallback_db = tmp_path / "fallback.db"
    monkeypatch.setattr(settings, "workspace_dir", fallback_ws)
    monkeypatch.setattr(settings, "database_path", fallback_db)
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "explicit"))
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "explicit" / "x.db"))
    for name in missing:
        monkeypatch.delenv(name, raising=False)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr(settings, "valorant_parity_enabled", True)

    def never(*a, **k):
        raise AssertionError("must not open a database")

    monkeypatch.setattr(ingest.sqlite3, "connect", never)
    with pytest.raises(StoryboardError, match="refusing to fall back"):
        ingest.register_asset("a1", str(video), probe=lambda p: 10.0)
    with pytest.raises(StoryboardError, match="refusing to fall back"):
        ingest.ensure_transcript("a1", str(video), transcribe=lambda p: [])
    with pytest.raises(StoryboardError, match="refusing to fall back"):
        pipeline.run_pipeline("a1", str(video), render=False)
    assert cli.main(["--asset", "a1", "--pipeline"]) == 1
    assert not fallback_db.exists() and not fallback_ws.exists()
    assert not (tmp_path / "explicit").exists()


def test_register_and_transcribe_are_idempotent(store):
    target, video = store
    for _ in range(2):
        assert ingest.register_asset("a1", str(video), probe=lambda p: 12.0) == "a1"
    assert _rows(target.database, "select id, game, duration_seconds from assets") == [
        ("a1", "Valorant", 12.0)
    ]
    calls = []

    def fake(path):
        calls.append(path)
        return [
            {
                "start_seconds": 1.0,
                "end_seconds": 2.0,
                "text": "synthetic sentence",
                "words": [{"word": "synthetic", "start": 1.0, "end": 1.5}],
            }
        ]

    assert ingest.ensure_transcript("a1", str(video), transcribe=fake) is True
    assert ingest.ensure_transcript("a1", str(video), transcribe=fake) is False
    assert len(calls) == 1
    rows = ingest.owner_segments("a1")
    assert [r["text"] for r in rows] == ["synthetic sentence"]
    assert rows[0]["speaker"] == "owner"

    other = video.with_name("other.mp4")
    other.write_bytes(b"other")
    with pytest.raises(StoryboardError, match="another recording"):
        ingest.register_asset("a1", str(other), probe=lambda p: 1.0)
    with pytest.raises(StoryboardError, match="already registered"):
        ingest.register_asset("a2", str(video), probe=lambda p: 1.0)


def test_existing_unknown_database_is_not_altered(store):
    target, video = store
    with sqlite3.connect(target.database) as c:
        c.execute("create table unrelated (x)")
    with pytest.raises(StoryboardError, match="refusing to change its schema"):
        ingest.register_asset("a1", str(video), probe=lambda p: 1.0)
    assert _rows(target.database, "select name from sqlite_master where type='table'") == [
        ("unrelated",)
    ]


def test_model_falls_back_to_cache(monkeypatch):
    monkeypatch.setattr(settings, "valorant_parity_whisper_model", "")
    monkeypatch.setattr(settings, "whisper_model", "base")
    monkeypatch.setattr(ingest, "_cached", lambda n: "/cache/small" if n == "small.en" else None)
    assert ingest.choose_model() == ("small.en", "/cache/small")
    monkeypatch.setattr(settings, "valorant_parity_whisper_model", "tiny")
    monkeypatch.setattr(ingest, "_cached", lambda n: f"/cache/{n}")
    assert ingest.choose_model() == ("tiny", "/cache/tiny")
    monkeypatch.setattr(ingest, "_cached", lambda n: None)
    with pytest.raises(StoryboardError, match="no other cached model"):
        ingest.choose_model()


def _round(i, start, end, kills, **kw):
    kw.setdefault("number_exact", True)
    return Round(
        id=f"r{i:02d}", number=i, start_s=start, end_s=end, kills=[Kill(t_s=t) for t in kills], **kw
    )


def _board():
    rounds = []
    for i in range(10):
        a = i * 100.0
        rounds.append(_round(i + 1, a, a + 100.0, [a + 20, a + 24, a + 28], result="won"))
    rounds[0].end_s = 104.0  # overlapping stored boundary
    rounds[1].kills = [Kill(t_s=196.0), Kill(t_s=198.0), Kill(t_s=200.3)]
    rounds[1].outcome = Outcome(clutch=True, clutch_size=1, clutch_s=200.3)
    rounds[-1].kills = [Kill(t_s=950.0, knife=True)]
    rounds[-1].match_point = True
    rounds.append(_round(11, 1000.0, 1100.0, [1010.0]))
    return Storyboard(
        asset_id="a1",
        duration_s=1100.0,
        won=True,
        ocr=True,
        events=[Event(type="victory", t_s=1090.0)],
        rounds=rounds,
    )


def test_boundaries_windows_and_lengths():
    board = parity.repair_rounds(_board(), cap=1091.0)
    for a, b in pairwise(board.rounds):
        assert a.end_s <= b.start_s
    for r in board.rounds:
        c = parity.tight_cut(r, board, 1091.0)
        r.window = c.as_round().window if c else None
        if c:
            assert r.start_s <= c.start < c.end <= r.end_s
            assert c.end <= 1091.0
            assert 2.0 - 1e-6 <= c.first - c.start <= 4.0 + 1e-6
    assert board.rounds[1].window.end_s >= 201.8
    ranked = rank_plays(board.rounds)
    cuts = parity.montage_cuts(board, ranked, 1091.0)
    total = sum(c.length for c in cuts)
    assert 60.0 <= total <= 90.0
    for a, b in pairwise(cuts):
        assert a.end <= b.start
    assert "r11" not in {c.round.id for c in cuts}  # an isolated single kill
    story = parity.story_cut(board, ranked, 1091.0)
    assert story is not None and 15 <= story.length <= 20


def test_montage_trims_and_drops_lowest_ranked():
    board = Storyboard(
        asset_id="a1",
        duration_s=1000,
        rounds=[
            _round(
                i + 1, i * 100.0, (i + 1) * 100.0, [i * 100.0 + 20, i * 100.0 + 30, i * 100.0 + 38]
            )
            for i in range(5)
        ],
    )
    board.rounds[0].kills = [Kill(t_s=20), Kill(t_s=40)]
    for r, rank in zip(board.rounds, range(1, 6), strict=True):
        r.rank = rank
    ranked = list(board.rounds)
    cuts = parity.montage_cuts(board, ranked)
    assert sum(c.length for c in cuts) <= 90.0


def _seg(a, b, text, speaker="owner"):
    return {"start_seconds": a, "end_seconds": b, "text": text, "speaker": speaker, "words": []}


def test_captions_are_one_paraphrase_from_owner_only():
    board = parity.repair_rounds(_board(), 1091.0)
    c = parity.tight_cut(board.rounds[2], board, 1091.0)
    teammate = _seg(218, 219, "haha this synthetic joke", speaker=None)
    assert parity.key_caption([teammate], [c]) == []
    owner = _seg(221, 222.5, "oh no synthetic trouble")
    caps = parity.key_caption([teammate, owner, _seg(225, 226, "lol")], [c])
    assert len(caps) == 1
    assert caps[0]["text"] not in (owner["text"], "lol")
    assert caps[0]["words"][0]["start"] >= c.start
    assert all(w["end"] > w["start"] for w in caps[0]["words"])


def test_funny_cut_uses_owner_reactions():
    board = _board()
    assert parity.funny_cut(board, [_seg(300, 301, "ordinary line")], None) is None
    segs = [
        _seg(320, 321, "I am trolling"),
        _seg(330, 331, "my bad"),
        _seg(335, 336, "haha"),
        _seg(700, 701, "lol lol", speaker=None),
    ]
    c = parity.funny_cut(board, segs, 1091.0)
    assert c is not None and c.start <= 320 and 30 <= c.length <= 40


def test_sfx_limits_and_missing_files(tmp_path, monkeypatch, caplog):
    board = parity.repair_rounds(_board(), 1091.0)
    cuts = [parity.tight_cut(r, board, 1091.0) for r in board.rounds[:10]]
    beats = parity.plan_beats(cuts)
    assert 0 < sum(b.kind == "kaching" for b in beats) <= 3
    assert any(b.kind == "wow" for b in beats)
    for a, b in pairwise(sorted(x.at_s for x in beats)):
        assert b - a >= 2.0
    monkeypatch.setattr(settings, "valorant_parity_kaching_path", str(tmp_path / "missing.wav"))
    monkeypatch.setattr(settings, "valorant_parity_wow_path", "")
    assert parity.prepare_sfx(tmp_path) == {}
    assert "skipping" in caplog.text


def test_detect_knives_only_when_confident():
    board = _board()
    board.rounds[9].kills[0].knife = False
    found = parity.detect_knives(board, "v", reader=lambda v, t: 2 if t == 950.0 else 1)
    assert found == [950.0]
    assert board.rounds[9].outcome.knife
    assert not any(k.knife for r in board.rounds[:9] for k in r.kills)


def test_final_window_stops_before_victory():
    r = _round(1, 0, 100, [88.0])
    board = Storyboard(
        asset_id="a1", duration_s=120, won=True, rounds=[r], events=[Event(type="victory", t_s=89)]
    )
    parity.repair_rounds(board, 90.2)
    c = parity.tight_cut(r, board, 90.2)
    assert c.end == pytest.approx(90.2)
    assert parity.align_30(c).end <= 90.2


def test_full_parity_pipeline(store, monkeypatch, caplog):
    target, video = store
    monkeypatch.setattr(settings, "valorant_parity_enabled", True)
    monkeypatch.setattr(settings, "valorant_comms_safe_audio_enabled", True)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    monkeypatch.setattr(settings, "valorant_parity_kaching_path", "")
    monkeypatch.setattr(settings, "valorant_parity_wow_path", "")
    board = _board()
    save_storyboard(board)
    monkeypatch.setattr(parity, "detect_knives", lambda b, v: [])
    monkeypatch.setattr(parity, "victory_cap", lambda b, v: 1091.0)
    synthetic = [_seg(521, 522, "I am trolling"), _seg(530, 531, "my bad")]
    monkeypatch.setattr(ingest, "local_transcribe", lambda v: synthetic)
    monkeypatch.setattr("ai_video_editor.candidates.mic_track._probe_duration", lambda p: 1100.0)
    rendered = []

    def fake_render(board, picks, video, out, mutes, **kw):
        rendered.append((out.name, kw))
        out.write_bytes(b"fake")

    def fake_loud(src, out, duration):
        out.write_bytes(src.read_bytes())
        return -14.0

    monkeypatch.setattr(pipeline, "render_montage", fake_render)
    monkeypatch.setattr(parity, "loudness", fake_loud)
    res = pipeline.run_pipeline("a1", str(video))
    assert [n for n, _ in rendered] == [
        "a1-montage.joined.mp4",
        "a1-story.joined.mp4",
        "a1-funny.joined.mp4",
    ]
    assert res.output.name == "a1-montage.mp4"
    assert [p.name for p in res.extra_outputs] == ["a1-story.mp4", "a1-funny.mp4"]
    report = json.loads((target.workspace / "valorant" / "a1-parity.json").read_text())
    assert set(report["renders"]) == {"montage", "story", "funny"}
    assert "I am trolling" not in json.dumps(report)
    for _, kw in rendered:
        assert len(kw["captions"]) <= 1
        assert kw["parity"]["title"]["title_seconds"] == 4.0
    assert settings.shorts_callout_polish_enabled is False


def test_parity_render_sets_vertical_30fps(store, monkeypatch, tmp_path):
    from ai_video_editor import compile as compile_
    from ai_video_editor import edits

    board = parity.repair_rounds(_board(), 1091)
    picks = [parity.tight_cut(board.rounds[2], board, 1091).as_round()]
    seen = []

    def apply(video, part, **kw):
        seen.append(kw["valorant"])
        return True, None

    monkeypatch.setattr(edits, "apply_short_overlays", apply)
    monkeypatch.setattr(compile_, "_concat", lambda parts, out: (True, None))
    pipeline.render_montage(
        board, picks, "v", tmp_path / "o.mp4", [], parity={"sfx": [], "title": {}}
    )
    assert (seen[0].height, seen[0].fps) == (1920, 30)
    pipeline.render_montage(board, picks, "v", tmp_path / "p.mp4", [])
    assert (seen[1].height, seen[1].fps) == (1280, None)


def test_parity_flag_default_off():
    assert Settings.model_fields["valorant_parity_enabled"].default is False


def test_montage_and_story_end_through_victory(monkeypatch):
    from types import SimpleNamespace

    r = _round(1, 3000, 3057, [3050.0, 3055.6], result="won", match_point=True)
    board = Storyboard(
        asset_id="a1",
        duration_s=3078,
        won=True,
        rounds=[r],
        events=[Event(type="victory", t_s=3058.2)],
    )
    shots = [(round(3057.7 + i / 10, 2), SimpleNamespace(t=3057.7 + i / 10)) for i in range(65)]
    monkeypatch.setattr(parity, "frames", lambda *a, **k: shots)
    monkeypatch.setattr(parity, "_victory_words", lambda im: im.t >= 3059.8 - 1e-6)
    monkeypatch.setattr(parity, "_banner_share", lambda im: 0.4 if im.t >= 3059.8 - 1e-6 else 0)
    cap = parity.victory_cap(board, "v")
    assert cap == pytest.approx(3061.1)
    parity.repair_rounds(board, cap)
    for rr in board.rounds:
        c = parity.tight_cut(rr, board, cap)
        rr.window = c.as_round().window if c else None
    ranked = rank_plays(board.rounds)
    montage = parity.montage_cuts(board, ranked, cap)
    story = parity.story_cut(board, ranked, cap)
    assert montage and montage[-1].end == pytest.approx(3061.1)
    assert story is not None and story.end == pytest.approx(3061.1)
    assert story.end <= 3062.0


def test_funny_ends_after_round_result_before_buy_phase(monkeypatch):
    r1 = _round(1, 100, 170, [150.0, 160.0], result="won")
    r2 = _round(2, 170, 270, [], result="lost")
    board = Storyboard(asset_id="a1", duration_s=270, rounds=[r1, r2])
    funny = [_seg(150, 151, "I am trolling"), _seg(164, 165, "my bad")]
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (171.0, 177.0))

    c = parity.funny_cut(board, funny, None, video="v")
    assert c is not None and c.end == pytest.approx(172.5)
    assert 30 <= c.length <= 40

    spoken = [*funny, _seg(172.6, 174.8, "synthetic follow-up")]
    c = parity.funny_cut(board, spoken, None, video="v")
    assert c is not None and c.end == pytest.approx(174.8)

    into_buy = [*funny, _seg(173.5, 179.0, "synthetic long line")]
    c = parity.funny_cut(board, into_buy, None, video="v")
    assert c is not None and c.end <= 176.9
    assert c.round.id == "r01"


def test_funny_devops_probe_excludes_buy_phase_and_keeps_live_reaction(monkeypatch):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 101, [], result="won"),
            _round(2, 101, 201, [], result="won"),
            _round(3, 201, 300, [], result="won"),
        ],
    )
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (b, b + 7.0))
    probe = [_seg(112, 113, "I am trolling"), _seg(116, 117, "my bad")]
    # DevOps's 112 s and 116 s reactions are in round 2's buy phase.
    assert parity.funny_cut(board, probe, None, video="v") is None

    previous = _seg(90, 91, "my bad")
    c = parity.funny_cut(board, [previous, *probe], None, video="v")
    assert c is not None and c.round.id == "r01"
    assert c.start <= 90 and c.end >= 91

    live = [_seg(132, 133, "I am trolling"), _seg(136, 137, "my bad")]
    c = parity.funny_cut(board, [*probe, *live], None, video="v")
    assert c is not None and c.round.id == "r02"
    assert all(c.start <= q["start_seconds"] and q["end_seconds"] <= c.end for q in live)


def test_funny_buy_phase_chatter_does_not_beat_previous_live_play(monkeypatch):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [75.0, 90.0], result="won"),
            _round(2, 100, 200, [], result="won"),
            _round(3, 200, 300, [], result="won"),
        ],
    )
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (b + 1.0, b + 7.0))
    live = [_seg(76, 77, "my bad"), _seg(91, 92, "my bad")]
    chatter = [
        _seg(103, 104, "haha"),
        _seg(107, 108, "I am trolling"),
        _seg(111, 112, "haha"),
        _seg(115, 116, "I am trolling"),
        _seg(125, 126, "haha"),
    ]
    c = parity.funny_cut(board, [*live, *chatter], None, video="v")
    assert c is not None and c.round.id == "r01"
    assert c.end <= 106.7
    assert all(c.start <= q["start_seconds"] and q["end_seconds"] <= c.end for q in live)

    tail = _seg(101, 101.8, "haha")
    c = parity.funny_cut(board, [live[1], tail, *chatter], None, video="v")
    assert c is not None and c.round.id == "r01"
    assert c.start <= 91 and c.end >= 101.8


@pytest.mark.parametrize(
    "times,round_id",
    [
        ([31.0, 40.0, 50.0], "r01"),
        ([65.0, 72.0, 98.0], "r01"),
        ([67.0, 80.0, 101.0], "r01"),
        ([136.0, 150.0, 168.0], "r02"),
    ],
)
def test_funny_clip_contains_all_scored_live_reactions(monkeypatch, times, round_id):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
            _round(3, 200, 300, [], result="won"),
        ],
    )
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (b, b + 7.0))
    reactions = [_seg(t, t + 1.0, "I am trolling") for t in times]
    c = parity.funny_cut(board, reactions, 250.0, video="v")
    assert c is not None and c.round.id == round_id
    assert all(c.start <= q["start_seconds"] and q["end_seconds"] <= c.end for q in reactions)
    assert c.end <= c.round.end_s + 2.0
    assert c.end <= 250.0


@pytest.mark.parametrize("cap", [206.0, None])
def test_funny_reaction_after_last_round_end_attaches_to_last_round(cap):
    board = Storyboard(
        asset_id="a1",
        duration_s=220,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
        ],
    )
    c = parity.funny_cut(board, [_seg(201, 202, "I am trolling")], cap)
    assert c is not None and c.round.id == "r02"
    assert c.start <= 201 and c.end >= 202


def test_funny_nonfinal_round_is_clamped_to_victory_cap(monkeypatch):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
        ],
    )
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (101.0, 107.0))
    c = parity.funny_cut(board, [_seg(90, 91, "I am trolling")], 101.5, video="v")
    assert c is not None and c.round.id == "r01"
    assert c.start <= 90 and c.end == pytest.approx(101.5)


def test_no_render_skips_funny_ocr(store, monkeypatch):
    _, video = store
    monkeypatch.setattr(settings, "valorant_parity_enabled", True)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    save_storyboard(_board())
    monkeypatch.setattr(parity, "detect_knives", lambda b, v: [])
    monkeypatch.setattr(parity, "victory_cap", lambda b, v: 1091.0)
    monkeypatch.setattr(ingest, "local_transcribe", lambda v: [_seg(521, 522, "I am trolling")])
    monkeypatch.setattr("ai_video_editor.candidates.mic_track._probe_duration", lambda p: 1100.0)

    def never(*a, **k):
        raise AssertionError("no-render read round banner frames")

    monkeypatch.setattr(parity, "_round_end_visual", never)
    pipeline.run_pipeline("a1", str(video), render=False)


def test_funny_long_reaction_falls_back_to_another_round():
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
        ],
    )
    segments = [_seg(40, 80, "haha"), _seg(170, 171, "my bad")]
    c = parity.funny_cut(board, segments, None)
    assert c is not None and c.round.id == "r02"
    assert c.start <= 170 and c.end > 171


def test_funny_falls_back_when_scored_round_cannot_fit_before_buy(monkeypatch):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
        ],
    )
    monkeypatch.setattr(
        parity, "_round_end_visual", lambda v, b: (b, 99.5 if b == 100 else b + 7.0)
    )
    segments = [_seg(99, 100, "haha"), _seg(170, 171, "my bad")]
    c = parity.funny_cut(board, segments, None, video="v")
    assert c is not None and c.round.id == "r02"


def test_only_long_funny_segments_keeps_montage_and_story(store, monkeypatch, caplog):
    target, video = store
    monkeypatch.setattr(settings, "valorant_parity_enabled", True)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    save_storyboard(_board())
    monkeypatch.setattr(parity, "detect_knives", lambda b, v: [])
    monkeypatch.setattr(parity, "victory_cap", lambda b, v: 1091.0)
    segments = [_seg(140, 180, "haha"), _seg(440, 480, "I am trolling")]
    monkeypatch.setattr(ingest, "local_transcribe", lambda v: segments)
    monkeypatch.setattr("ai_video_editor.candidates.mic_track._probe_duration", lambda p: 1100.0)

    pipeline.run_pipeline("a1", str(video), render=False)
    report = json.loads((target.workspace / "valorant" / "a1-parity.json").read_text())
    assert set(report["renders"]) == {"montage", "story"}
    assert "no material for the funny render; skipping" in caplog.text


def test_funny_keeps_live_reaction_at_start_of_inferred_round():
    board = Storyboard(
        asset_id="a1",
        duration_s=150,
        rounds=[_round(1, 46, 79, [50.0], number_exact=False, result="won")],
    )
    c = parity.funny_cut(board, [_seg(54, 55, "haha")], None)
    assert c is not None and c.round.id == "r01"
    assert c.start <= 54 and c.end > 55


@pytest.mark.parametrize(
    "buy,cap,limit", [(107.0, None, 104.0), (103.0, None, 102.7), (107.0, 102.5, 102.5)]
)
def test_funny_four_second_tail_respects_buy_and_victory(monkeypatch, buy, cap, limit):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[
            _round(1, 0, 100, [], result="won"),
            _round(2, 100, 200, [], result="won"),
        ],
    )
    monkeypatch.setattr(parity, "_round_end_visual", lambda v, b: (b, buy))
    tail = _seg(101.0, 101.8, "haha")
    late = _seg(103.0, 103.8, "haha")
    c = parity.funny_cut(board, [late], cap, video="v")
    if limit >= 103.8:
        assert c is not None and c.round.id == "r01"
        assert c.end >= 103.9 - 1e-6 or c.end == pytest.approx(limit)
    elif c is not None:
        assert c.end <= limit
    c = parity.funny_cut(board, [tail], cap, video="v")
    assert c is not None and c.end <= limit
    c = parity.funny_cut(board, [late], None)
    assert c is not None and c.round.id == "r01"
    assert c.start <= 103.0 and c.end > 103.8


@pytest.mark.parametrize(
    "a,b",
    [(60.0, 95.0), (60.004, 94.996), (60.006, 95.006), (30.005, 64.995)],
)
def test_funny_padding_and_rounding_stay_within_35_seconds(a, b):
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[_round(1, 0, 100, []), _round(2, 100, 200, [])],
    )
    c = parity.funny_cut(board, [_seg(a, b, "haha")], None)
    assert c is not None
    assert 0 <= c.start <= a and c.end >= b - 1e-9
    assert c.length <= 35.0 + 1e-9


def test_funny_cut_rounds_outward_and_respects_bounds():
    board = Storyboard(
        asset_id="a1",
        duration_s=300,
        rounds=[_round(1, 0, 100, []), _round(2, 100, 200, [])],
    )
    c = parity.funny_cut(board, [_seg(64.996, 99.002, "haha")], None)
    assert c is not None
    assert c.start == 64.99 and c.end >= 99.002
    assert c.length <= 35.0 + 1e-9

    # The normal window ends at 101.5 for this round; move it to a fraction.
    board.rounds[0].end_s = 100.004
    c = parity.funny_cut(board, [_seg(80.0, 81.0, "haha")], None)
    assert c is not None
    assert c.end == 101.51

    capped = parity.funny_cut(board, [_seg(80.0, 81.0, "haha")], 101.506)
    assert capped is not None and capped.end == 101.506


def test_funny_exception_keeps_montage_and_story(store, monkeypatch, caplog):
    target, video = store
    monkeypatch.setattr(settings, "valorant_parity_enabled", True)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    save_storyboard(_board())
    monkeypatch.setattr(parity, "detect_knives", lambda b, v: [])
    monkeypatch.setattr(parity, "victory_cap", lambda b, v: 1091.0)
    monkeypatch.setattr(ingest, "local_transcribe", lambda v: [_seg(340, 341, "haha")])
    monkeypatch.setattr("ai_video_editor.candidates.mic_track._probe_duration", lambda p: 1100.0)

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic funny failure")

    monkeypatch.setattr(parity, "funny_cut", fail)
    with caplog.at_level(logging.WARNING):
        pipeline.run_pipeline("a1", str(video), render=False)
    report = json.loads((target.workspace / "valorant" / "a1-parity.json").read_text())
    assert set(report["renders"]) == {"montage", "story"}
    assert any(
        r.levelno == logging.WARNING and "could not select the funny Short" in r.getMessage()
        for r in caplog.records
    )
