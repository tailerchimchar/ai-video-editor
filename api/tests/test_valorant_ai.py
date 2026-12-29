"""Valorant AI wiring. Every model call here is a fake."""

import json
from types import SimpleNamespace

import pytest
from tests.test_valorant_pipeline import ITEMS

from ai_video_editor import anthropic_surface, ranker
from ai_video_editor.config import Settings, settings
from ai_video_editor.decisions import Answer, ScoreQuestion
from ai_video_editor.decisions.backends import jev
from ai_video_editor.valorant import cli, pipeline, questions, understand
from ai_video_editor.valorant.models import Window
from ai_video_editor.vlm import corrections, play_confirm
from ai_video_editor.vlm.watch_montage import WatchResult

FLAGS = (
    "valorant_jev_enabled",
    "valorant_clip_trims_enabled",
    "valorant_ranker_note_enabled",
    "valorant_montage_critic_enabled",
)
SEGMENTS = [
    {"start_seconds": 197.0, "end_seconds": 199.0, "text": "here we go", "speaker": "owner"},
    {"start_seconds": 197.0, "end_seconds": 199.0, "text": "here we go", "speaker": None},
    {"start_seconds": 201.0, "end_seconds": 203.0, "text": "teammate words", "speaker": None},
]


@pytest.fixture
def label(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path / "ws")
    monkeypatch.setattr(settings, "game_hints_dir", tmp_path / "hints")
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    monkeypatch.setattr(settings, "valorant_comms_safe_audio_enabled", True)
    monkeypatch.setattr(anthropic_surface, "check_budget", lambda *a, **k: None)
    path = tmp_path / "label.json"
    path.write_text(json.dumps({"duration_s": 320, "events": {"items": ITEMS}}))
    return path


def _never(*a, **k):
    raise AssertionError("an AI step ran with its flag off")


def _ask(items):
    out = []
    for q, state in items:
        value = (2 if state["clutch_logged"] else 5) if isinstance(q, ScoreQuestion) else True
        out.append(Answer(value=value, probability=0.9, backend="jev"))
    return out


def test_flags_default_off():
    for flag in FLAGS:
        assert Settings.model_fields[flag].default is False


def test_flags_off_calls_no_model(label):
    res = pipeline.run_pipeline(
        "a1", "v.mp4", events_file=label, ask=_never, confirm=_never, watch=_never,
        renderer=lambda *a: None,
    )  # fmt: skip
    assert res.steps == ["events", "rounds", "rank", "render"]
    assert all(r.verdict is None for r in res.board.rounds)


def test_render_needs_safe_audio(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_comms_safe_audio_enabled", False)
    with pytest.raises(understand.StoryboardError, match="COMMS_SAFE"):
        pipeline.run_pipeline("a1", "v.mp4", events_file=label)


def test_full_order(label, monkeypatch):
    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, True)
    seen = {}

    def confirm(video, marks, summary, *, backend):
        seen.setdefault("marks", marks)
        start = marks[0] - 12
        return play_confirm.PlayConfirmation(approach_s=6, engage_s=10, outcome_s=20), start

    def renderer(board, picks, video, out, mutes):
        seen["mutes"] = mutes
        out.write_bytes(b"x")

    res = pipeline.run_pipeline(
        "a1", "v.mp4", events_file=label, ask=_ask, backend=object(), confirm=confirm,
        renderer=renderer, watch=lambda v, **k: WatchResult(None, 0, 0.0, "fake"),
        segments=SEGMENTS,
    )  # fmt: skip
    assert res.steps == ["events", "rounds", "rank", "jev", "trims", "render", "critic"]
    assert seen["marks"] == [60.0]  # Jev moved the clutch down
    assert seen["mutes"] == [(201.0, 203.0)]
    assert res.picks[1].window.source == "vlm" and res.picks[1].window.start_s == 191
    assert res.picks[-1].window.end_s <= 315  # never past the VICTORY frame
    saved = understand.load_storyboard("a1")
    assert saved.rounds[1].verdict.hype == 2


def test_failed_ai_steps_are_not_fatal(label, monkeypatch):
    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, True)

    def boom(*a, **k):
        raise RuntimeError("down")

    res = pipeline.run_pipeline(
        "a1", "v.mp4", events_file=label, ask=boom, backend=object(), confirm=boom,
        renderer=lambda *a: None, watch=boom, segments=[],
    )  # fmt: skip
    assert res.output is not None and res.critique is None


