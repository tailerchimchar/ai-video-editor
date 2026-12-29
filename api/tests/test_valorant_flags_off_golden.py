"""With the overlay-polish flags off, Valorant renders match master before them.

The golden file was captured from master at 8ddc1a3. This module only uses what
existed there.
"""

import json
from pathlib import Path

from ai_video_editor import caption_ass_wire, edits, short_overlays_wire
from ai_video_editor import compile as comp
from ai_video_editor.config import Settings, settings
from ai_video_editor.title_banner import TitleSpec
from ai_video_editor.valorant import audio, pipeline
from ai_video_editor.valorant.models import (
    Event,
    Kda,
    KdaRead,
    Kill,
    Outcome,
    Round,
    Score,
    Storyboard,
    Window,
)
from ai_video_editor.valorant.render import ValorantShort

GOLDEN = Path(__file__).parent / "fixtures" / "valorant_flags_off_golden.json"


def _round(i, start, **kw):
    return Round(
        id=f"r{i}",
        number=i,
        number_exact=True,
        start_s=start,
        end_s=start + 100,
        score=Score(ally=12, enemy=10 + i),
        kills=[Kill(t_s=start + k) for k in (10, 20, 30)],
        kda_before=Kda(kills=3 * i, deaths=i),
        window=Window(start_s=start, payoff_s=start + 30, end_s=start + 40),
        **kw,
    )


def _board():
    rounds = [
        _round(1, 100, match_point=True),
        _round(2, 200, outcome=Outcome(clutch=True, clutch_size=2, clutch_s=215)),
    ]
    return Storyboard(
        asset_id="a1",
        duration_s=400,
        ocr=True,
        rounds=rounds,
        events=[Event(type="kill", t_s=k.t_s) for r in rounds for k in r.kills],
        kda_reads=[
            KdaRead(t_s=90, kda=Kda(kills=3, deaths=1)),
            KdaRead(t_s=119.5, kda=Kda(kills=5, deaths=1)),
        ],
    )


def test_flags_off_output_matches_master(monkeypatch, tmp_path):
    cmds = []
    monkeypatch.setattr(edits, "_run_ffmpeg", lambda cmd: cmds.append(cmd) or (True, None))
    monkeypatch.setattr(comp, "_concat", lambda parts, out: (True, None))
    monkeypatch.setattr("ai_video_editor.candidates.mic_track.probe_audio_streams", lambda p: [])
    monkeypatch.setattr(audio, "pick_tracks", lambda s, layout: (1, 2))
    for mod in (caption_ass_wire, short_overlays_wire):
        monkeypatch.setattr(mod, "fonts_dir_and_family", lambda: ("/fonts", "Impact"))
    for name in ("ffmpeg_path", "ffmpeg_video_codec", "ffmpeg_video_codec_opts", "shorts_zoom_out"):
        monkeypatch.setattr(settings, name, Settings.model_fields[name].default)
    monkeypatch.setattr(settings, "valorant_overlays_enabled", True)
    monkeypatch.setattr(settings, "valorant_comms_safe_audio_enabled", True)

    board = _board()
    plan = ValorantShort(board, strip=True, callouts=True, safe_audio=True, mutes=[(125, 127)])
    words = [{"word": "hello", "start": 119.5, "end": 121.0}]
    segs = [{"start_seconds": 119.5, "end_seconds": 121.0, "text": "hello", "words": words}]
    edits.apply_short_overlays(
        "v.mp4",
        str(tmp_path / "one.mp4"),
        start=100,
        end=140,
        game="valorant",
        title=TitleSpec("Golden title"),
        segments=segs,
        caption_style="pop",
        valorant=plan,
    )
    pipeline.render_montage(board, board.rounds, "v.mp4", tmp_path / "m.mp4", [(205, 206)])

    root = tmp_path.as_posix()
    got = {
        "commands": [[arg.replace(root, "OUT") for arg in cmd] for cmd in cmds],
        "sidecars": {
            f.name: f.read_text(encoding="utf-8").splitlines()
            for f in sorted(tmp_path.glob("*.ass"))
        },
    }
    assert got == json.loads(GOLDEN.read_text(encoding="utf-8"))
