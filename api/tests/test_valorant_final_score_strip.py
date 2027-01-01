import re

import pytest

from ai_video_editor import edits
from ai_video_editor.config import Settings, settings
from ai_video_editor.valorant import overlays
from ai_video_editor.valorant.models import Event, Kda, Round, Score, ScoreRead, Storyboard
from ai_video_editor.valorant.render import ValorantShort, add_overlays, scoreboard_cut
from ai_video_editor.valorant.rounds import parse_events


def board(**kw):
    data = dict(
        asset_id="test",
        duration_s=220,
        ocr=True,
        won=True,
        events=[Event(type="victory", t_s=119.5)],
        rounds=[
            Round(
                id="1",
                number=1,
                start_s=0,
                end_s=100,
                score=Score(ally=11, enemy=7),
                result="won",
                kda_before=Kda(kills=2),
            ),
            Round(
                id="2",
                number=2,
                start_s=100,
                end_s=116,
                score=Score(ally=12, enemy=7),
                kda_before=Kda(kills=3),
            ),
        ],
    )
    data.update(kw)
    return Storyboard(**data)


def seconds(s):
    h, m, sec = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


def events(doc, style=None):
    out = []
    for line in doc.splitlines():
        if line.startswith("Dialogue:"):
            f = line.split(",", 9)
            if style is None or f[3] == style:
                out.append((seconds(f[1]), seconds(f[2]), f[3], re.sub(r"\{.*?\}", "", f[9])))
    return out


def scores(doc):
    return [(a, b, text) for a, b, _, text in events(doc, "Strip") if " - " in text]


def render(tmp_path, b, start, end):
    out = tmp_path / "clip.mp4"
    graph = add_overlays("[0:v]null[out]", ValorantShort(board=b, strip=True), start, end, str(out))
    return graph, (tmp_path / "clip.score.ass").read_text()


@pytest.mark.parametrize("final", [None, ScoreRead(t_s=119.0, score=Score(ally=13, enemy=7))])
def test_final_segment_updates_at_win_banner(tmp_path, monkeypatch, final):
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", True)
    graph, doc = render(tmp_path, board(final_score=final), 111.5, 123.5)
    at = 8.0 if final is None else 7.5
    shown = scores(doc)
    assert shown[0] == (0.0, 4.5, "12 - 7")
    assert all(text == "12 - 7" for a, b, text in shown if b <= at)
    assert [(a, b, text) for a, b, text in shown if a >= at] == [(at, 12.0, "13 - 7")]
    assert [(a, b) for a, b, _, _ in events(doc, "Panel")] == [(0.0, 12.0)]
    assert sum(b - a for a, b, _ in shown) == 12.0
    assert "valhud" not in graph


