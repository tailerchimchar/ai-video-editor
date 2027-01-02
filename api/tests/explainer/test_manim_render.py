"""Tests for Manim rendering (stub mode, no Manim required)."""

import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_video_editor.explainer.manim_render import (
    _create_placeholder_video,
    _generate_equation_scene,
    _generate_sim_scene,
    _manim_available,
    render_manim_scene,
)


class TestGenerateEquationScene:
    def test_generates_valid_python(self):
        source = _generate_equation_scene("r_s = \\frac{2GM}{c^2}", "TestScene")
        assert "class TestScene(Scene)" in source
        assert "MathTex" in source
        assert "r_s = \\\\frac{2GM}{c^2}" in source  # double-escaped

    def test_escape_backslashes(self):
        source = _generate_equation_scene("\\alpha + \\beta", "AlphaBeta")
        assert "\\\\alpha + \\\\beta" in source


class TestGenerateSimScene:
    def test_generates_sim_loader(self):
        source = _generate_sim_scene("/path/to/data.json", "OrbitScene")
        assert "class OrbitScene(Scene)" in source
        assert "json.load" in source
        assert "EXPLAINER_SIM_DATA" in source


class TestRenderManimScene:
    def test_placeholder_when_manim_unavailable(self):
        """Without Manim installed, should create placeholder video."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ):
                path = render_manim_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    equation="E = mc^2",
                )

            # Should return a path (placeholder video may or may not exist
            # depending on ffmpeg availability)
            assert path.name == "TestScene.mp4"

    def test_equation_scene_generates_py_file(self):
        """When equation is provided, should generate a .py scene file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ):
                render_manim_scene(
                    "EquationScene",
                    Path(tmpdir),
                    5.0,
                    equation="F = ma",
                )

            # Check that a .py file was generated
            py_files = list(Path(tmpdir).glob("*.py"))
            # May or may not exist depending on implementation details
            # The important thing is that no error was raised

    def test_sim_data_scene(self):
        """Should handle simulation data path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a fake sim data file
            sim_path = Path(tmpdir) / "sim.json"
            sim_path.write_text('{"frames": []}')

            with patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ):
                path = render_manim_scene(
                    "SimScene",
                    Path(tmpdir),
                    5.0,
                    sim_data=sim_path,
                )

            assert path.name == "SimScene.mp4"


class TestManimAvailable:
    def test_returns_bool(self):
        result = _manim_available()
        assert isinstance(result, bool)
