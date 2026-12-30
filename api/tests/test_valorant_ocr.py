"""Valorant HUD OCR, OCR rounds, the scoreboard cut and the audio roles.
Synthetic frames and a fake reader only: no footage, no tesseract."""

import json

import numpy as np
import pytest

from ai_video_editor import edits
from ai_video_editor.config import settings
from ai_video_editor.profiles import load_profile
from ai_video_editor.valorant import audio, ocr, overlays, understand
from ai_video_editor.valorant.models import Event, Kda, KdaRead, Score, ScoreRead, Storyboard
from ai_video_editor.valorant.render import ValorantShort, scoreboard_cut
from ai_video_editor.valorant.rounds import build_ocr_rounds, checked_kda


@pytest.fixture
def calibrated(monkeypatch):
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)


def _sr(t, a, e):
    return ScoreRead(t_s=t, score=Score(ally=a, enemy=e))


def _kr(t, k, d=0, a=0):
    return KdaRead(t_s=t, kda=Kda(kills=k, deaths=d, assists=a))


EVENTS = [Event(type="kill", t_s=60), Event(type="death", t_s=101), Event(type="kill", t_s=150),
          Event(type="victory", t_s=202)]  # fmt: skip
SCORES = [_sr(0, 11, 5), _sr(100, 12, 5)]
FINAL = _sr(200, 13, 5)


# ---------- pure checks ----------


def test_score_runs_drop_misreads():
    seq = [(0, 0)] * 8 + [(9, 0)] + [(0, 0)] * 3 + [None] + [(1, 0)] * 8 + [(1, 1)] * 2
    runs = ocr.score_runs([(i * 4.0, s) for i, s in enumerate(seq)])
    assert [r[0] for r in runs] == [(0, 0), (1, 0)]
    assert ocr.is_over((13, 11)) and ocr.is_over((15, 13)) and not ocr.is_over((13, 12))


def test_kda_chain_prefers_the_longer_sighting():
    reads = [(0.0, (2, 1, 0)), (10.0, (6, 1, 0)), (20.0, (2, 1, 0)), (30.0, (3, 1, 0))]
    assert [r[0] for r in ocr.kda_chain(reads, [5, 1, 5, 2])] == [0, 20, 30]


def test_confident_needs_agreement_and_confidence():
    answers = {
        "kda": [(5, 90), (5, 90), (5, 20), None],
        "kda2": [(5, 40), (6, 90), (5, 30), (1, 99)],
    }
    assert ocr.confident([None] * 4, "kda", lambda c, s: answers[s]) == [5, None, None, None]


def test_sheet_and_tsv():
    cells = [np.full((22, 30), 80, np.float32)] * 3
    img, at = ocr.sheet(cells, "score")
    assert img.getpixel((0, 0)) == 255 and at(50, 40) == 0

    def row(x, word):
        return f"5\t1\t1\t1\t1\t1\t{x}\t30\t20\t20\t91.5\t{word}"

    tsv = "\n".join(["header", row(40, "12"), row(260, "07"), row(480, "3"), row(482, "4")])
    assert ocr.parse_tsv(tsv, at, 3) == [(12, 91.5), None, None]


# ---------- synthetic frames ----------


def _tab(area_shape, top, color=(200, 210, 150)):
    a = np.full((*area_shape, 3), 60, np.uint8)
    a[top] = color
    a[top + ocr.ROW_H] = color
    return a


def test_find_own_row():
    assert ocr.find_own_row(_tab((130, 160), 32)) == 32
    assert ocr.find_own_row(_tab((130, 160), 32, (60, 200, 200))) is None
    assert ocr.find_own_row(np.full((130, 160, 3), 60, np.uint8)) is None


def _paint(frame, box, origin, value):
    """A bright bar whose height encodes a value for the fake reader."""
    x, y = box[0] - origin[0], box[1] - origin[1]
    frame[y + 2 : y + 3 + value, x + 8 : x + 11] = 255


def _fake(cells, style):
    return [(int((c.max(axis=1) > 50).sum()) - 1, 95.0) for c in cells]


