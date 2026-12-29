"""Valorant pipeline: calibrated profile, storyboard, ranker, overlays, audio."""

import asyncio
import json
import re
from itertools import pairwise

import pytest

from ai_video_editor import edits, storage
from ai_video_editor.candidates.mic_track import AudioStream
from ai_video_editor.config import Settings, settings
from ai_video_editor.league.play_models import GameModel
from ai_video_editor.profiles import AudioLayout, load_profile
from ai_video_editor.short_overlays_wire import check_short_overlays
from ai_video_editor.valorant import audio, cli, overlays, understand
from ai_video_editor.valorant.models import Kill, Outcome, Round, RoundNote, Score, Window
from ai_video_editor.valorant.plays import play_text, rank_plays
from ai_video_editor.valorant.render import plan_short
from ai_video_editor.valorant.rounds import build_rounds, is_match_point, parse_events, side_for

FLAGS = (
    "valorant_calibrated_profile_enabled",
    "valorant_storyboard_enabled",
    "valorant_overlays_enabled",
    "valorant_comms_safe_audio_enabled",
)

ITEMS = [
    {"type": "kill", "t_s": 60.0, "data": "1"},
    {"type": "headshot", "t_s": 60.0, "data": "1"},
    {"type": "death", "t_s": 70.0, "data": "1"},
    {"type": "spike_defused", "t_s": 140.0, "data": ""},
    {"type": "kill", "t_s": 200.0, "data": "2"},
    {"type": "kill", "t_s": 205.0, "data": "3"},
    {"type": "clutch", "t_s": 205.0, "data": "2"},
    {"type": "assist", "t_s": 300.0, "data": "1"},
    {"type": "kill", "t_s": 310.0, "data": "4"},
    {"type": "victory", "t_s": 312.0, "data": ""},
]
NOTES = [
    {"number": 1, "start_s": 0, "end_s": 150, "result": "lost"},
    {"number": 2, "start_s": 150, "end_s": 250, "buy": "eco"},
    {"number": 3, "start_s": 250, "end_s": 320, "knife_kills_s": [310.2]},
]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path / "ws")
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    monkeypatch.setattr(understand, "events_for_video", lambda p: None)
    return tmp_path


def _label(tmp_path, **extra):
    path = tmp_path / "label.json"
    path.write_text(json.dumps({"duration_s": 320, "events": {"items": ITEMS}, **extra}))
    return path


def _board(tmp_path, asset="a1", notes=True):
    extra = {"rounds": NOTES} if notes else {}
    return understand.understand_game(
        asset, events_file=_label(tmp_path, **extra), first_side="attack"
    )


def test_flags_default_off():
    for flag in FLAGS:
        assert Settings.model_fields[flag].default is False


# ---------- profile ----------


def test_calibrated_regions_only_with_the_flag(monkeypatch):
    old = load_profile("Valorant")
    assert old.regions["killfeed"].x == 0.78 and "round_banner" not in old.regions
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    new = load_profile("Valorant_12-22-2026_21-24-54-284")
    assert set(old.regions) <= set(new.regions)
    assert {"round_score", "player_hud", "spike_indicator", "round_banner"} <= set(new.regions)
    assert new.regions["money_display"].y > 0.9
    assert load_profile("league").calibrated_regions == {}


# ---------- storyboard ----------


def test_inferred_rounds():
    rounds = build_rounds(parse_events(ITEMS), 320)
    assert len(rounds) == 3 and not any(r.number_exact or r.score or r.side for r in rounds)
    first, second, third = rounds
    assert first.kills[0].headshot and first.death_s == 70 and not first.outcome.defuse
    assert second.outcome.clutch and second.outcome.clutch_size == 2 and second.result == "won"
    assert second.bursts[0].size == 2
    assert third.window.end_s == 315 and third.kda_before.kills == 3


def test_notes_fill_score_side_buy_and_knife():
    notes = [RoundNote(**n) for n in NOTES]
    a, b, c = build_rounds(parse_events(ITEMS), 320, notes=notes, first_side="attack")
    assert (a.buy, a.side, a.score) == ("pistol", "attack", Score(ally=0, enemy=0))
    assert b.score == Score(ally=0, enemy=1) and b.buy == "eco"
    assert c.score == Score(ally=1, enemy=1) and c.outcome.knife
    assert "1v2 clutch" in play_text(b)


def test_sides_and_match_point():
    assert [side_for(n, "attack") for n in (1, 12, 13, 24, 25, 26)] == [
        "attack", "attack", "defense", "defense", "attack", "defense",
    ]  # fmt: skip
    assert is_match_point(Score(ally=12, enemy=9)) and is_match_point(Score(ally=14, enemy=13))
    assert not is_match_point(Score(ally=12, enemy=12)) and not is_match_point(None)


