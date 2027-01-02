"""Live K/D/A, callout polish, title options and SFX on the Valorant path."""

import logging
import shutil
import subprocess

import pytest

from ai_video_editor import edits, short_overlays_wire
from ai_video_editor.config import Settings, settings
from ai_video_editor.title_banner import TitleSpec
from ai_video_editor.valorant import audio, overlays, pipeline, understand
from ai_video_editor.valorant.live_kda import live_kda_at, live_timeline
from ai_video_editor.valorant.models import (
    Event,
    Kda,
    KdaRead,
    Kill,
    Outcome,
    Round,
    Storyboard,
    Window,
)
from ai_video_editor.valorant.render import ValorantShort, plan_segments, plan_short


def _k(k, d=0, a=0):
    return Kda(kills=k, deaths=d, assists=a)


def _board(events=(), reads=(), rounds=()):
    return Storyboard(
        asset_id="a1",
        duration_s=1000,
        ocr=True,
        events=[Event(type=t, t_s=s) for t, s in events],
        kda_reads=[KdaRead(t_s=s, kda=k) for s, k in reads],
        rounds=list(rounds),
    )


def test_defaults_keep_current_behavior():
    f = Settings.model_fields
    for name in ("valorant_live_kda_enabled", "valorant_sfx_enabled",
                 "shorts_callout_polish_enabled"):  # fmt: skip
        assert f[name].default is False
    assert f["shorts_title_seconds"].default is None
    assert f["shorts_title_font_path"].default == ""


# ---------- live K/D/A ----------


def test_live_kda_ticks_and_resyncs():
    b = _board([("kill", 2), ("kill", 3), ("kill", 5), ("kill", 20), ("assist", 25),
                ("death", 30), ("kill", 35), ("kill", 36), ("headshot", 20)],
               [(10, _k(4)), (50, _k(8, 1, 1))])  # fmt: skip
    tl = live_timeline(b)
    assert live_kda_at(tl, 9) is None  # no confident base yet
    assert tl == [(10, _k(4)), (20, _k(5)), (25, _k(5, 0, 1)), (30, _k(5, 1, 1)),
                  (35, _k(6, 1, 1)), (36, _k(7, 1, 1)), (50, _k(8, 1, 1))]  # fmt: skip
    assert live_timeline(_board([("kill", 5)])) == []


def test_lagging_event_is_neither_early_nor_doubled():
    b = _board([("kill", 20.6), ("death", 20.8)], [(10, _k(0)), (20, _k(1, 1))])
    assert live_timeline(b) == [(10, _k(0)), (20.6, _k(1)), (20.8, _k(1, 1))]
    first = _board([("kill", 20.6)], [(20, _k(1))])
    assert live_timeline(first) == [(20.6, _k(1))]
    # A read taken before the kill does not swallow it.
    before = _board([("kill", 21)], [(10, _k(0)), (20, _k(0))])
    assert live_timeline(before) == [(10, _k(0)), (21, _k(1))]


def test_missed_kill_does_not_swallow_a_new_one():
    b = _board([("kill", 5), ("kill", 12.5)], [(10, _k(2))])
    assert live_timeline(b) == [(10, _k(2)), (12.5, _k(3))]
    confirmed = _board([("kill", 5), ("kill", 11.5)], [(10, _k(2)), (20, _k(3))])
    assert live_timeline(confirmed) == [(10, _k(2)), (11.5, _k(3))]


def test_later_read_decides_absorption_by_count():
    ev = [("kill", 5), ("kill", 10.5)]
    # The later read counts one more kill: the one at 10.5 is new.
    new = _board(ev, [(10, _k(2)), (30, _k(3))])
    assert live_timeline(new) == [(10, _k(2)), (10.5, _k(3))]
    # The later read is unchanged: the read at 10 already held the lagging kill.
    held = _board([("kill", 5), ("kill", 11.5)], [(10, _k(2)), (30, _k(2))])
    assert live_timeline(held) == [(11.5, _k(2))]
    # Each field is judged on its own.
    mixed = _board([("assist", 20.3), ("kill", 20.5)],
                   [(10, _k(0)), (20, _k(1, 0, 1)), (40, _k(1, 0, 2))])  # fmt: skip
    assert live_timeline(mixed) == [(10, _k(0)), (20.3, _k(0, 0, 1)), (20.5, _k(1, 0, 2))]


