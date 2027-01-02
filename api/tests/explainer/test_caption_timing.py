"""Tests for alignment fallback, dropped words, and measured caption widths."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PIL import ImageFont
from tests.explainer.test_polish import fake_tts as fake_tts
from tests.explainer.test_review_fixes import isolated_pipeline as isolated_pipeline

from ai_video_editor import caption_metrics
from ai_video_editor.config import Settings
from ai_video_editor.explainer import pipeline, tts
from ai_video_editor.explainer.models import ExplainerScript, WordTiming

_real_synthesize = tts.synthesize_beat
_SCRIPT = "Hello beyond this dark boundary nothing can escape the pull of gravity"


def _mock_audio(monkeypatch, transcript: list[WordTiming], duration: float) -> None:
    monkeypatch.setattr(tts, "_kokoro_available", lambda: False)
    monkeypatch.setattr(tts, "_piper_available", lambda: True)
    monkeypatch.setattr(tts, "_synthesize_piper", lambda *a, **k: duration)
    monkeypatch.setattr(tts, "_get_audio_duration", lambda *a, **k: duration)
    monkeypatch.setattr(tts, "_transcribe_for_word_timings", lambda *a, **k: list(transcript))


def _assert_ordered(words: list[WordTiming], duration: float) -> None:
    for i, word in enumerate(words):
        assert 0 <= word.start_s <= word.end_s <= duration + 1e-9
        if i:
            assert words[i - 1].end_s <= word.start_s + 1e-9


def test_single_heard_word_falls_back_and_records_manifest(
    isolated_pipeline, tmp_path, monkeypatch
):
    assert len(_SCRIPT.split()) == 12
    _mock_audio(monkeypatch, [WordTiming(word="hello", start_s=0.1, end_s=0.6)], 8.0)

    result = _real_synthesize(_SCRIPT, tmp_path / "tts", 0)
    assert [w.word for w in result.words] == _SCRIPT.split()
    assert result.alignment == "estimated_length_weighted"
    assert result.alignment_fallback_reason == "low_match_ratio_and_time_coverage"
    assert result.words[0].start_s == pytest.approx(0.0)
    assert result.words[-1].end_s == pytest.approx(8.0)
    _assert_ordered(result.words, 8.0)
    rates = [(w.end_s - w.start_s) / len(w.word) for w in result.words]
    assert rates == pytest.approx([8.0 / sum(len(w) for w in _SCRIPT.split())] * 12)

    monkeypatch.setattr(
        tts,
        "synthesize_beat",
        lambda text, output_dir, index, **kwargs: _real_synthesize(_SCRIPT, output_dir, index),
    )
    script = ExplainerScript.from_json(
        Path(pipeline.__file__).parent / "sample_scripts" / "event_horizon.json"
    )
    script.beats = script.beats[:1]
    manifest = pipeline.render_explainer(script, tmp_path / "out", with_music=False)
    expected = [
        {
            "beat": 0,
            "method": "estimated_length_weighted",
            "fallback": True,
            "reason": "low_match_ratio_and_time_coverage",
        }
    ]
    assert manifest["word_alignment"] == expected
    assert manifest["alignment_fallback"] is True
    saved = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert saved["word_alignment"] == expected


@pytest.mark.parametrize(
    ("transcript", "reason"),
    [
        ("hello", "low_match_ratio"),
        ("different unknown words here", "low_match_ratio"),
    ],
)
def test_low_word_match_falls_back_despite_full_time_coverage(
    monkeypatch, tmp_path, transcript, reason
):
    tokens = transcript.split()
    step = 3.8 / len(tokens)
    heard = [
        WordTiming(word=w, start_s=0.1 + i * step, end_s=0.1 + (i + 1) * step)
        for i, w in enumerate(tokens)
    ]
    _mock_audio(monkeypatch, heard, 4.0)
    result = tts.synthesize_beat("hello world beyond stars", tmp_path, 0)
    assert result.alignment == "estimated_length_weighted"
    assert result.alignment_fallback_reason == reason


def test_low_time_coverage_falls_back_despite_matching_words(monkeypatch, tmp_path):
    heard = [
        WordTiming(word="hello", start_s=0.1, end_s=0.5),
        WordTiming(word="world", start_s=0.5, end_s=1.0),
    ]
    _mock_audio(monkeypatch, heard, 8.0)
    result = tts.synthesize_beat("hello world", tmp_path, 0)
    assert result.alignment == "estimated_length_weighted"
    assert result.alignment_fallback_reason == "low_time_coverage"


def test_good_alignment_keeps_whisper_timings(monkeypatch, tmp_path):
    heard = [
        WordTiming(word="hello", start_s=0.1, end_s=1.8),
        WordTiming(word="world", start_s=2.0, end_s=3.8),
    ]
    _mock_audio(monkeypatch, heard, 4.0)
    result = tts.synthesize_beat("Hello, world.", tmp_path, 0)
    assert result.alignment == "whisper_script"
    assert result.alignment_fallback_reason is None
    assert [(w.start_s, w.end_s) for w in result.words] == [(w.start_s, w.end_s) for w in heard]


@pytest.mark.parametrize(
    ("script", "heard", "duration"),
    [
        (
            "The event horizon appears",
            [
                WordTiming(word="The", start_s=0.0, end_s=0.3),
                WordTiming(word="event", start_s=0.3, end_s=0.8),
                WordTiming(word="appears", start_s=0.8, end_s=1.3),
            ],
            1.3,
        ),
        (
            "The event horizon appears",
            [
                WordTiming(word="The", start_s=0.0, end_s=0.3),
                WordTiming(word="event", start_s=0.3, end_s=0.8),
                WordTiming(word="appears", start_s=0.86, end_s=1.3),
            ],
            1.3,
        ),
        (
            "The event a horizon appears",
            [
                WordTiming(word="The", start_s=0.0, end_s=0.3),
                WordTiming(word="event", start_s=0.3, end_s=0.8),
                WordTiming(word="appears", start_s=0.8, end_s=1.3),
            ],
            1.3,
        ),
        (
            "The event horizon appears now",
            [
                WordTiming(word="The", start_s=0.0, end_s=1.5),
                WordTiming(word="event", start_s=1.5, end_s=1.6),
                WordTiming(word="appears", start_s=1.6, end_s=1.7),
                WordTiming(word="now", start_s=1.7, end_s=2.0),
            ],
            2.0,
        ),
        (
            "horizon appears",
            [WordTiming(word="appears", start_s=0.0, end_s=1.0)],
            1.0,
        ),
        (
            "event horizon",
            [WordTiming(word="event", start_s=0.0, end_s=1.0)],
            1.0,
        ),
    ],
)
def test_dropped_words_get_minimum_duration(script, heard, duration):
    result = tts._align_to_script(script, heard, duration)
    assert [w.word for w in result] == script.split()
    _assert_ordered(result, duration)
    recognized = {w.word for w in heard}
    for word in result:
        if word.word not in recognized:
            assert word.end_s - word.start_s >= 0.18 - 1e-9


def test_dropped_word_uses_sufficient_gap_without_changing_neighbors():
    heard = [
        WordTiming(word="event", start_s=0.0, end_s=0.4),
        WordTiming(word="appears", start_s=0.8, end_s=1.2),
    ]
    result = tts._align_to_script("event horizon appears", heard, 1.2)
    assert [(w.start_s, w.end_s) for w in result] == [(0.0, 0.4), (0.4, 0.8), (0.8, 1.2)]


def test_font_measurement_converts_pil_width_for_libass(monkeypatch):
    path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    if not path.is_file():
        found = caption_metrics._find_font("Impact")
        if found is None:
            pytest.skip("No caption font installed")
        path = found[0]
    monkeypatch.setattr(caption_metrics, "_CACHE", {})
    monkeypatch.setattr(caption_metrics, "_find_font", lambda family: (path, 0))
    measure = caption_metrics.load_caption_font("Impact")
    assert measure is not None
    font = ImageFont.truetype(str(path), 1000)
    expected = font.getlength("EVENT HORIZON") / 1000 * caption_metrics._libass_scale(path)
    assert measure("EVENT HORIZON") == pytest.approx(expected)
    assert measure("IIII") < measure("WWWW")


def _caption_size(path: Path) -> int:
    body = next(
        line.split(",", 9)[9]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("Dialogue:")
    )
    match = re.search("fs([0-9]+)", body)
    return int(match.group(1)) if match else 108


@pytest.mark.parametrize("failure", ["missing", "broken"])
def test_caption_width_falls_back_when_font_unavailable(monkeypatch, tmp_path, failure):
    monkeypatch.setattr(caption_metrics, "_CACHE", {})
    path = tmp_path / "broken.ttf"
    path.write_bytes(b"not a font")
    monkeypatch.setattr(
        caption_metrics,
        "_find_font",
        lambda family: None if failure == "missing" else (path, 0),
    )
    assert caption_metrics.load_caption_font("Impact") is None
    words = [{"word": "SUPERCALIFRAGILISTIC", "start_s": 0.0, "end_s": 1.0}]
    out = tmp_path / "captions.ass"
    pipeline._create_caption_ass(words, 1.0, out)
    from ai_video_editor.caption_ass import CaptionLook, SafeBand, build_caption_ass

    expected = build_caption_ass(
        [{"word": "SUPERCALIFRAGILISTIC", "start": 0.0, "end": 1.0}],
        preset="pop",
        play_w=1080,
        play_h=1920,
        look=CaptionLook(size=72, margin_x=60),
        band=SafeBand(top=750, bottom=1150),
        fit_band=True,
    )
    assert out.read_text(encoding="utf-8") == expected

    monkeypatch.setattr(
        caption_metrics, "load_caption_font", lambda family: lambda text: len(text) * 0.25
    )
    pipeline._create_caption_ass(words, 1.0, out)
    measured = _caption_size(out)
    out.write_text(expected, encoding="utf-8")
    assert measured == 108
    assert measured > _caption_size(out)


def test_base_directory_description_documents_non_editable_installs():
    description = Settings.model_fields["explainer_base_dir"].description
    assert description is not None
    assert "non-editable installs" in description
    assert "must be set" in description