def test_read_frames(calibrated):
    bx = ocr.boxes()
    ox, oy, w, h = ocr._union(bx)

    def frame(t):
        f = np.full((h, w, 3), 40, np.uint8)
        ally = 11 if t < 41 else 12 if t < 82 else 13
        _paint(f, bx["ocr_score_ally"], (ox, oy), ally)
        _paint(f, bx["ocr_score_enemy"], (ox, oy), 5)
        if 10 <= t < 13:
            x, y, rw, rh = bx["ocr_tab_rows"]
            f[y - oy : y - oy + rh, x - ox : x - ox + rw] = _tab((rh, rw), 32)
            for name, v in zip(ocr.REGIONS[5:], (7, 3, 2), strict=True):
                b = bx[name]
                _paint(f, (b[0], b[1] + 22, b[2], b[3]), (ox, oy), v)
        return f

    hud = ocr.read_frames((frame(t) for t in range(86)), bx, _fake)
    assert hud.scores == [_sr(0, 11, 5), _sr(41, 12, 5)] and hud.final == _sr(82, 13, 5)
    assert hud.kda == [_kr(10, 7, 3, 2)]


def test_read_hud_is_graceful(tmp_path, monkeypatch):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    assert ocr.read_hud(None) is None and ocr.read_hud(str(tmp_path / "none.mp4")) is None
    assert ocr.boxes() == {} and ocr.read_hud(str(video)) is None  # profile flag off
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    monkeypatch.setattr(ocr, "_tesseract_available", lambda: False)
    assert ocr.read_hud(str(video)) is None


# ---------- rounds ----------


def test_ocr_rounds():
    a, b = build_ocr_rounds(EVENTS, 210, SCORES, final=FINAL, kda=[_kr(20, 0), _kr(120, 1, 1)])
    assert (a.number, b.number, a.number_exact) == (17, 18, True)
    assert a.death_s == 101 and b.death_s is None  # the lagging death stays in its round
    assert a.result == b.result == "won" and b.match_point and b.end_s == 200
    assert a.kda_before == Kda() and a.kda_after == b.kda_before == Kda(kills=1, deaths=1)
    assert b.kda_after is None and a.side is None and a.buy is None


def test_ocr_rounds_never_guess():
    a, b = build_ocr_rounds(EVENTS, 210, [_sr(0, 3, 5), _sr(100, 5, 5)])
    assert a.result is None and b.result is None
    assert a.kda_before is None and a.kda_after is None


def test_events_only_veto_reads():
    good = [_kr(10, 0), _kr(30, 0), _kr(80, 1)]
    assert checked_kda([*good, _kr(90, 4)], EVENTS) == good
    shifted = [_kr(10, 5), _kr(80, 6)]  # the recording began mid-match
    assert checked_kda(shifted, EVENTS) == shifted


def test_understand_uses_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    label = tmp_path / "l.json"
    items = [{"type": e.type, "t_s": e.t_s} for e in EVENTS]
    label.write_text(json.dumps({"duration_s": 210, "events": {"items": items}}))
    hud = ocr.HudRead(scores=SCORES, final=FINAL, end_s=200, kda=[_kr(20, 0)])
    monkeypatch.setattr(ocr, "read_hud", lambda p: hud)
    board = understand.understand_game("a1", "v.mp4", events_file=label)
    assert board.ocr and board.final_score == FINAL and len(board.rounds) == 2
    assert understand.load_storyboard("a1") == board
    monkeypatch.setattr(ocr, "read_hud", lambda p: ocr.HudRead())
    assert not understand.understand_game("a1", "v.mp4", events_file=label, force=True).ocr


# ---------- overlays ----------


def _board(kda):
    rounds = build_ocr_rounds(EVENTS, 210, SCORES, final=FINAL, kda=kda)
    return Storyboard(asset_id="a1", duration_s=210, events=EVENTS, rounds=rounds, ocr=True,
                      final_score=FINAL, kda_reads=kda)  # fmt: skip


def test_strip_shows_ocr_values():
    doc = overlays.strip_ass(_board([_kr(120, 1, 1), _kr(155, 2, 1)]), 140, 205)
    assert "1/1/0" in doc and "2/1/0" in doc and "}13" in doc
    assert "K/D/A" not in overlays.strip_ass(_board([]), 140, 205)  # no event-derived K/D/A


def test_scoreboard_cut(monkeypatch):
    board = _board([])
    assert scoreboard_cut(ValorantShort(board, callouts=True)) == 0
    guess = load_profile("valorant").regions["scoreboard"]
    assert scoreboard_cut(ValorantShort(board, strip=True)) == round(guess.y + guess.h, 4)
    monkeypatch.setattr(settings, "valorant_calibrated_profile_enabled", True)
    r = load_profile("valorant").calibrated_regions["scoreboard"]
    cut = scoreboard_cut(ValorantShort(board, strip=True))
    assert cut == round(r.y + r.h, 4)
    assert edits.plain_hud_9x16(cut).count(f"ih*{cut:.4f}") == 2
    assert ":ih:" in edits.plain_hud_9x16()