def test_reads_are_floored_and_never_go_back():
    b = _board([("kill", 3), ("kill", 20), ("kill", 35)],
               [(10, _k(3, -2, -1)), (30, _k(2, 3)), (40, _k(5, 1))])  # fmt: skip
    assert live_timeline(b) == [(10, _k(3)), (20, _k(4)), (35, _k(5)), (40, _k(5, 1))]


@pytest.mark.parametrize("second", [11, 10])
def test_repeated_read_before_a_delayed_event(second):
    reads = [(0, _k(0)), (10, _k(1)), (second, _k(1)), (20, _k(1))]
    tl = live_timeline(_board([("kill", 11.8)], reads))
    assert tl == [(0, _k(0)), (11.8, _k(1))]


def test_read_corrects_an_overcount_down_to_earlier_reads():
    b = _board([("kill", 5), ("kill", 6), ("kill", 7)], [(0, _k(2)), (10, _k(4))])
    assert live_timeline(b) == [(0, _k(2)), (5, _k(3)), (6, _k(4)), (7, _k(5)), (10, _k(4))]
    mixed = _board([("kill", 5), ("death", 6)], [(0, _k(2, 1)), (10, _k(1, 2)), (20, _k(2, 2))])
    assert live_timeline(mixed) == [(0, _k(2, 1)), (5, _k(3, 1)), (6, _k(3, 2)), (20, _k(2, 2))]


def test_montage_caption_running_into_a_part_is_clipped():
    words = [{"word": "before", "start": 98.0, "end": 99.5},
             {"word": "across", "start": 99.5, "end": 100.5},
             {"word": "after", "start": 100.6, "end": 101.0}]  # fmt: skip
    cap = {"start_seconds": 98.0, "end_seconds": 101.0, "text": "before across after",
           "words": words}  # fmt: skip
    done = {"start_seconds": 97.0, "end_seconds": 100.0, "text": "done"}
    got = pipeline._part_overlays(0, 100, 160, None, [done, cap], "pop")
    assert got["segments"] == [{
        "start_seconds": 100, "end_seconds": 101.0, "text": "across after",
        "words": [{"word": "across", "start": 100, "end": 100.5}, words[2]],
    }]  # fmt: skip
    assert cap["start_seconds"] == 98.0 and words[1]["start"] == 99.5


@pytest.mark.parametrize("field", ["kills", "deaths", "assists"])
def test_implausibly_high_read_does_not_become_the_floor(field):
    def k(n):
        return Kda(**{field: n})

    b = _board(reads=[(0, k(8)), (10, k(1)), (20, k(2))])
    assert live_timeline(b) == [(10, k(1)), (20, k(2))]


def test_confirmation_waits_for_every_pending_event():
    b = _board([("kill", 10.5), ("kill", 11.8)],
               [(0, _k(0)), (10, _k(2)), (11, _k(2)), (20, _k(2))])  # fmt: skip
    assert live_timeline(b) == [(0, _k(0)), (10.5, _k(1)), (11.8, _k(2))]


def test_unconfirmed_last_read_absorbs_a_delayed_event():
    b = _board([("kill", 11.8)], [(0, _k(0)), (10, _k(1)), (10, _k(1))])
    assert live_timeline(b) == [(0, _k(0)), (11.8, _k(1))]


def test_montage_caption_running_out_of_a_part_is_clipped():
    words = [
        {"word": "one", "start": 158.0, "end": 159.0, "emphasis": True},
        {"word": "two", "start": 159.5, "end": 160.5},
        {"word": "three", "start": 160.5, "end": 161.0},
    ]
    cap = {"start_seconds": 158.0, "end_seconds": 161.0, "text": "one two three",
           "words": words}  # fmt: skip
    late = {"start_seconds": 159.8, "end_seconds": 161.5, "text": "late",
            "words": [{"word": "late", "start": 160.2, "end": 161.5}]}  # fmt: skip
    got = pipeline._part_overlays(0, 100, 160, None, [cap, late], "pop")
    assert got["segments"] == [{
        "start_seconds": 158.0, "end_seconds": 160, "text": "one two",
        "words": [words[0], {"word": "two", "start": 159.5, "end": 160}],
    }]  # fmt: skip
    before = pipeline._part_overlays(0, 158.5, 159.2, None, [cap], "pop")
    assert before["segments"][0]["words"][0]["emphasis"] is True
    assert cap["end_seconds"] == 161.0 and words[1]["end"] == 160.5


