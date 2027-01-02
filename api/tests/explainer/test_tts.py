"""Tests for TTS integration (fully offline, no real subprocess calls)."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ai_video_editor.explainer.tts import (
    MissingToolError,
    _estimate_word_timings,
    _get_audio_duration,
    synthesize_beat,
    synthesize_narration,
)


class TestEstimateWordTimings:
    def test_empty_text(self):
        timings = _estimate_word_timings("", 5.0)
        assert timings == []

    def test_single_word(self):
        timings = _estimate_word_timings("hello", 2.0)
        assert len(timings) == 1
        assert timings[0].word == "hello"
        assert timings[0].start_s == 0.0
        assert timings[0].end_s == 2.0

    def test_multiple_words(self):
        timings = _estimate_word_timings("hello world test", 3.0)
        assert len(timings) == 3
        assert timings[0].word == "hello"
        assert timings[0].start_s == 0.0
        assert timings[0].end_s == 1.0
        assert timings[1].word == "world"
        assert timings[1].start_s == 1.0
        assert timings[1].end_s == 2.0
        assert timings[2].word == "test"
        assert timings[2].start_s == 2.0
        assert timings[2].end_s == 3.0


class TestGetAudioDuration:
    def test_parses_ffprobe_output(self):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="5.123\n", stderr="")
            duration = _get_audio_duration(Path("/fake/path.wav"))
            assert duration == pytest.approx(5.123)

    def test_raises_on_ffprobe_failure(self):
        from ai_video_editor.explainer.tts import TTSError

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="error")
            with pytest.raises(TTSError):
                _get_audio_duration(Path("/fake/path.wav"))


class TestSynthesizeBeat:
    def test_placeholder_when_no_tts_available(self):
        """Without TTS installed, should create placeholder audio when allowed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch(
                    "ai_video_editor.explainer.tts._kokoro_available",
                    return_value=False,
                ),
                patch(
                    "ai_video_editor.explainer.tts._piper_available",
                    return_value=False,
                ),
                patch("subprocess.run") as mock_run,
            ):
                mock_run.return_value = MagicMock(returncode=0)
                result = synthesize_beat(
                    "Hello world test",
                    Path(tmpdir),
                    0,
                    allow_placeholder=True,
                )

            # Should be marked as placeholder
            assert result.is_placeholder
            assert result.duration_s > 0
            assert len(result.words) == 3
            assert result.words[0].word == "Hello"

    def test_raises_when_no_tts_and_no_placeholder(self):
        """Without TTS and allow_placeholder=False, should raise."""
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch("ai_video_editor.explainer.tts._kokoro_available", return_value=False),
            patch("ai_video_editor.explainer.tts._piper_available", return_value=False),
            pytest.raises(MissingToolError),
        ):
            synthesize_beat(
                "Hello world test",
                Path(tmpdir),
                0,
                allow_placeholder=False,
            )

    def test_word_timing_coverage(self):
        """Word timings should cover the full duration."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch(
                    "ai_video_editor.explainer.tts._kokoro_available",
                    return_value=False,
                ),
                patch(
                    "ai_video_editor.explainer.tts._piper_available",
                    return_value=False,
                ),
                patch("subprocess.run") as mock_run,
            ):
                mock_run.return_value = MagicMock(returncode=0)
                result = synthesize_beat(
                    "One two three four",
                    Path(tmpdir),
                    0,
                    allow_placeholder=True,
                )

            if result.words:
                assert result.words[0].start_s == 0.0
                assert result.words[-1].end_s == pytest.approx(result.duration_s, rel=0.1)

    def test_placeholder_ffmpeg_command(self):
        """Verify the ffmpeg command for placeholder audio."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch(
                    "ai_video_editor.explainer.tts._kokoro_available",
                    return_value=False,
                ),
                patch(
                    "ai_video_editor.explainer.tts._piper_available",
                    return_value=False,
                ),
                patch("subprocess.run") as mock_run,
            ):
                mock_run.return_value = MagicMock(returncode=0)
                synthesize_beat(
                    "Test text",
                    Path(tmpdir),
                    0,
                    allow_placeholder=True,
                )

            # Check ffmpeg was called with correct args
            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            assert "ffmpeg" in cmd[0] or cmd[0] == "ffmpeg"
            assert "-f" in cmd
            assert "lavfi" in cmd


class TestSynthesizeNarration:
    def test_multiple_beats(self):
        """Should synthesize all beats."""
        texts = [
            "First sentence here.",
            "Second sentence follows.",
            "Third one ends it.",
        ]

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch(
                "ai_video_editor.explainer.tts._kokoro_available",
                return_value=False,
            ),
            patch(
                "ai_video_editor.explainer.tts._piper_available",
                return_value=False,
            ),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = MagicMock(returncode=0)
            results = synthesize_narration(texts, Path(tmpdir), allow_placeholder=True)

        assert len(results) == 3
        assert all(r.is_placeholder for r in results)
        assert all(r.duration_s > 0 for r in results)

    def test_empty_beats_list(self):
        """Empty list should return empty results."""
        with tempfile.TemporaryDirectory() as tmpdir:
            results = synthesize_narration([], Path(tmpdir))
        assert results == []