def test_live_crop_respects_the_profile_flag(tmp_path):
    from ai_video_editor.valorant.render import add_overlays

    board = Storyboard(asset_id="a1", duration_s=210, events=EVENTS)
    graph = add_overlays(edits.plain_hud_9x16(), ValorantShort(board, strip=True), 50, 70,
                         str(tmp_path / "o.mp4"))  # fmt: skip
    from ai_video_editor.kda_bar import HudStrip

    g = load_profile("valorant").regions["scoreboard"]
    assert "[valsrc]" + HudStrip(g.x, g.y, g.w, g.h).crop() in graph


def test_mic_on_track_zero_keeps_its_role():
    graph = audio.comms_safe_filter((2, 0), 0, 5)
    mic, game, _mix = graph.split(";")
    assert mic.startswith("[0:a:0]") and mic.endswith("[m]")
    assert game.startswith("[0:a:2]") and game.endswith("[g]")


def test_callouts_only_request_is_not_cropped(tmp_path, monkeypatch):
    from ai_video_editor.routers.edits import ShortOverlaysRequest, _valorant_short

    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    monkeypatch.setattr(settings, "valorant_overlays_enabled", True)
    understand.save_storyboard(_board([]))
    cmds = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: cmds.append(cmd) or (True, None))

    def graph(**kw):
        req = ShortOverlaysRequest(asset_id="a1", start_seconds=140, end_seconds=160, **kw)
        plan = _valorant_short(req, "Valorant")["valorant"]
        edits.apply_short_overlays("v.mp4", str(tmp_path / "o.mp4"), start=140, end=160,
                                   game="Valorant", kda_bar=req.kda_bar, valorant=plan)  # fmt: skip
        return cmds[-1][cmds[-1].index("-filter_complex") + 1]

    only = graph(valorant_callouts=True)
    assert edits.plain_hud_9x16()[:60] in only and ".score.ass" not in only
    both = graph(valorant_callouts=True, kda_bar=True)
    assert edits.plain_hud_9x16()[:60] not in both and ".score.ass" in both


def test_ocr_cache(tmp_path, monkeypatch, calibrated):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    monkeypatch.setattr(settings, "valorant_storyboard_enabled", True)
    video, label = tmp_path / "v.mp4", tmp_path / "l.json"
    video.write_bytes(b"one")
    items = [{"type": e.type, "t_s": e.t_s} for e in EVENTS]
    label.write_text(json.dumps({"duration_s": 210, "events": {"items": items}}))
    hud = ocr.HudRead(scores=SCORES, final=FINAL, end_s=200.0, kda=[_kr(20, 0)])
    calls = []
    monkeypatch.setattr(ocr, "read_hud", lambda p: calls.append(p) or hud)

    def rebuild():
        return understand.understand_game("a1", str(video), events_file=label, force=True)

    first = rebuild()
    assert rebuild() == first and len(calls) == 1
    cache = tmp_path / "plays" / "a1.ocr.json"
    assert ocr.cached_hud(str(video), cache) == hud and len(calls) == 1
    video.write_bytes(b"changed")
    rebuild()
    assert len(calls) == 2
    monkeypatch.setattr(ocr, "OCR_VERSION", ocr.OCR_VERSION + 1)
    rebuild()
    assert len(calls) == 3
    moved = {**ocr.boxes(), "ocr_score_ally": (1, 2, 3, 4)}
    monkeypatch.setattr(ocr, "boxes", lambda: moved)
    rebuild()
    assert len(calls) == 4
    cache.write_text("{broken")
    rebuild()
    assert len(calls) == 5


def test_ocr_cache_write_is_atomic(tmp_path, monkeypatch, calibrated):
    video, cache = tmp_path / "v.mp4", tmp_path / "c" / "a1.ocr.json"
    video.write_bytes(b"one")
    hud = ocr.HudRead(scores=SCORES, final=FINAL, end_s=200.0, kda=[])
    monkeypatch.setattr(ocr, "read_hud", lambda p: hud)
    moved, real = [], ocr.os.replace
    monkeypatch.setattr(ocr.os, "replace", lambda a, b: moved.append(b) or real(a, b))
    assert ocr.cached_hud(str(video), cache) == hud
    assert moved == [cache] and list(cache.parent.iterdir()) == [cache]

    def fail(a, b):
        raise OSError("disk full")

    cache.write_text("old")
    monkeypatch.setattr(ocr.os, "replace", fail)
    assert ocr.cached_hud(str(video), cache) == hud
    assert cache.read_text() == "old" and list(cache.parent.iterdir()) == [cache]
