"""Tests for the explainer pipeline (integration, stub mode)."""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Set required env vars before importing modules that use settings
os.environ.setdefault("OUTPLAYED_MEDIA_DIR", "/tmp/outplayed")
os.environ.setdefault("WORKSPACE_DIR", "/tmp/workspace")

from ai_video_editor.explainer.models import (
    Beat,
    ExplainerScript,
    VisualSpec,
    VisualType,
)
from ai_video_editor.explainer.pipeline import (
    ExplainerError,
    _encode_opts,
)


class TestEncodeOpts:
    def test_returns_list(self):
        opts = _encode_opts()
        assert isinstance(opts, list)
        assert "-c:v" in opts
        assert "-c:a" in opts


class TestExplainerPipeline:
    """Integration tests that don't require Manim/Piper/ffmpeg."""

    @pytest.fixture
    def simple_script(self):
        return ExplainerScript(
            title="Test Script",
            channel_name="Test Channel",
            duration_target_s=45,
            beats=[
                Beat(
                    narration="First beat narration.",
                    visual=VisualSpec(type=VisualType.MANIM, scene="FirstScene"),
                ),
                Beat(
                    narration="Second beat with equation.",
                    equation="E = mc^2",
                    visual=VisualSpec(type=VisualType.MANIM, scene="EquationScene"),
                ),
            ],
        )

    def test_script_word_count(self, simple_script):
        """Verify word counting works."""
        # "First beat narration." = 3 words
        # "Second beat with equation." = 4 words
        assert simple_script.total_narration_words() == 7

    def test_script_to_json(self, simple_script):
        """Script should serialize to JSON."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as f:
            simple_script.to_json(f.name)
            data = json.loads(Path(f.name).read_text())

        assert data["title"] == "Test Script"
        assert len(data["beats"]) == 2
        assert data["beats"][1]["equation"] == "E = mc^2"
        Path(f.name).unlink()

    def test_beat_visual_types(self):
        """Test all visual types are handled."""
        manim_beat = Beat(
            narration="Manim test",
            visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
        )
        assert manim_beat.visual.type == VisualType.MANIM

        blender_beat = Beat(
            narration="Blender test",
            visual=VisualSpec(type=VisualType.BLENDER, scene="Test"),
        )
        assert blender_beat.visual.type == VisualType.BLENDER

        image_beat = Beat(
            narration="Image test",
            visual=VisualSpec(type=VisualType.IMAGE, image="/path/to/img.png"),
        )
        assert image_beat.visual.type == VisualType.IMAGE


class TestExplainerError:
    def test_is_runtime_error(self):
        err = ExplainerError("Test error")
        assert isinstance(err, RuntimeError)
        assert str(err) == "Test error"
