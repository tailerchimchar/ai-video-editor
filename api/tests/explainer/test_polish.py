"""Tests for script-aligned captions, caption bounds, and Kokoro path resolution."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
from tests.explainer.test_review_fixes import isolated_pipeline as isolated_pipeline

from ai_video_editor.caption_metrics import load_caption_font
from ai_video_editor.config import Settings, settings
from ai_video_editor.explainer import pipeline, tts
from ai_video_editor.explainer.models import WordTiming

_real_synthesize = tts.synthesize_beat


def _timed(text: str) -> list[WordTiming]:
    return [
        WordTiming(word=w, start_s=round(0.2 + i * 0.5, 3), end_s=round(0.6 + i * 0.5, 3))
        for i, w in enumerate(text.split())
    ]


@pytest.fixture
def fake_tts(monkeypatch):
    monkeypatch.setattr(tts, "_kokoro_available", lambda: False)
    monkeypatch.setattr(tts, "_piper_available", lambda: True)
    monkeypatch.setattr(tts, "_synthesize_piper", lambda *a, **k: 4.0)
    monkeypatch.setattr(tts, "_get_audio_duration", lambda *a, **k: 4.0)

    def install(transcript: str):
        heard = _timed(transcript)
        if heard:
            step = 3.6 / len(heard)
            heard = [
                WordTiming(
                    word=w.word,
                    start_s=round(0.2 + i * step, 3),
                    end_s=round(0.2 + (i + 1) * step, 3),
                )
                for i, w in enumerate(heard)
            ]
        words = [
            types.SimpleNamespace(word=" " + w.word, start=w.start_s, end=w.end_s) for w in heard
        ]
        whisper = MagicMock()
        whisper.return_value.transcribe.return_value = (
            [types.SimpleNamespace(words=words)],
            None,
        )
        monkeypatch.setitem(
            sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=whisper)
        )
        return heard

    return install


def test_misspelled_transcript_uses_script_spelling(fake_tts, tmp_path):
    heard = fake_tts("The swordskild radius")
    result = tts.synthesize_beat("The Schwarzschild radius", tmp_path, 2)

    assert [w.word for w in result.words] == ["The", "Schwarzschild", "radius"]
    assert [(w.start_s, w.end_s) for w in result.words] == [(w.start_s, w.end_s) for w in heard]
    assert result.alignment == "whisper_script"
    assert result.alignment_fallback_reason is None


@pytest.mark.parametrize(
    ("script", "heard"),
    [
        ("About nine millimeters across.", "About 9 mm across."),
        ("The black hole grows.", "Oh the blackhole grows."),
        ("Now the event horizon is here.", "the event horizon"),
        ("A black hole.", "A very very black hole."),
    ],
)
def test_alignment_handles_split_missing_and_extra_words(script, heard):
    result = tts._align_to_script(script, _timed(heard), 5.0)
    assert [w.word for w in result] == script.split()
    assert all(0 <= w.start_s <= w.end_s <= 5.0 for w in result)
    assert [w.start_s for w in result] == sorted(w.start_s for w in result)


def test_script_alignment_error_keeps_estimated_fallback(fake_tts, tmp_path, monkeypatch):
    fake_tts("hello world")

    def fail(*args, **kwargs):
        raise ValueError("bad alignment")

    monkeypatch.setattr(tts, "_align_to_script", fail)
    result = tts.synthesize_beat("Hello, world.", tmp_path, 0)
    assert [w.word for w in result.words] == ["Hello,", "world."]
    assert result.alignment == "estimated"
    assert result.alignment_fallback_reason == "script_alignment_error"


def test_manifest_records_script_alignment(fake_tts, isolated_pipeline, tmp_path, monkeypatch):
    from ai_video_editor.explainer.models import ExplainerScript

    fake_tts("The swordskild radius")
    monkeypatch.setattr(
        tts,
        "synthesize_beat",
        lambda text, output_dir, index, **kwargs: _real_synthesize(
            "The Schwarzschild radius", output_dir, index
        ),
    )
    script = ExplainerScript.from_json(
        Path(pipeline.__file__).parent / "sample_scripts" / "event_horizon.json"
    )
    script.beats = script.beats[:1]
    manifest = pipeline.render_explainer(script, tmp_path / "out", with_music=False)
    assert manifest["word_alignment"] == [
        {"beat": 0, "method": "whisper_script", "fallback": False, "reason": None}
    ]
    assert manifest["alignment_fallback"] is False
    ass = (tmp_path / "out" / "_work" / "captions.ass").read_text(encoding="utf-8")
    assert "SCHWARZSCHILD" in ass
    assert "SWORDSKILD" not in ass


@pytest.mark.parametrize("equation", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "The event horizon",
        "NOTHING gets back",
        "EVERYTHING EXTRAORDINARILY WIDE",
        "WWWWWWWWWWWWWWWWWWWW MMMMMMMMMMMMMMMMMMMM",
        "X" * 120,
    ],
)
def test_caption_layout_fits_band(text, equation, tmp_path):
    words = [
        {"word": w, "start_s": i * 0.4, "end_s": (i + 1) * 0.4} for i, w in enumerate(text.split())
    ]
    path = tmp_path / "captions.ass"
    pipeline._create_caption_ass(words, 4.0, path, equation=equation)
    top, bottom = (1300, 1620) if equation else (750, 1150)
    events = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("Dialogue:")
    ]
    assert events
    for event in events:
        body = event.split(",", 9)[9]
        position = re.search(r",(\d+)\)", body.split("{", 2)[1])
        assert position is not None
        center = int(position.group(1))
        assert center == (top + bottom) // 2
        size_match = re.search("fs([0-9]+)", body)
        size = int(size_match.group(1)) if size_match else 108
        count = body.count("\\N") + 1
        assert count <= 2
        height = count * size * 1.4 + 2 * 10.5
        assert center - height / 2 >= top
        assert center + height / 2 <= bottom


@pytest.mark.real_ffmpeg
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
@pytest.mark.parametrize("equation", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "The event horizon",
        "EVERYTHING EXTRAORDINARILY WIDE",
        "SUPERCALIFRAGILISTIC",
        "WWWWWWWWWWWWWWWWWWWW MMMMMMMMMMMMMMMMMMMM",
        "X" * 120,
    ],
)
def test_rendered_captions_stay_inside_band(equation, text, tmp_path):
    path = tmp_path / "captions.ass"
    tokens = text.split()
    step = 0.9 / len(tokens)
    words = [
        {"word": w, "start_s": i * step, "end_s": (i + 1) * step} for i, w in enumerate(tokens)
    ]
    pipeline._create_caption_ass(words, 1.0, path, equation=equation)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=1080x1920:r=10:d=1",
            "-vf",
            f"ass={path.as_posix()}" if sys.platform != "win32" else pipeline._ass_filter(path),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=60,
    )
    frames = np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, 1920, 1080)
    ys, xs = np.where((frames > 30).any(axis=0))
    assert len(ys) > 0
    top, bottom = (1300, 1620) if equation else (867, 1052)
    assert ys.min() >= top
    assert ys.max() <= bottom
    assert xs.min() >= 90 and xs.max() <= 990
    width = int(xs.max() - xs.min() + 1)
    assert width <= 900
    measure = load_caption_font("Impact")
    assert measure is not None or shutil.which("fc-match") is None
    if measure is not None:
        if text in ("WWWWWWWWWWWWWWWWWWWW MMMMMMMMMMMMMMMMMMMM", "X" * 120):
            # Long captions that must shrink should still use most of the available width.
            assert width >= 700
        if len(tokens) == 1:
            body = next(
                line.split(",", 9)[9]
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.startswith("Dialogue:")
            )
            match = re.search(r"fs([0-9]+)", body)
            size = int(match.group(1)) if match else 108
            predicted = measure(text) * size * 1.15
            assert predicted * 0.8 <= width <= predicted + 60
        if text == "SUPERCALIFRAGILISTIC":
            assert width > 400


def test_kokoro_relative_paths_are_independent_of_cwd(tmp_path, monkeypatch):
    base = tmp_path / "base"
    voices_dir = base / "voices"
    voices_dir.mkdir(parents=True)
    model = voices_dir / "kokoro-v1.0.onnx"
    voices = voices_dir / "voices-v1.0.bin"
    model.touch()
    voices.touch()
    other = tmp_path / "other"
    other.mkdir()

    monkeypatch.setattr(settings, "explainer_base_dir", base)
    monkeypatch.setattr(
        settings,
        "explainer_kokoro_model_path",
        Settings.model_fields["explainer_kokoro_model_path"].default,
    )
    monkeypatch.setattr(
        settings,
        "explainer_kokoro_voices_path",
        Settings.model_fields["explainer_kokoro_voices_path"].default,
    )
    kokoro = MagicMock()
    kokoro.return_value.create.return_value = (np.ones(2400, dtype=np.float32), 24000)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=kokoro))
    monkeypatch.setitem(sys.modules, "soundfile", types.SimpleNamespace(write=MagicMock()))

    monkeypatch.chdir(other)
    tts._synthesize_kokoro("hello", tmp_path / "out.wav")
    kokoro.assert_called_once_with(str(model), str(voices))

    # Explicit None settings use the same base directory.
    monkeypatch.setattr(settings, "explainer_kokoro_model_path", None)
    monkeypatch.setattr(settings, "explainer_kokoro_voices_path", None)
    tts._synthesize_kokoro("hello", tmp_path / "out.wav")
    assert kokoro.call_args[0] == (str(model), str(voices))

    absolute = tmp_path / "absolute.onnx"
    absolute.touch()
    tts._synthesize_kokoro("hello", tmp_path / "out.wav", model_path=absolute)
    assert kokoro.call_args[0] == (str(absolute), str(voices))

    root = Path(pipeline.__file__).resolve().parents[4]
    assert Settings.model_fields["explainer_base_dir"].default == root
