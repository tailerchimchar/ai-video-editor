"""The optional weighted Valorant ranker. Synthetic rounds and fake Jev only."""

import json
import logging

import pytest
from pydantic import ValidationError

from ai_video_editor.config import Settings, ValorantRankWeights, settings
from ai_video_editor.valorant import pipeline
from ai_video_editor.valorant.models import (
    Kda,
    Kill,
    Outcome,
    Round,
    Score,
    Storyboard,
    Verdict,
    Window,
)
from ai_video_editor.valorant.plays import rank_plays
from ai_video_editor.valorant.weighted import score_rounds, uncertainty


def _r(i, kills=1, outcome=None, score=(2, 2), **kw):
    return Round(
        id=f"r{i}",
        number=i,
        number_exact=True,
        start_s=i * 100,
        end_s=i * 100 + 90,
        score=Score(ally=score[0], enemy=score[1]) if score else None,
        result="won",
        kills=[Kill(t_s=i * 100 + 5 + k) for k in range(kills)],
        outcome=outcome or Outcome(),
        kda_before=Kda(kills=0),
        kda_after=Kda(kills=kills),
        window=Window(start_s=i * 100, payoff_s=i * 100 + 5, end_s=i * 100 + 15),
        **kw,
    )


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "valorant_weighted_ranker_enabled", True)
    monkeypatch.setattr(settings, "valorant_rank_weights", ValorantRankWeights())


def _c(r):
    return score_rounds([r])[id(r)]


def _total(r):
    return sum(_c(r).values())


def test_off_by_default_keeps_the_strict_order():
    assert Settings.model_fields["valorant_weighted_ranker_enabled"].default is False
    clutch = _r(1, kills=1, outcome=Outcome(clutch=True, clutch_size=1))
    ace = _r(2, kills=5, outcome=Outcome(ace=True))
    assert rank_plays([ace, clutch]) == [clutch, ace]


def test_weighted_adds_signals_and_keeps_only_windowed_rounds(on):
    clutch = _r(1, kills=1, outcome=Outcome(clutch=True, clutch_size=1))
    ace = _r(2, kills=5, outcome=Outcome(ace=True))
    quiet = Round(id="q", number=3, start_s=300, end_s=390)
    ranked = rank_plays([clutch, quiet, ace])
    assert ranked == [ace, clutch]
    assert [r.rank for r in ranked] == [1, 2] and quiet.rank is None


@pytest.mark.parametrize(
    "better",
    [
        _r(2, outcome=Outcome(clutch=True, clutch_size=1)),
        _r(2, kills=3),
        _r(2, outcome=Outcome(ace=True)),
        _r(2, outcome=Outcome(knife=True)),
        _r(2, outcome=Outcome(defuse=True)),
    ],
)
def test_impressive_signals_raise_impressiveness(on, better):
    assert _c(better)["impressiveness"] > _c(_r(1))["impressiveness"]


def test_bigger_clutch_scores_higher(on):
    small = _r(1, outcome=Outcome(clutch=True, clutch_size=1))
    big = _r(2, outcome=Outcome(clutch=True, clutch_size=3))
    assert _total(big) > _total(small)


@pytest.mark.parametrize(
    "better",
    [
        _r(2, match_point=True),
        _r(2, buy="pistol"),
        _r(2, score=(2, 6)),
        _r(2, score=(10, 10)),
    ],
)
def test_score_context_raises_relevance(on, better):
    assert _c(better)["relevance"] > _c(_r(1))["relevance"]


def test_comeback_uses_earlier_rounds(on):
    early = _r(1, score=(1, 5))
    late = _r(2, score=(6, 6))
    assert score_rounds([early, late])[id(late)]["relevance"] > _c(late)["relevance"]


def test_uncertain_rounds_are_penalized(on):
    sure = _r(1, kills=3)
    missing = _r(2, kills=3, score=None)
    missing.result = None
    missing.number_exact = False
    conflict = _r(3, kills=3)
    conflict.kda_after = Kda(kills=1)
    assert uncertainty(sure) == 0
    assert uncertainty(missing) > 0 and uncertainty(conflict) > 0
    assert _c(conflict)["confidence"] < 0
    assert rank_plays([missing, conflict, sure])[0] is sure


def test_jev_terms_are_optional_and_separate(on):
    none = _c(_r(1))
    assert none["jev_hype"] == 0 and none["jev_funny"] == 0
    some = _c(_r(1, verdict=Verdict(funny=5)))
    assert some["jev_hype"] == 0
    assert some["jev_funny"] == settings.valorant_rank_weights.jev_funny