def test_missing_kda_shows_known_score_on_post_match_segment(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", True)
    b = board(final_score=ScoreRead(t_s=116, score=Score(ally=13, enemy=7)))
    b.rounds[-1].kda_before = None
    graph, doc = render(tmp_path, b, 120, 128)
    assert scores(doc) == [(0.0, 8.0, "13 - 7")]
    assert "K/D/A" not in doc
    assert "valhud" not in graph
    assert "pos(360," in doc

    b.rounds[0].kda_before = None
    _, doc = render(tmp_path, b, 10, 20)
    assert scores(doc) == [(0.0, 10.0, "11 - 7")]
    assert "K/D/A" not in doc


@pytest.mark.parametrize("kind", ["no rounds", "unknown round", "unknown post match"])
def test_unknown_score_hides_strip(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", True)
    b = board(won=False, events=[])
    if kind == "no rounds":
        b.rounds = []
        start, end = 10, 20
    elif kind == "unknown round":
        b.rounds[0].score = None
        start, end = 10, 20
    else:
        start, end = 116, 124
        b.rounds[0].score = None
        b.rounds[1].score = None
    graph, doc = render(tmp_path, b, start, end)
    assert events(doc) == []
    assert "valhud" not in graph
    assert "vallive" not in graph
    assert graph.endswith("[out]")


def test_panel_only_covers_intervals_with_a_known_score():
    b = board()
    b.rounds[0].score = None
    doc = overlays.strip_ass(b, 95, 105, final_score_fix=True)
    assert [(a, e) for a, e, _, _ in events(doc, "Panel")] == [(5.0, 10.0)]
    assert scores(doc) == [(5.0, 10.0, "12 - 7")]


@pytest.mark.parametrize("start,end", [(110, 117), (116, 119), (116, 119.5), (101, 110)])
def test_clip_without_recorded_finish_keeps_pre_final_score(start, end):
    for final in (None, ScoreRead(t_s=119.5, score=Score(ally=13, enemy=7))):
        doc = overlays.strip_ass(board(final_score=final), start, end, final_score_fix=True)
        shown = scores(doc)
        assert shown and all(text == "12 - 7" for _, _, text in shown)
        assert shown[0][0] == 0
        assert shown[-1][1] == end - start


@pytest.mark.parametrize("kind,final", [("victory", "13 - 7"), ("defeat", "12 - 8")])
def test_clip_switches_only_at_recorded_finish(kind, final):
    b = board(won=kind == "victory", events=[Event(type=kind, t_s=119.5)])
    shown = scores(overlays.strip_ass(b, 117, 122, final_score_fix=True))
    assert shown == [(0.0, 2.5, "12 - 7"), (2.5, 5.0, final)]
    after = scores(overlays.strip_ass(b, 120, 122, final_score_fix=True))
    assert after == [(0.0, 2.0, final)]


def test_middle_of_final_round_does_not_reveal_final_score():
    doc = overlays.strip_ass(board(), 101, 110, final_score_fix=True)
    assert scores(doc) == [(0.0, 9.0, "12 - 7")]


def test_default_off_preserves_existing_strip(tmp_path):
    assert Settings.model_fields["valorant_final_score_fix_enabled"].default is False
    assert settings.valorant_final_score_fix_enabled is False
    b = board()
    graph, doc = render(tmp_path, b, 111.5, 123.5)
    assert "13 - 7" not in scores_text(doc)
    assert "valhud" not in graph

    graph, doc = render(tmp_path, b, 116, 124)
    assert "valhud" in graph
    assert len(events(doc, "Panel")) == 1
    assert scores(doc) == []


def scores_text(doc):
    return " | ".join(text for _, _, text in scores(doc))


def test_defeat_updates_to_recorded_final_score():
    b = board(
        won=False,
        events=[Event(type="defeat", t_s=118)],
        final_score=ScoreRead(t_s=119, score=Score(ally=12, enemy=13)),
    )
    doc = overlays.strip_ass(b, 112, 122, final_score_fix=True)
    assert scores(doc)[-1] == (6.0, 10.0, "12 - 13")


@pytest.mark.parametrize("enabled", [False, True])
def test_parsed_loss_without_stored_final_score(tmp_path, monkeypatch, enabled):
    from ai_video_editor.valorant import understand

    items = [
        {"type": "kill", "t_s": 110},
        {"type": "defeat", "t_s": 119.5},
    ]
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", enabled)
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    monkeypatch.setattr(understand, "find_events", lambda *args: {"items": items})
    analyzed = understand.understand_game("loss", duration_s=130)
    assert [e.type for e in analyzed.events] == ["kill"]
    assert analyzed.strip_defeat_s == (119.5 if enabled else None)
    loaded = understand.load_storyboard("loss")
    assert loaded == analyzed
    saved = understand.storyboard_path("loss").read_text()
    assert ("strip_defeat_s" in saved) == enabled

    b = board(
        won=False,
        final_score=None,
        events=[Event(type="kill", t_s=110)],
        strip_defeat_s=loaded.strip_defeat_s,
    )
    b.rounds[-1].score = Score(ally=12, enemy=12)
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", True)
    _, doc = render(tmp_path, b, 117, 122)
    if enabled:
        assert scores(doc) == [(0.0, 2.5, "12 - 12"), (2.5, 5.0, "12 - 13")]
    else:
        assert all(text == "12 - 12" for _, _, text in scores(doc))

    # Rendering an analyzed board with the flag off retains the legacy strip.
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", False)
    _, old = render(tmp_path, b, 117, 122)
    clean = b.model_copy(update={"strip_defeat_s": None})
    assert old == overlays.strip_ass(clean, 117, 122, font=font_name())


def font_name():

    from ai_video_editor.caption_ass_wire import fonts_dir_and_family

    return fonts_dir_and_family()[1]


def test_parse_defeat_is_opt_in():
    items = [{"type": "defeat", "t_s": 10}]
    assert parse_events(items) == []
    assert parse_events(items, include_defeat=True) == [Event(type="defeat", t_s=10)]


def test_gap_between_rounds_keeps_last_known_score():
    b = board()
    b.rounds[0].end_s = 90
    doc = overlays.strip_ass(b, 88, 102, final_score_fix=True)
    shown = scores(doc)
    assert all(text == ("11 - 7" if start < 12 else "12 - 7") for start, _, text in shown)
    assert sum(end - start for start, end, _ in shown) == 14
    assert [(start, end) for start, end, _, _ in events(doc, "Panel")] == [(0.0, 14.0)]


@pytest.mark.parametrize(
    "number,initial,expected",
    [(1, 0, "0 - 0"), (8, 5, None), (1, 5, None)],
)
def test_before_first_round(number, initial, expected):
    b = board()
    b.rounds[0].start_s = 5
    b.rounds[0].number = number
    b.rounds[0].score = Score(ally=initial, enemy=0)
    shown = scores(overlays.strip_ass(b, 0, 5, final_score_fix=True))
    assert [text for _, _, text in shown] == ([expected] if expected else [])


@pytest.mark.parametrize("enabled", [False, True])
def test_unknown_score_with_known_kda_does_not_crop_game_scoreboard(tmp_path, monkeypatch, enabled):
    monkeypatch.setattr(settings, "valorant_final_score_fix_enabled", enabled)
    b = board()
    b.rounds[0].score = None
    assert b.rounds[0].kda_before is not None
    short = ValorantShort(board=b, strip=True)

    class CapturedError(Exception):
        pass

    graphs = []

    def capture(*args, **kwargs):
        graphs.append(kwargs["hud_graph"])
        raise CapturedError

    monkeypatch.setattr(edits, "build_hud_aspect_filter_complex", capture)
    with pytest.raises(CapturedError):
        edits._apply_with_hud(
            str(tmp_path / "in.mp4"),
            str(tmp_path / "out.mp4"),
            start=10,
            end=20,
            effect_vf="",
            game="valorant",
            valorant=short,
        )

    if enabled:
        assert scoreboard_cut(short, (10, 20)) == 0
        assert graphs == [edits.plain_hud_9x16(0)]
        _, doc = render(tmp_path, b, 10, 20)
        assert events(doc) == []
    else:
        assert scoreboard_cut(short, (10, 20)) > 0
        assert graphs == [edits.plain_hud_9x16(scoreboard_cut(short))]

    known = board()
    assert scoreboard_cut(ValorantShort(board=known, strip=True), (10, 20)) > 0


@pytest.mark.parametrize("kind", ["victory", "defeat", "stored defeat"])
@pytest.mark.parametrize("read_before_event", [True, False])
def test_switch_uses_earlier_of_stored_read_and_finish_event(kind, read_before_event):
    read_t = 117.0 if read_before_event else 120.0
    event_t = 119.5
    score = Score(ally=13, enemy=7) if kind == "victory" else Score(ally=12, enemy=13)
    b = board(final_score=ScoreRead(t_s=read_t, score=score))
    if kind == "stored defeat":
        b.won = False
        b.events = []
        b.strip_defeat_s = event_t
    else:
        b.won = kind == "victory"
        b.events = [Event(type=kind, t_s=event_t)]
    at = min(read_t, event_t)
    expected = f"{score.ally} - {score.enemy}"

    shown = scores(overlays.strip_ass(b, 116, 122, final_score_fix=True))
    assert shown == [(0.0, at - 116, "12 - 7"), (at - 116, 6.0, expected)]

    before = scores(overlays.strip_ass(b, 115, at, final_score_fix=True))
    assert before and all(text == "12 - 7" for _, _, text in before)
    assert before[-1][1] == at - 115