def test_no_identity_is_stored(ws):
    items = [*ITEMS, {"type": "kill", "t_s": 100.0, "data": "Someone#NA1"},
             {"type": "chat", "t_s": 5.0, "data": "Someone"}]  # fmt: skip
    notes = [{**NOTES[0], "teammate": "Someone"}]
    label = _label(ws, events={"items": items, "title": "Someone"}, rounds=notes)
    understand.understand_game("a1", events_file=label)
    assert "Someone" not in understand.storyboard_path("a1").read_text()


def test_storyboard_is_frozen_and_league_safe(ws):
    _board(ws)
    path = ws / "ws" / "plays" / "a1.json"
    assert GameModel.model_validate_json(path.read_text()).plays == []
    assert understand.understand_game("a1").rounds[1].rank == 1  # frozen, no events needed
    (ws / "ws" / "plays" / "lol.json").write_text(GameModel().model_dump_json())
    with pytest.raises(understand.StoryboardError):
        understand.understand_game("lol", events_file=_label(ws), force=True)
    with pytest.raises(understand.StoryboardError):
        understand.storyboard_path("../x")


def test_event_sources(ws, monkeypatch):
    video = ws / "v.mp4"
    with pytest.raises(understand.StoryboardError, match="no recorder events"):
        understand.find_events("a1", str(video))
    monkeypatch.setattr(storage, "client", lambda: None)
    monkeypatch.setattr(storage, "get_json", lambda *a: {"events": {"items": ITEMS}})
    understand.keep_label_events("a1", "k")
    assert len(understand.find_events("a1", str(video))["items"]) == len(ITEMS)
    (ws / "meta.json").write_text(json.dumps({"filename": "v.mp4", "events": {"items": ITEMS}}))
    assert understand.find_events("a2", str(video))["filename"] == "v.mp4"


def test_cli(ws, monkeypatch, capsys):
    argv = ["--asset", "a1", "--source", str(ws / "v.mp4"), "--events", str(_label(ws))]
    assert cli.main(argv) == 0 and "#1" in capsys.readouterr().out
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", False)
    assert cli.main(argv) == 1 and understand.FLAG in capsys.readouterr().out


# ---------- ranker ----------


def _r(i, kills=1, **kw):
    outcome = kw.pop("outcome", Outcome())
    return Round(
        id=str(i),
        number=i,
        start_s=i * 100,
        end_s=i * 100 + 90,
        outcome=outcome,
        kills=[Kill(t_s=i * 100 + k) for k in range(kills)],
        window=Window(start_s=i * 100, payoff_s=i * 100, end_s=i * 100 + 5),
        **kw,
    )


def test_rank_order():
    best_first = [
        _r(9, outcome=Outcome(clutch=True, clutch_size=3)),
        _r(8, outcome=Outcome(clutch=True, clutch_size=2)),
        _r(7, kills=3),
        _r(6, kills=2),
        _r(5, outcome=Outcome(defuse=True)),
        _r(4, outcome=Outcome(knife=True)),
        _r(3, match_point=True),
        _r(2, buy="pistol"),
        _r(1),
    ]
    quiet = Round(id="q", number=10, start_s=0, end_s=1)
    ranked = rank_plays([quiet, *reversed(best_first)])
    assert [r.id for r in ranked] == [r.id for r in best_first]
    assert ranked[0].rank == 1 and quiet.rank is None


# ---------- overlays ----------


def test_callouts_vocabulary_and_cap(ws):
    board = _board(ws)
    assert [c.text for c in overlays.callouts(board, 190, 215)] == ["ECO", "1v2", "2K"]
    board.rounds = [_r(1, kills=5, match_point=True, buy="eco",
                       outcome=Outcome(ace=True, clutch=True, clutch_size=4, clutch_s=104)),
                    _r(2, kills=4)]  # fmt: skip
    board.rounds[1].start_s, board.rounds[1].end_s = 150, 190
    board.rounds[1].kills = [Kill(t_s=160 + k) for k in range(4)]
    board.rounds[0].end_s = 150
    items = overlays.callouts(board, 100, 180)
    assert len(items) <= overlays.MAX_CALLOUTS and "ACE" in {c.text for c in items}
    assert all(re.fullmatch(r"1v[1-5]|MATCH POINT|ECO|ACE|[234]K", c.text) for c in items)
    banners = [c for c in items if c.kind == "banner"]
    assert all(a.end <= b.start for a, b in pairwise(banners))


def test_strip(ws):
    doc = overlays.strip_ass(_board(ws), 195, 210)
    assert "1/1/0" in doc and "2/1/0" in doc and "3/1/0" in doc and "K/D/A" in doc
    x, _y, w, _h = overlays.strip_rect()
    assert x * 2 + w == 720