def test_questions_map_onto_jev(label):
    board = understand.understand_game("a1", events_file=label)
    kinds = [jev.to_jev_question(q)["type"] for q in questions.QUESTIONS.values()]
    assert kinds == ["noul", "noul", "score", "score", "noul"]
    r = board.rounds[1]
    state = questions.state_for(r, SEGMENTS)
    assert state["other_voice_s"] == 2 and state["transcript"] == "here we go"
    assert "teammate words" not in json.dumps(state)

    def rules(items):
        return [Answer(value=True, probability=1.0, backend="rules")] * len(items)

    questions.judge_rounds([r], SEGMENTS, rules)
    assert r.verdict.is_clutch is None


def test_examples_hidden_until_the_flag(label, monkeypatch):
    before = corrections.effective_prompt_version("valorant")
    assert len(corrections.load_recent_corrections("valorant")) == 1
    corrections.append_correction("valorant", feedback="f", rule="r")
    assert len(corrections.load_recent_corrections("valorant")) == 2
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    examples = corrections.load_cut_examples("valorant")
    assert len(examples) == 7
    assert all(e.example.startswith("lead-in") and "payoff" in e.example for e in examples)
    assert all("end " in e.example for e in examples)
    assert corrections.load_recent_corrections("valorant")[0].rule == "r"
    assert corrections.effective_prompt_version("valorant") != before


def test_confirm_valorant_play(label, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    monkeypatch.setattr(play_confirm, "get_duration_seconds", lambda v: 400.0)
    spans = []
    monkeypatch.setattr(
        play_confirm, "sample_window", lambda v, d, **k: spans.append(k) or [tmp_path / "f.jpg"]
    )
    states = {0: "none", 8: "approach", 11: "fighting", 12: "fighting", 14: "aftermath"}
    reply = {"frames": [
        {"second": s, "state": st, "kill_banner": s == 12, "allies_visible": 1,
         "enemies_visible": 1} for s, st in states.items()
    ]}  # fmt: skip
    calls = []

    class Fake:
        name = "fake"

        def call(self, **kw):
            calls.append(kw)
            return json.dumps(reply)

    conf, start = play_confirm.confirm_valorant_play("v.mp4", [100.0], "1 kill", backend=Fake())
    assert start == 88 and spans[0]["end_s"] == 110
    assert conf.approach_s == 8 and conf.outcome_s == 14
    assert "Valorant" in calls[0]["system_prompt"] and "lead-in" in calls[0]["system_prompt"]
    assert "seconds 12" in calls[0]["user_prompt"]
    w = Window(start_s=96, payoff_s=100, end_s=103)
    assert pipeline.trim_window(w, [100.0], None, 88, cap=400) == w
    assert pipeline.trim_window(w, [100.0], conf, 88, cap=400).start_s == 93


def test_ranker_note(monkeypatch):
    sent = []

    def parse(**kw):
        sent.append(kw["system"][0]["text"])
        return SimpleNamespace(parsed_output=SimpleNamespace(results=[]), usage=None, model="m")

    monkeypatch.setattr(ranker, "check_budget", lambda a: None)
    monkeypatch.setattr(ranker, "reserve_call", lambda *a: None)
    monkeypatch.setattr(ranker, "record_spend", lambda *a: None)
    monkeypatch.setattr(ranker, "record_generation", lambda *a, **k: None)
    monkeypatch.setattr(
        ranker, "make_client", lambda: SimpleNamespace(messages=SimpleNamespace(parse=parse))
    )
    ranker.rank_candidates("Valorant", [{"id": "c"}])
    monkeypatch.setattr(settings, "valorant_ranker_note_enabled", True)
    ranker.rank_candidates("Valorant_12-22-2026", [{"id": "c"}])
    ranker.rank_candidates("League of Legends", [{"id": "c"}])
    assert sent[0] == sent[2] == ranker._SYSTEM_PROMPT
    assert all(w in sent[1] for w in ("Clutch", "Eco", "Post-plant"))


def test_render_montage_joins_parts(label, monkeypatch, tmp_path):
    from ai_video_editor import compile as comp
    from ai_video_editor import edits

    board = understand.understand_game("a1", events_file=label)
    joined = []
    monkeypatch.setattr(edits, "apply_short_overlays", lambda *a, **k: (True, None))
    monkeypatch.setattr(comp, "_concat", lambda parts, out: joined.extend(parts) or (True, None))
    pipeline.render_montage(board, board.rounds, "v.mp4", tmp_path / "m.mp4", [])
    assert len(joined) == 3


def test_cli_pipeline(label, capsys):
    argv = ["--asset", "a1", "--source", "v.mp4", "--events", str(label)]
    assert cli.main([*argv, "--pipeline", "--no-render", "--top", "1"]) == 0
    assert "events -> rounds -> rank" in capsys.readouterr().out