def test_weights_come_from_config(on, monkeypatch, tmp_path):
    knife = _r(1, outcome=Outcome(knife=True))
    triple = _r(2, kills=3)
    assert rank_plays([knife, triple])[0] is triple
    monkeypatch.setenv("VALORANT_RANK_WEIGHTS", '{"knife": 10}')
    s = Settings(outplayed_media_dir=tmp_path, workspace_dir=tmp_path, _env_file=None)
    assert s.valorant_rank_weights.knife == 10
    assert s.valorant_rank_weights.ace == ValorantRankWeights().ace
    monkeypatch.setattr(settings, "valorant_rank_weights", s.valorant_rank_weights)
    assert rank_plays([knife, triple])[0] is knife
    with pytest.raises(ValidationError):
        ValorantRankWeights(knife=-1)
    with pytest.raises(ValidationError):
        ValorantRankWeights(unknown=1)


@pytest.mark.parametrize("enabled", [False, True])
def test_pipeline_combines_fake_jev_only_when_enabled(on, monkeypatch, enabled):
    monkeypatch.setattr(settings, "valorant_weighted_ranker_enabled", enabled)
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    small = _r(1, kills=1)
    triple = _r(2, kills=2)
    board = Storyboard(asset_id="a1", duration_s=1000, rounds=[small, triple])

    def fake_judge(cache, rounds, segments, ask):
        for r in rounds:
            r.verdict = Verdict(hype=2, funny=1) if r is small else Verdict(hype=1, funny=1)

    monkeypatch.setattr(pipeline, "understand_game", lambda *a, **k: board)
    monkeypatch.setattr(pipeline, "load_segments", lambda a: [])
    monkeypatch.setattr(pipeline, "load_cache", lambda a: pipeline.AiCache(asset_id=a))
    monkeypatch.setattr(pipeline, "save_storyboard", lambda b: None)
    monkeypatch.setattr(pipeline, "_judge_all", fake_judge)
    monkeypatch.setattr(settings, "shorts_max_clips_per_short", 1)
    res = pipeline.run_pipeline("a1", "v.mp4", render=False, top=2)
    orders = [r.id for r in res.picks]
    # The response lists picks chronologically; check their ranks and the top one.
    assert orders == ["r1", "r2"]
    top = pipeline.run_pipeline("a1", "v.mp4", render=False, top=1)
    assert [r.id for r in top.picks] == (["r2"] if enabled else ["r1"])


def _settings(tmp_path, enabled):
    return Settings(
        outplayed_media_dir=tmp_path,
        workspace_dir=tmp_path,
        _env_file=None,
        valorant_weighted_ranker_enabled=enabled,
    )


@pytest.mark.parametrize("value", [-1, 100.1, True, False])
def test_weights_are_capped_and_reject_bools(value):
    with pytest.raises(ValidationError):
        ValorantRankWeights(knife=value)
    assert ValorantRankWeights(knife=100).knife == 100
    assert ValorantRankWeights(knife=0).knife == 0


@pytest.mark.parametrize("raw", ["{bad", '{"knife": true}', '{"knife": 101}', "[1, 2]"])
def test_malformed_weights_only_fail_when_enabled(monkeypatch, tmp_path, caplog, raw):
    monkeypatch.setenv("VALORANT_RANK_WEIGHTS", raw)
    with caplog.at_level(logging.WARNING):
        off = _settings(tmp_path, False)
    assert off.valorant_rank_weights == ValorantRankWeights()
    assert "invalid VALORANT_RANK_WEIGHTS" in caplog.text
    with pytest.raises(ValidationError):
        _settings(tmp_path, True)


def test_comeback_ends_two_rounds_after_recovery(on):
    scores = [(1, 4), (2, 4), (3, 4), (4, 4), (5, 4), (6, 4), (7, 4)]
    rounds = [_r(i, score=score) for i, score in enumerate(scores, 1)]
    got = score_rounds(rounds)
    w = settings.valorant_rank_weights
    bonus = [got[id(r)]["relevance"] - w.won for r in rounds]
    assert bonus == pytest.approx([0.048, 0.032, 0.016, 0.04, 0.04, 0.0, 0.0], abs=1e-4)


def test_missing_jev_verdict_gets_shortlist_mean(on, monkeypatch):
    triple = _r(1, kills=3)
    double = _r(2, kills=2)
    outside = _r(3, kills=1)
    board = Storyboard(asset_id="a1", duration_s=1000, rounds=[double, triple, outside])

    def fake_judge(cache, rounds, segments, ask):
        for r in rounds:
            if r is double:
                r.verdict = Verdict(hype=3, funny=3)

    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    monkeypatch.setattr(pipeline, "understand_game", lambda *a, **k: board)
    monkeypatch.setattr(pipeline, "load_segments", lambda a: [])
    monkeypatch.setattr(pipeline, "load_cache", lambda a: pipeline.AiCache(asset_id=a))
    monkeypatch.setattr(pipeline, "save_storyboard", lambda b: None)
    monkeypatch.setattr(pipeline, "_judge_all", fake_judge)
    res = pipeline.run_pipeline("a1", "v.mp4", render=False, top=1)
    assert [r.id for r in res.picks] == ["r1"]
    sc = score_rounds(board.rounds, shortlist=[triple, double])
    w = settings.valorant_rank_weights
    assert sc[id(triple)]["jev_hype"] == pytest.approx(w.jev_hype * 3 / 5)
    assert sc[id(triple)]["jev_funny"] == pytest.approx(w.jev_funny * 3 / 5)
    assert sc[id(outside)]["jev_hype"] == 0


