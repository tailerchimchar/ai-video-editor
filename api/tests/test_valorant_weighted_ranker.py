"""The optional weighted Valorant ranker. Synthetic rounds and fake Jev only."""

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