def test_strip_has_no_early_jump_and_no_gap():
    rounds = [Round(id="r1", number=1, start_s=0, end_s=100, kda_before=_k(2)),
              Round(id="r2", number=2, start_s=100, end_s=200, kda_before=_k(4)),
              Round(id="r3", number=3, start_s=200, end_s=300, kda_before=None)]  # fmt: skip
    b = _board([("kill", 98), ("kill", 103)], [(10, _k(2)), (120, _k(4))], rounds)
    tl = live_timeline(b)
    assert live_kda_at(tl, 101) == _k(3) and live_kda_at(tl, 250) == _k(4)
    doc = overlays.strip_ass(b, 99, 110, live_kda=True)
    assert "3/0/0" in doc and "4/0/0" in doc
    assert "4/0/0" in overlays.strip_ass(b, 210, 220, live_kda=True)
    assert "K/D/A" not in overlays.strip_ass(b, 210, 220)


# ---------- callouts ----------


def _r(i, start, kills=(), **kw):
    return Round(id=f"r{i}", number=i, start_s=start, end_s=start + 100,
                 kills=[Kill(t_s=start + k) for k in kills], **kw)  # fmt: skip


CLUTCH = Outcome(clutch=True, clutch_size=1, clutch_s=260)


def test_priority_order():
    order = ["1v1", "4K", "3K", "MATCH POINT", "ACE", "2K", "ECO"]
    weights = [5, 4, 3, 3, 9, 2, 2]
    cs = [overlays.Callout("pop", t, 0, 1, w) for t, w in zip(order, weights, strict=True)]
    assert sorted(reversed(cs), key=overlays._priority, reverse=True) == cs


def test_cap_is_per_short_and_spread():
    b = _board(rounds=[_r(1, 100, (10, 20, 30, 40)), _r(2, 200, (10, 20, 30), outcome=CLUTCH),
                       _r(3, 300, (10, 20, 30))])  # fmt: skip
    segs = [(100, 190), (200, 290), (300, 390)]
    kept, notes = overlays.plan_callouts(b, segs)
    assert [[c.text for c in row] for row in kept] == [["4K"], ["1v1"], ["3K"]]
    assert len(notes) == 5 and all("cap of 3" in n for n in notes)
    (one,), _ = overlays.plan_callouts(b, [segs[0]])
    assert [c.text for c in one] == ["3K", "4K"]


def test_conflicts_shift_or_drop():
    b = _board(rounds=[_r(1, 100, (10, 20, 40), match_point=True)])
    (kept,), notes = overlays.plan_callouts(b, [(100, 190)], busy=[(100, 104), (139, 140.5)])
    assert [(c.text, c.start) for c in kept] == [("2K", 120), ("3K", 140.5)]
    assert notes == ["MATCH POINT at 100.0s dropped: overlaps the title, a caption or another "
                     "callout"]  # fmt: skip


def test_callouts_never_overlap_each_other():
    b = _board(rounds=[_r(1, 200, (50, 56.5), outcome=CLUTCH)])
    (kept,), _ = overlays.plan_callouts(b, [(200, 290)])
    assert [c.text for c in kept] == ["1v1"]


# ---------- render wiring ----------


@pytest.fixture
def cmds(monkeypatch):
    seen = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: seen.append(cmd) or (True, None))
    return seen


def _fc(cmd):
    return cmd[cmd.index("-filter_complex") + 1]


def test_title_options(cmds, tmp_path, monkeypatch):
    out = tmp_path / "o.mp4"
    side = tmp_path / "o.title.ass"
    kw = dict(start=0, end=20, title=TitleSpec("Hello there"))
    edits.apply_short_overlays("v.mp4", str(out), **kw)
    assert "0:00:20.00" in side.read_text()
    edits.apply_short_overlays("v.mp4", str(out), title_seconds=4, **kw)
    assert "0:00:04.00" in side.read_text()
    font = tmp_path / "fonts" / "T.ttf"
    font.parent.mkdir()
    font.write_bytes(b"x")
    monkeypatch.setattr("ai_video_editor.caption_ass_wire._family_of", lambda p: "Fancy Face")
    monkeypatch.setattr(settings, "shorts_title_seconds", short_overlays_wire.PRESET_TITLE_S)
    monkeypatch.setattr(settings, "shorts_title_font_path", str(font))
    edits.apply_short_overlays("v.mp4", str(out), **kw)
    assert "Fancy Face" in side.read_text() and "0:00:04.00" in side.read_text()
    assert "fonts" in _fc(cmds[-1])
    assert "enable='lt(t,4)'" in short_overlays_wire.limit_title("x:eof_action=repeat[out]", 4)


