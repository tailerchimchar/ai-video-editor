"""Valorant AI wiring. Every model call here is a fake."""

import base64
import io
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from tests.test_valorant_pipeline import ITEMS

from ai_video_editor import anthropic_surface, ranker
from ai_video_editor.config import Settings, settings
from ai_video_editor.decisions import Answer, ScoreQuestion
from ai_video_editor.decisions.backends import jev
from ai_video_editor.decisions.usage import report_usage
from ai_video_editor.profiles import load_profile
from ai_video_editor.valorant import ai_cache, cli, mask, pipeline, questions, understand
from ai_video_editor.valorant.models import Window
from ai_video_editor.vlm import corrections, play_confirm, watch_montage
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
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "t.db"))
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
    Image.new("RGB", (320, 180), "white").save(tmp_path / "f.jpg")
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


# ---------- cache and ledger ----------


def test_rerun_reuses_paid_answers(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)

    def confirm(video, marks, summary, *, backend):
        return play_confirm.PlayConfirmation(approach_s=6, engage_s=10), marks[0] - 12

    kw = dict(events_file=label, render=False, backend=object(), segments=[])
    first = pipeline.run_pipeline("a1", "v.mp4", ask=_ask, confirm=confirm, **kw)
    assert ai_cache.cache_path("a1").parent == understand.storyboard_path("a1").parent
    calls = []
    again = pipeline.run_pipeline(
        "a1", "v.mp4", ask=lambda i: calls.append(i), confirm=lambda *a, **k: calls.append(a),
        force=True, **kw,
    )  # fmt: skip
    assert calls == []
    assert [r.window for r in again.picks] == [r.window for r in first.picks]
    assert [r.verdict for r in again.picks] == [r.verdict for r in first.picks]


