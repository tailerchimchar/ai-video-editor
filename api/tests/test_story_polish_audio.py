"""story/polish/audio.py: sound cues over the original track, limiter only."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.narration.mix import SfxInput
from ai_video_editor.story.polish import audio
from ai_video_editor.story.polish.audio import audio_cmd, cues_for, resolve_sfx
from ai_video_editor.story.polish.ops import Attribution, ItemPop, PolishError, PolishPlan, SfxAt


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    (tmp_path / "sfx").mkdir()
    return tmp_path


def test_missing_sfx_file_is_an_error(ws):
    with pytest.raises(PolishError, match=r"gong.*gong\.wav not found"):
        resolve_sfx("gong")


def test_resolve_reads_hit_from_sidecar_else_measures(ws, monkeypatch):
    (ws / "sfx" / "gong.wav").write_bytes(b"x")
    (ws / "sfx" / "gong.json").write_text('{"hit_s": 0.12}')
    (ws / "sfx" / "whoosh.wav").write_bytes(b"x")
    monkeypatch.setattr(audio, "sfx_hit_s", lambda p: 0.33)
    assert resolve_sfx("gong") == (ws / "sfx" / "gong.wav", 0.12)
    assert resolve_sfx("whoosh") == (ws / "sfx" / "whoosh.wav", 0.33)


def test_cues_from_item_pop_gong_and_sfx_at(ws, monkeypatch):
    (ws / "sfx" / "gong.wav").write_bytes(b"x")
    (ws / "sfx" / "gong.json").write_text('{"hit_s": 0.12}')
    (ws / "sfx" / "whoosh.wav").write_bytes(b"x")
    (ws / "sfx" / "whoosh.json").write_text('{"hit_s": 0.05}')
    (ws / "k.wav").write_bytes(b"x")
    monkeypatch.setattr(audio, "kaching_path", lambda: ws / "k.wav")
    monkeypatch.setattr(audio, "sfx_hit_s", lambda p: 0.43)
    plan = PolishPlan(
        stem="s",
        ops=[
            ItemPop(item="Cull", at_s=360.2),
            Attribution(text="— SUN TZU", at_s=709.4, until_s=714.0, gong=True),
            SfxAt(name="whoosh", at_s=12.0, volume=0.5),
            ItemPop(item="Cull", at_s=400.0, kaching=False),
        ],
    )
    cues = cues_for(plan)
    assert [(c.path.name, c.at_s, c.hit_s, c.volume) for c in cues] == [
        ("k.wav", 360.2, 0.43, 0.7),
        ("gong.wav", 709.4, 0.12, 1.0),
        ("whoosh.wav", 12.0, 0.05, 0.5),
    ]


def test_audio_cmd_has_limiter_and_no_loudnorm(tmp_path):
    cmd = audio_cmd(Path("n.mp4"), [SfxInput(Path("k.wav"), 10.43, 0.43, 0.7)], tmp_path / "a.m4a")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "adelay=10000|10000" in graph and "volume=0.7" in graph
    assert "amix=inputs=2:duration=first:normalize=0" in graph
    assert "alimiter=limit=0.95" in graph
    for banned in ("loudnorm", "afftdn", "equalizer", "highpass", "acompressor"):
        assert banned not in graph
    assert cmd[cmd.index("-i") + 1] == Path("n.mp4") and cmd[-1] == tmp_path / "a.m4a"
    assert cmd[cmd.index("-c:a") + 1] == "aac"


def test_audio_cmd_without_cues_still_limits(tmp_path):
    cmd = audio_cmd(Path("n.mp4"), [], tmp_path / "a.m4a")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.startswith("[0:a]alimiter=limit=0.95") and "amix" not in graph


def test_wasted_adds_its_sound_cue(ws):
    sfx_dir = ws / "sfx"
    from ai_video_editor.story.polish.ops import PolishPlan, Wasted

    (sfx_dir / "wasted.wav").write_bytes(b"RIFF")
    (sfx_dir / "wasted.json").write_text('{"hit_s": 0.2}')
    cues = cues_for(PolishPlan(stem="s", ops=[Wasted(at_s=10.0)]))
    assert (
        len(cues) == 1 and cues[0].at_s == 10.0 and cues[0].hit_s == 0.2 and cues[0].volume == 0.8
    )