def test_render_avoids_title_and_captions(cmds, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(settings, "shorts_callout_polish_enabled", True)
    b = _board(rounds=[_r(1, 100, (10, 20), match_point=True)])
    plan = ValorantShort(b, callouts=True)
    words = [{"word": "hello", "start": 119.5, "end": 122.0}]
    segs = [{"start_seconds": 119.5, "end_seconds": 122.0, "text": "hello", "words": words}]
    with caplog.at_level(logging.WARNING):
        edits.apply_short_overlays("v.mp4", str(tmp_path / "o.mp4"), start=100, end=160,
                                   title=TitleSpec("Hi"), title_seconds=4, segments=segs,
                                   caption_style="pop", valorant=plan)  # fmt: skip
    assert len(plan.dropped) == 2 and "MATCH POINT" in caplog.text
    assert not (tmp_path / "o.callouts.ass").exists()


def test_plan_segments(monkeypatch):
    b = _board(rounds=[_r(1, 100, (10, 20, 30)), _r(2, 200, (10, 20, 30))])
    plan = ValorantShort(b, callouts=True)
    segs = [(100, 190), (200, 290)]
    assert plan_segments(plan, segs) == [plan, plan]
    monkeypatch.setattr(settings, "shorts_callout_polish_enabled", True)
    assert sum(len(p.planned) for p in plan_segments(plan, segs)) == 3


def test_montage_plans_around_title_and_captions(cmds, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "valorant_overlays_enabled", True)
    monkeypatch.setattr(settings, "shorts_callout_polish_enabled", True)
    monkeypatch.setattr(settings, "shorts_title_seconds", 4.0)
    monkeypatch.setattr("ai_video_editor.compile._concat", lambda parts, out: (True, None))
    rounds = [_r(1, 100, (10, 20), match_point=True), _r(2, 200, (10, 20))]
    for r in rounds:
        r.window = Window(start_s=r.start_s, payoff_s=r.start_s + 20, end_s=r.start_s + 60)
    seen = []
    real = edits.apply_short_overlays
    monkeypatch.setattr(edits, "apply_short_overlays",
                        lambda *a, **k: seen.append(k) or real(*a, **k))  # fmt: skip
    words = [{"word": "hello", "start": 219.5, "end": 222.0}]
    caps = [{"start_seconds": 219.5, "end_seconds": 222.0, "text": "hello", "words": words}]
    title = TitleSpec("Hi")
    pipeline.render_montage(_board(rounds=rounds), rounds, "v.mp4", tmp_path / "m.mp4", [],
                            title=title, captions=caps)  # fmt: skip
    first, second = seen
    assert first["title"] is title and "segments" not in first
    assert second["segments"] == caps and "title" not in second
    assert [c.start for c in first["valorant"].planned] == [120]
    assert second["valorant"].planned == []
    assert len(first["valorant"].dropped) == 2


def test_missing_sfx_is_skipped(tmp_path, caplog):
    wav = tmp_path / "s.wav"
    wav.write_bytes(b"x")
    with caplog.at_level(logging.WARNING):
        kept = audio.check_sfx([(str(tmp_path / "nope.wav"), 1, 0), (str(wav), 2, -3)])
    assert kept == [audio.Sfx(str(wav), 2, -3)]
    assert "nope.wav" in caplog.text


def test_sfx_wiring(cmds, tmp_path, monkeypatch):
    wav = tmp_path / "s.wav"
    wav.write_bytes(b"x")
    kw = dict(strip=False, callouts=False, safe_audio=True, sfx=[(str(wav), 105.0, -6)])
    with pytest.raises(ValueError, match="VALORANT_SFX_ENABLED"):
        plan_short("a1", **kw)
    monkeypatch.setattr(settings, "valorant_sfx_enabled", True)
    monkeypatch.setattr(understand, "load_storyboard", lambda a: None)
    assert plan_short("a1", **{**kw, "sfx": [("nope.wav", 1, 0)]}).sfx == []
    plan = plan_short("a1", **kw)
    monkeypatch.setattr("ai_video_editor.candidates.mic_track.probe_audio_streams",
                        lambda p: [])  # fmt: skip
    monkeypatch.setattr(audio, "pick_tracks", lambda s, layout: (1, 2))
    edits.apply_short_overlays("v.mp4", str(tmp_path / "o.mp4"), start=100, end=110, valorant=plan)
    fc = _fc(cmds[0])
    assert cmds[0][cmds[0].index(str(wav)) + 1 : cmds[0].index("-filter_complex")] == ["-t", "10"]
    assert str(wav) in cmds[0] and "[1:a:0]" in fc and "adelay=5000" in fc
    assert "volume=-6dB" in fc and "sidechaincompress" in fc and "[0:a:0]" not in fc
    edits.apply_short_overlays("v.mp4", str(tmp_path / "o.mp4"), start=200, end=210, valorant=plan)
    assert str(wav) not in cmds[1] and "sidechaincompress" not in _fc(cmds[1])
    assert audio.comms_safe_filter(None, 0, 5, sfx=plan.sfx).startswith("anullsrc")


@pytest.mark.skipif(shutil.which(settings.ffmpeg_path) is None, reason="needs ffmpeg")
def test_sfx_graph_runs(tmp_path):
    tone = ["-f", "lavfi", "-i", "sine=f=440:d=3"]
    graph = audio.comms_safe_filter((0, 0), 10, 13, sfx=[audio.Sfx("x", 11, -6)])
    graph = graph.replace("[0:a:0]", "[0:a]", 2)
    out = tmp_path / "o.wav"
    subprocess.run([settings.ffmpeg_path, "-v", "error", *tone, *tone, "-filter_complex", graph,
                    "-map", "[aout]", str(out)], check=True)  # fmt: skip
    assert out.stat().st_size > 400_000


def _round_start(number, exact=True):
    return [Round(id="r1", number=number, number_exact=exact, start_s=0, end_s=100)]


def test_midmatch_recording_is_seeded_from_stable_reads():
    b = _board(
        reads=[(0, _k(4, 2, 1)), (5, _k(4, 2, 1)), (10, _k(4, 2, 1)), (20, _k(9, 2, 1))],
        rounds=_round_start(5),
    )
    assert live_timeline(b) == [(0, _k(4, 2, 1))]
    b = _board(
        events=[("kill", 3), ("kill", 11.5)],
        reads=[(4, _k(5, 2, 1)), (8, _k(5, 2, 1))],
        rounds=_round_start(5),
    )
    assert live_timeline(b) == [(4, _k(5, 2, 1)), (11.5, _k(6, 2, 1))]


@pytest.mark.parametrize(
    "reads",
    [
        [(0, _k(4, 2, 1)), (5, _k(5, 2, 1)), (10, _k(4, 2, 2))],
        [(0, _k(4, 2, 1)), (0, _k(4, 2, 1)), (1, _k(4, 2, 1))],
    ],
)
def test_midmatch_without_agreeing_separate_reads_is_not_seeded(reads):
    reads = [*reads, (20, _k(1))]
    assert live_timeline(_board(reads=reads, rounds=_round_start(5))) == [(20, _k(1))]
    assert live_timeline(_board(reads=reads, rounds=_round_start(5))) == live_timeline(
        _board(reads=reads)
    )


@pytest.mark.parametrize("rounds", [[], _round_start(1), _round_start(5, exact=False)])
def test_full_or_unknown_match_still_caps_a_bad_first_read(rounds):
    b = _board(reads=[(0, _k(8)), (5, _k(1)), (10, _k(2))], rounds=rounds)
    assert live_timeline(b) == [(5, _k(1)), (10, _k(2))]
    repeated = _board(reads=[(0, _k(8)), (5, _k(8)), (10, _k(8))], rounds=rounds)
    assert live_timeline(repeated) == []


def test_capped_read_is_logged(caplog):
    with caplog.at_level(logging.DEBUG, logger="ai_video_editor.valorant.live_kda"):
        live_timeline(_board(reads=[(0, _k(8, 1, 0)), (5, _k(1))]))
    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.DEBUG]
    assert messages == ["live K/D/A dropped read at 0.00 s: kills read 8, allowed max 2"]