def test_fallbacks_are_not_cached(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    pipeline.run_pipeline(
        "a1", "v.mp4", events_file=label, render=False, backend=object(), segments=[],
        ask=lambda items: [Answer(value=True, probability=1.0, backend="rules")] * len(items),
        confirm=lambda v, m, s, **k: (None, 0.0),
    )  # fmt: skip
    assert not ai_cache.cache_path("a1").exists()


def test_jev_calls_reach_the_ledger(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    body = {"usage": {"input_tokens": 1_000_000, "output_tokens": 50}, "answers": {}}
    reply = SimpleNamespace(status_code=200, json=lambda: body)
    transport = jev.HttpTransport("k", client=SimpleNamespace(post=lambda *a, **k: reply))

    def ask(items):
        transport.ask({}, {})
        return _ask(items)

    pipeline.run_pipeline("a1", "v.mp4", events_file=label, render=False, ask=ask, segments=[])
    report_usage("jev", "m", SimpleNamespace(input_tokens=5))  # outside the pipeline: ignored
    with sqlite3.connect(settings.database_path) as db:
        rows = db.execute("SELECT asset_id, feature, cost_usd FROM spend_ledger").fetchall()
    assert rows == [("plays:a1", "play_jev", pytest.approx(0.042))]


# ---------- masking ----------


def _px(img, x, y):
    return max(img.convert("RGB").getpixel((int(x * img.width), int(y * img.height))))


def _centre(name):
    r = load_profile("valorant").calibrated_regions[name]
    return r.x + r.w / 2, r.y + r.h / 2


@pytest.mark.parametrize("calibrated", [False, True])
def test_trim_frames_are_masked(label, monkeypatch, calibrated):
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", calibrated)
    monkeypatch.setattr(play_confirm, "get_duration_seconds", lambda v: 400.0)

    def sample(v, d, **k):
        Image.new("RGB", (640, 360), "white").save(d / "f.jpg")
        return [d / "f.jpg"]

    monkeypatch.setattr(play_confirm, "sample_window", sample)
    sent = []

    class Fake:
        name = "fake"

        def call(self, **kw):
            sent.extend(Image.open(f).convert("RGB") for f in kw["frames"])
            return json.dumps({"frames": []})

    play_confirm.confirm_valorant_play("v.mp4", [100.0], "1 kill", backend=Fake())
    assert sent
    for img in sent:
        assert _px(img, *_centre("killfeed")) < 20 and _px(img, *_centre("tab_names")) < 20
        assert _px(img, 0.6, 0.8) > 230

    sent.clear()
    monkeypatch.setattr(mask, "NAME_REGIONS", ("missing",))
    assert play_confirm.confirm_valorant_play("v.mp4", [100.0], "x", backend=Fake())[0] is None
    assert sent == []


@pytest.mark.skipif(shutil.which(settings.ffmpeg_path) is None, reason="needs ffmpeg")
@pytest.mark.parametrize("overlays", [False, True])
def test_critic_frames_are_masked(label, monkeypatch, tmp_path, overlays):
    monkeypatch.setattr(settings, "valorant_montage_critic_enabled", True)
    monkeypatch.setattr(settings, "valorant_overlays_enabled", overlays)
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    monkeypatch.setattr(settings, "anthropic_api_key", "k")
    monkeypatch.setattr(settings, "shorts_zoom_out", 1.44)
    video = tmp_path / "m.mp4"
    subprocess.run(
        [settings.ffmpeg_path, "-v", "error", "-f", "lavfi", "-i", "color=white:s=360x640:d=2",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )  # fmt: skip
    sent, ledger = [], []

    def parse(**kw):
        for part in kw["messages"][0]["content"]:
            if part["type"] == "image":
                raw = base64.b64decode(part["source"]["data"])
                sent.append(Image.open(io.BytesIO(raw)).convert("RGB"))
        return SimpleNamespace(parsed_output=None, usage=None)

    client = SimpleNamespace(messages=SimpleNamespace(parse=parse))
    monkeypatch.setattr(watch_montage.anthropic, "Anthropic", lambda **k: client)
    monkeypatch.setattr(watch_montage, "record_spend", lambda *a: ledger.append(a[:2]))
    pipeline.critique("a1", video)
    assert ledger == [("plays:a1", "play_watch")] and sent

    cell = sent[0].crop((0, 0, sent[0].width // 2, sent[0].height // 2))
    top = load_profile("valorant").calibrated_regions["scoreboard"]
    cut = top.y + top.h if overlays else 0.0
    crop_w = 9 / 16 * 1.44 * 9 / 16
    fg_h = 720 * (1 - cut) / (9 / 16 * 1.44)

    def on_short(name):
        x, y = _centre(name)
        x = min(0.99, (x - (1 - crop_w) / 2) / crop_w)
        return x, ((1280 - fg_h) / 2 + (y - cut) / (1 - cut) * fg_h) / 1280

    assert _px(cell, *on_short("tab_names")) < 20
    assert _px(cell, 0.8, 0.7) > 230
    # The kill feed inset exists only in the layout without overlays.
    inset = _px(cell, 0.7, 170 / 1280)
    assert inset > 230 if overlays else inset < 20
    # The sliver of the source kill feed inside the centre crop.
    assert _px(cell, *on_short("killfeed")) < 20


def test_parts_are_kept(label, monkeypatch, tmp_path):
    from ai_video_editor import compile as comp
    from ai_video_editor import edits

    board = understand.understand_game("a1", events_file=label)
    monkeypatch.setattr(
        edits, "apply_short_overlays", lambda v, p, **k: (Path(p).write_bytes(b"x"), None)
    )
    monkeypatch.setattr(comp, "_concat", lambda parts, out: (True, None))
    pipeline.render_montage(board, board.rounds, "v.mp4", tmp_path / "m.mp4", [])
    assert len(list(tmp_path.glob("m.part*.mp4"))) == 3


def _counted(label):
    calls = {"ask": 0, "confirm": 0}

    def ask(items):
        calls["ask"] += 1
        return _ask(items)

    def confirm(video, marks, summary, *, backend):
        calls["confirm"] += 1
        return play_confirm.PlayConfirmation(approach_s=6, engage_s=10), marks[0] - 12

    def run():
        calls.update(ask=0, confirm=0)
        pipeline.run_pipeline("a1", "v.mp4", events_file=label, render=False, ask=ask,
                              backend=object(), confirm=confirm, segments=[],
                              top=1, force=True)  # fmt: skip
        return calls["ask"], calls["confirm"]

    return run


def test_cache_misses_when_the_setup_changes(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    monkeypatch.setattr(settings, "decisions_backend", "jev")
    monkeypatch.setattr(settings, "typesafe_api_key", "k")
    monkeypatch.setattr(settings, "play_confirm_backend", "anthropic")
    run = _counted(label)
    assert run() == (1, 1) and run() == (0, 0)

    monkeypatch.setattr(settings, "typesafe_model", "jev-next")
    assert run() == (1, 0)
    q = questions.QUESTIONS["won"].model_copy(update={"prompt": "changed"})
    monkeypatch.setitem(questions.QUESTIONS, "won", q)
    assert run() == (1, 0)
    monkeypatch.setattr(settings, "decisions_backend", "auto")
    assert run() == (1, 0)

    monkeypatch.setattr(settings, "play_confirm_model", "other-model")
    assert run() == (0, 1)
    monkeypatch.setattr(play_confirm, "VALORANT_USER", "changed {n}")
    assert run() == (0, 1)
    monkeypatch.setattr(corrections, "load_cut_examples", lambda g: [])
    assert run() == (0, 1)
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    assert run() == (0, 1) and run() == (0, 0)


def test_jev_cache_misses_when_the_transcript_changes(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_jev_enabled", True)
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    calls = []

    def confirm(video, marks, summary, *, backend):
        return play_confirm.PlayConfirmation(approach_s=6, engage_s=10), marks[0] - 12

    def run(segments, force=False):
        calls.clear()
        pipeline.run_pipeline("a1", "v.mp4", events_file=label, render=False, backend=object(),
                              ask=lambda i: calls.append(i) or _ask(i), confirm=confirm,
                              segments=segments, force=force)  # fmt: skip
        return len(calls)

    assert run(SEGMENTS) == 1
    assert run([dict(s) for s in SEGMENTS]) == 0  # saved trims don't invalidate it
    assert run(SEGMENTS, force=True) == 0
    redone = [{**SEGMENTS[0], "text": "there we go"}, *SEGMENTS[1:]]
    assert run(redone) == 1 and run(redone) == 0
    assert "there we go" not in ai_cache.cache_path("a1").read_text()


def test_no_fight_trim_is_retried(label, monkeypatch):
    monkeypatch.setattr(settings, "valorant_clip_trims_enabled", True)
    calls = []

    def confirm(video, marks, summary, *, backend):
        calls.append(marks)
        return play_confirm.PlayConfirmation(), marks[0] - 12

    for _ in range(2):
        pipeline.run_pipeline("a1", "v.mp4", events_file=label, render=False,
                              backend=object(), confirm=confirm, top=1)  # fmt: skip
    assert len(calls) == 2 and not ai_cache.cache_path("a1").exists()
