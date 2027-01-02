"""Tests for the explainer pipeline (fully offline, no real subprocess calls)."""

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ai_video_editor.explainer.models import (
    Beat,
    ExplainerScript,
    VisualSpec,
    VisualType,
)
from ai_video_editor.explainer.pipeline import (
    ExplainerDisabledError,
    ExplainerError,
    _ass_filter,
    _encode_opts,
    _escape_ass_path,
    _slugify,
)


class TestSlugify:
    """C4: Test output directory slugification."""

    def test_basic_slug(self):
        assert _slugify("Hello World") == "hello_world"

    def test_removes_apostrophes(self):
        assert _slugify("What's happening") == "whats_happening"

    def test_removes_special_chars(self):
        assert _slugify('Test: A "Great" Video?') == "test_a_great_video"

    def test_removes_windows_unsafe_chars(self):
        assert _slugify("File<>:Name") == "filename"

    def test_truncates_long_names(self):
        long_name = "a" * 100
        slug = _slugify(long_name)
        assert len(slug) <= 50

    def test_empty_becomes_untitled(self):
        assert _slugify("") == "untitled"
        assert _slugify("???") == "untitled"


class TestEscapeAssPath:
    """C1: Test Windows path escaping for ASS filter."""

    def test_unix_path_unchanged(self):
        assert _escape_ass_path("/home/user/file.ass") == "/home/user/file.ass"

    def test_windows_path_escaped(self):
        assert _escape_ass_path("C:\\Users\\test\\file.ass") == "C\\:/Users/test/file.ass"

    def test_backslashes_to_forward(self):
        assert _escape_ass_path("path\\to\\file") == "path/to/file"

    def test_colon_escaped(self):
        assert _escape_ass_path("C:") == "C\\:"


class TestAssFilter:
    """C1: Test ASS filter string generation."""

    def test_simple_path(self):
        result = _ass_filter(Path("/tmp/captions.ass"))
        assert result == "ass='/tmp/captions.ass'"

    def test_windows_path(self):
        with patch("ai_video_editor.explainer.pipeline._escape_ass_path") as mock:
            mock.return_value = "C\\:/Users/test/captions.ass"
            result = _ass_filter(Path("C:\\Users\\test\\captions.ass"))
            assert "C\\:/Users/test/captions.ass" in result


class TestEncodeOpts:
    def test_returns_list(self):
        opts = _encode_opts()
        assert isinstance(opts, list)
        assert len(opts) > 0
        assert "-c:v" in opts


class TestExplainerError:
    def test_is_runtime_error(self):
        err = ExplainerError("test")
        assert isinstance(err, RuntimeError)


class TestExplainerDisabledError:
    def test_is_explainer_error(self):
        err = ExplainerDisabledError("test")
        assert isinstance(err, ExplainerError)


class TestRenderExplainer:
    """I5: Tests for the main render_explainer function."""

    def test_raises_when_disabled(self):
        """Should raise ExplainerDisabledError when flag is off."""
        script = ExplainerScript(
            title="Test",
            beats=[
                Beat(
                    narration="Test narration",
                    visual=VisualSpec(type=VisualType.MANIM, scene="TestScene"),
                )
            ],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            # The settings are already pinned off in conftest
            from ai_video_editor.explainer.pipeline import render_explainer

            with pytest.raises(ExplainerDisabledError):
                render_explainer(script, Path(tmpdir))


class TestRenderBeat:
    """I5: Tests for render_beat function."""

    def test_duration_override_extends_not_shortens(self):
        """I2: Duration override should only extend, not shorten."""
        beat = Beat(
            narration="Test",
            visual=VisualSpec(type=VisualType.MANIM, scene="TestScene"),
            duration_override_s=10.0,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            audio_result = MagicMock()
            audio_result.duration_s = 5.0  # Audio is shorter
            audio_result.is_placeholder = False
            audio_result.audio_path = Path(tmpdir) / "audio.wav"

            with (
                patch("ai_video_editor.explainer.pipeline.get_renderer") as mock_renderer,
                patch("ai_video_editor.explainer.pipeline._normalize_beat"),
            ):
                mock_renderer_instance = MagicMock()
                mock_renderer_instance.render.return_value = (
                    Path(tmpdir) / "video.mp4",
                    False,
                )
                mock_renderer.return_value = mock_renderer_instance

                from ai_video_editor.explainer.pipeline import render_beat

                _, _, actual_duration = render_beat(beat, 0, audio_result, Path(tmpdir))

            # Should use the override since it's longer
            assert actual_duration == 10.0


class TestExplainerScriptHelpers:
    def test_script_word_count(self):
        script = ExplainerScript(
            title="Test",
            beats=[
                Beat(
                    narration="One two three",
                    visual=VisualSpec(type=VisualType.MANIM, scene="S1"),
                ),
                Beat(
                    narration="Four five",
                    visual=VisualSpec(type=VisualType.MANIM, scene="S2"),
                ),
            ],
        )
        assert script.total_narration_words() == 5

    def test_script_to_json(self):
        script = ExplainerScript(
            title="Test Script",
            beats=[
                Beat(
                    narration="Test narration",
                    visual=VisualSpec(type=VisualType.MANIM, scene="TestScene"),
                )
            ],
        )
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            script.to_json(f.name)
            loaded = json.loads(Path(f.name).read_text())
            assert loaded["title"] == "Test Script"

    def test_beat_visual_types(self):
        for vtype in VisualType:
            if vtype == VisualType.IMAGE:
                spec = VisualSpec(type=vtype, image="/path/to/image.png")
            else:
                spec = VisualSpec(type=vtype, scene="TestScene")
            assert spec.type == vtype