def test_flag_off_golden_across_several_rounds(monkeypatch):
    from ai_video_editor.valorant import weighted

    def fail(*a, **k):
        raise AssertionError("weighted ranker used while its flag is off")

    monkeypatch.setattr(settings, "valorant_weighted_ranker_enabled", False)
    monkeypatch.setattr(weighted, "weighted_order", fail)
    rounds = [
        _r(6, kills=2, match_point=True),
        _r(5, kills=0, outcome=Outcome(defuse=True)),
        _r(4, kills=4),
        _r(3, kills=1, outcome=Outcome(clutch=True, clutch_size=1)),
        _r(2, kills=1, outcome=Outcome(knife=True)),
        _r(1, kills=2),
        _r(7, kills=3, outcome=Outcome(clutch=True, clutch_size=2)),
        _r(8, kills=5, outcome=Outcome(ace=True)),
        _r(9, kills=2),
    ]
    quiet = Round(id="q", number=10, start_s=1000, end_s=1090)
    ranked = rank_plays([*rounds, quiet])
    assert [(r.id, r.rank) for r in ranked] == [
        ("r7", 1),
        ("r3", 2),
        ("r8", 3),
        ("r4", 4),
        ("r6", 5),
        ("r1", 6),
        ("r9", 7),
        ("r5", 8),
        ("r2", 9),
    ]
    assert quiet.rank is None


def test_impressiveness_counts_kills_once_and_stays_in_scale(on):
    import math

    triple = _r(1, kills=3)
    five = _r(2, kills=5)
    ace = _r(3, kills=5, outcome=Outcome(ace=True))
    assert _c(triple)["impressiveness"] == pytest.approx(5 * (1 - math.exp(-1.8 / 3.5)), abs=1e-4)
    assert _c(five)["impressiveness"] == _c(ace)["impressiveness"]  # no double count
    huge = _r(
        4, kills=5, outcome=Outcome(ace=True, clutch=True, clutch_size=5, knife=True, defuse=True)
    )
    assert 0 <= _c(huge)["impressiveness"] <= 5


def test_impressiveness_dominates_context_but_jev_funny_lifts(on):
    funny = _r(1, kills=2, outcome=Outcome(defuse=True), score=(5, 7), buy="pistol")
    clutch = _r(2, kills=3, outcome=Outcome(clutch=True, clutch_size=1))
    triple = _r(3, kills=3, outcome=Outcome(defuse=True))
    double = _r(4, kills=2, score=(12, 11), match_point=True)
    ace = _r(5, kills=5, outcome=Outcome(ace=True))
    assert [r.id for r in rank_plays([funny, clutch, triple])] == ["r2", "r3", "r1"]
    assert _total(ace) > _total(double) + 1.0

    funny.verdict = Verdict(funny=5)
    clutch.verdict = triple.verdict = Verdict(funny=1)
    assert rank_plays([funny, clutch, triple])[0] is funny


def test_removed_intensity_weight_warns_and_is_ignored(caplog):
    assert "intensity" not in ValorantRankWeights.model_fields
    with caplog.at_level(logging.WARNING):
        w = ValorantRankWeights.model_validate({"intensity": 5})
    assert w == ValorantRankWeights()
    assert "intensity is no longer used" in caplog.text


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("source", ["env", "dict"])
def test_settings_ignore_removed_intensity_and_keep_other_weights(
    monkeypatch, tmp_path, caplog, enabled, source
):
    raw = {"intensity": 5, "knife": 10}
    kwargs = {}
    if source == "env":
        monkeypatch.setenv("VALORANT_RANK_WEIGHTS", json.dumps(raw))
    else:
        kwargs["valorant_rank_weights"] = raw
    monkeypatch.setenv("VALORANT_WEIGHTED_RANKER_ENABLED", str(enabled).lower())
    with caplog.at_level(logging.WARNING):
        loaded = Settings(
            outplayed_media_dir=tmp_path, workspace_dir=tmp_path, _env_file=None, **kwargs
        )
    assert loaded.valorant_rank_weights == ValorantRankWeights(knife=10)
    assert "intensity is no longer used" in caplog.text

    unknown = json.dumps({"intensity": 5, "unknown": 1})
    monkeypatch.setenv("VALORANT_RANK_WEIGHTS", unknown)
    if enabled:
        with pytest.raises(ValidationError):
            _settings(tmp_path, True)
    else:
        assert _settings(tmp_path, False).valorant_rank_weights == ValorantRankWeights()
