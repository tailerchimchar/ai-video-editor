import re

import pytest

from ai_video_editor.config import Settings, settings
from ai_video_editor.valorant import overlays
from ai_video_editor.valorant.models import Event, Kda, Round, Score, ScoreRead, Storyboard
from ai_video_editor.valorant.render import ValorantShort, add_overlays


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
    graph, doc = render(tmp_path, b, 116, 124)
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


def test_final_score_before_segment_end_when_banner_is_later():
    doc = overlays.strip_ass(board(), 110, 117, final_score_fix=True)
    assert scores(doc)[-1] == (6.9, 7.0, "13 - 7")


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
