"""Tests for Manim rendering (stub mode, no Manim required)."""

import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_video_editor.explainer.manim_render import (
    MissingToolError,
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
        """Without Manim installed, should create placeholder video when allowed."""
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ),
        ):
            path = render_manim_scene(
                "TestScene",
                Path(tmpdir),
                5.0,
                equation="E = mc^2",
                allow_placeholder=True,
            )

            # Should return a path with _placeholder suffix
            assert "_placeholder" in path.name

    def test_raises_when_manim_unavailable_and_no_placeholder(self):
        """Without Manim and allow_placeholder=False, should raise."""
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ),
            pytest.raises(MissingToolError),
        ):
            render_manim_scene(
                "TestScene",
                Path(tmpdir),
                5.0,
                equation="E = mc^2",
                allow_placeholder=False,
            )

    def test_equation_scene_generates_py_file(self):
        """When equation is provided with placeholder mode, no error is raised."""
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch(
                "ai_video_editor.explainer.manim_render._manim_available",
                return_value=False,
            ),
        ):
            path = render_manim_scene(
                "EquationScene",
                Path(tmpdir),
                5.0,
                equation="F = ma",
                allow_placeholder=True,
            )
            # Should create placeholder output
            assert "_placeholder" in path.name

    def test_sim_data_scene(self):
        """Should handle simulation data path in placeholder mode."""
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
                    allow_placeholder=True,
                )

            assert "_placeholder" in path.name


class TestManimAvailable:
    def test_returns_bool(self):
        result = _manim_available()
        assert isinstance(result, bool)