@pytest.fixture
def cmds(monkeypatch):
    seen = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: seen.append(cmd) or (True, None))
    streams = [_s(i, n) for i, n in enumerate(("System", "Game", "Mic"))]
    monkeypatch.setattr("ai_video_editor.candidates.mic_track.probe_audio_streams",
                        lambda p: streams)  # fmt: skip
    return seen


def _s(i, name=None):
    return AudioStream(index=i, codec="aac", channels=2, title=None, handler=name)


def test_render_graph(ws, cmds):
    _board(ws)
    plan = plan_short("a1", strip=True, callouts=True, safe_audio=True, mutes=[(200, 202)])
    out = ws / "o.mp4"
    assert edits.apply_short_overlays("v.mp4", str(out), start=195, end=210, game="Valorant",
                                      kda_bar=True, valorant=plan)[0]  # fmt: skip
    cmd = cmds[0]
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "[kdasrc]" not in fc and "o.score.ass" in fc and "o.callouts.ass" in fc
    assert "[0:a:0]" not in fc and "[0:a:1]" in fc and "[0:a:2]" in fc and "[aout]" in cmd
    assert fc.count("between(t,5,7)") == 2
    assert "tpad" not in fc and "loop" not in fc


def test_live_score_when_unknown(ws, cmds, monkeypatch):
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    _board(ws, notes=False)
    plan = plan_short("a1", strip=True, callouts=False, safe_audio=False)
    edits.apply_short_overlays("v.mp4", str(ws / "o.mp4"), start=195, end=210, valorant=plan)
    fc = cmds[0][cmds[0].index("-filter_complex") + 1]
    assert "[valsrc]crop=" in fc and "0:a?" in cmds[0]


def test_checks():
    kw = dict(kda_bar=True, title=None, game="Valorant", kda_enabled=True, title_enabled=False)
    with pytest.raises(ValueError, match="not available for Valorant"):
        check_short_overlays(**kw)
    check_short_overlays(**kw, valorant_enabled=True)
    with pytest.raises(ValueError, match="VALORANT_OVERLAYS_ENABLED"):
        check_short_overlays(**kw, callouts=True)
    with pytest.raises(ValueError, match="only available"):
        check_short_overlays(**{**kw, "game": "League"}, valorant_enabled=True, callouts=True)


# ---------- audio ----------

LAYOUT = AudioLayout(system_track=1, game_track=2, mic_track=3)


def test_pick_tracks():
    assert audio.pick_tracks([_s(0, "System"), _s(1, "Game"), _s(2, "Mic")], LAYOUT) == (1, 2)
    assert audio.pick_tracks([_s(0, "Mic"), _s(1, "System"), _s(2, "Game")], LAYOUT) == (2, 0)
    assert audio.pick_tracks([_s(i, "SoundHandler") for i in range(3)], LAYOUT) == (1, 2)
    assert audio.pick_tracks([_s(0)], LAYOUT) is None
    assert audio.pick_tracks([_s(0, "System"), _s(1), _s(2)], LAYOUT) is None
    assert audio.comms_safe_filter(None, 0, 5).startswith("anullsrc")


# ---------- router ----------


def _make_valorant(asset_id):
    from ai_video_editor.database import get_db

    async def run():
        db = await get_db()
        await db.execute("UPDATE assets SET game = 'Valorant' WHERE id = ?", (asset_id,))
        await db.commit()
        await db.close()

    asyncio.run(run())


def test_router(client, asset, poll, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "hud_aspect_enabled", True)
    _make_valorant(asset["id"])
    seen = {}
    monkeypatch.setattr("ai_video_editor.routers.edits.apply_short_overlays",
                        lambda *a, **kw: seen.update(kw) or (True, None))  # fmt: skip
    body = {"asset_id": asset["id"], "start_seconds": 195, "end_seconds": 210,
            "kda_bar": True, "valorant_callouts": True}  # fmt: skip
    url = "/api/v1/edit/short_overlays"
    assert client.post(url, json=body).status_code == 400
    monkeypatch.setattr(settings, "valorant_overlays_enabled", True)
    r = client.post(url, json=body)
    assert r.status_code == 400 and "valorant-understand" in r.json()["detail"]
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    _board(tmp_path, asset["id"])
    muted = {**body, "comms_mutes": [[200, 201]]}
    assert client.post(url, json=muted).status_code == 400
    monkeypatch.setattr(settings, "valorant_comms_safe_audio_enabled", True)
    r = client.post(url, json=muted)
    assert r.status_code == 200 and poll(client, r.json()["job_id"])["status"] == "completed"
    plan = seen["valorant"]
    assert plan.strip and plan.callouts and plan.safe_audio and plan.mutes == [(200, 201)]
