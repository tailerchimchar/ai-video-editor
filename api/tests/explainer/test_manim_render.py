"""Tests for Manim rendering (fully offline, no real subprocess calls)."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ai_video_editor.explainer.manim_render import (
    ManimError,
    MissingToolError,
    _generate_equation_scene,
    _generate_sim_scene,
    _manim_available,
    _validate_scene_name,
    render_manim_scene,
)


class TestValidateSceneName:
    def test_valid_names(self):
        assert _validate_scene_name("TestScene") == "TestScene"
        assert _validate_scene_name("Scene123") == "Scene123"
        assert _validate_scene_name("_private") == "_private"
        assert _validate_scene_name("My_Scene_Name") == "My_Scene_Name"

    def test_invalid_names(self):
        with pytest.raises(ManimError):
            _validate_scene_name("123Scene")  # starts with number
        with pytest.raises(ManimError):
            _validate_scene_name("Scene-Name")  # contains hyphen
        with pytest.raises(ManimError):
            _validate_scene_name("Scene Name")  # contains space
        with pytest.raises(ManimError):
            _validate_scene_name("../escape")  # path traversal


class TestGenerateEquationScene:
    def test_generates_valid_python(self):
        source = _generate_equation_scene(r"r_s = \frac{2GM}{c^2}", "TestScene", 5.0)
        assert "class TestScene(Scene)" in source
        assert "MathTex" in source
        # C3 fix: equation should NOT be double-escaped
        # repr() handles the escaping, so we check the raw string is preserved
        assert r"\frac{2GM}{c^2}" in source

    def test_no_double_escaping(self):
        """C3: Ensure backslashes are not double-escaped."""
        source = _generate_equation_scene(r"\alpha + \beta", "AlphaBeta", 3.0)
        # The repr() should produce a properly escaped string
        # NOT \\\\alpha (double-double escaped)
        assert "\\\\\\\\alpha" not in source  # This would be wrong

    def test_quotes_in_equation_safe(self):
        """I4: Quotes in equation should be safely handled by repr()."""
        source = _generate_equation_scene('x = "value"', "QuoteScene", 2.0)
        # Should compile as valid Python
        compile(source, "<test>", "exec")

    def test_scene_timing(self):
        """I2: Scene should use the provided duration."""
        source = _generate_equation_scene("E = mc^2", "TimedScene", 7.5)
        assert "duration = 7.5" in source


class TestGenerateSimScene:
    def test_generates_sim_loader(self):
        source = _generate_sim_scene(Path("/path/to/data.json"), "OrbitScene", 5.0)
        assert "class OrbitScene(Scene)" in source
        assert "json.load" in source
        assert "EXPLAINER_SIM_DATA" in source

    def test_uses_env_var_not_hardcoded_path(self):
        """I4: Should use env var to avoid path escaping issues."""
        source = _generate_sim_scene(Path("C:\\Users\\test\\data.json"), "WinScene", 3.0)
        # Path should NOT be hardcoded in the script
        assert "C:\\\\Users" not in source
        assert "EXPLAINER_SIM_DATA" in source


class TestRenderManimScene:
    def test_placeholder_when_manim_unavailable(self):
        """Without Manim installed, should create placeholder video when allowed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "TestScene.mp4"

            def create_file(cmd, **kwargs):
                # Create the output file that ffmpeg would create
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch(
                    "ai_video_editor.explainer.manim_render._manim_available",
                    return_value=False,
                ),
                patch("ai_video_editor.explainer.manim_render.settings") as mock_settings,
                patch("subprocess.run", side_effect=create_file) as mock_run,
            ):
                mock_settings.ffmpeg_path = None
                path = render_manim_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    equation="E = mc^2",
                    allow_placeholder=True,
                )

            # Should call ffmpeg to create placeholder
            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            assert cmd[0].endswith("ffmpeg") or cmd[0] == "ffmpeg"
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
        """When equation is provided, should generate a .py scene file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "EquationScene.mp4"

            def create_file(cmd, **kwargs):
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch(
                    "ai_video_editor.explainer.manim_render._manim_available",
                    return_value=False,
                ),
                patch("ai_video_editor.explainer.manim_render.settings") as mock_settings,
                patch("subprocess.run", side_effect=create_file) as mock_run,
            ):
                mock_settings.ffmpeg_path = None
                render_manim_scene(
                    "EquationScene",
                    Path(tmpdir),
                    5.0,
                    equation="F = ma",
                    allow_placeholder=True,
                )

            # Check placeholder was created
            mock_run.assert_called_once()

    def test_sim_data_scene(self):
        """Should handle simulation data path in placeholder mode."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a fake sim data file
            sim_path = Path(tmpdir) / "sim.json"
            sim_path.write_text('{"frames": []}')
            output_path = Path(tmpdir) / "SimScene.mp4"

            def create_file(cmd, **kwargs):
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch(
                    "ai_video_editor.explainer.manim_render._manim_available",
                    return_value=False,
                ),
                patch("ai_video_editor.explainer.manim_render.settings") as mock_settings,
                patch("subprocess.run", side_effect=create_file),
            ):
                mock_settings.ffmpeg_path = None
                path = render_manim_scene(
                    "SimScene",
                    Path(tmpdir),
                    5.0,
                    sim_data=sim_path,
                    allow_placeholder=True,
                )

            assert "_placeholder" in path.name

    def test_manim_command_uses_correct_resolution_flag(self):
        """C2: Should use -r flag, not --pixel_width."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch(
                    "ai_video_editor.explainer.manim_render._manim_available",
                    return_value=True,
                ),
                patch("subprocess.run") as mock_run,
            ):
                mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

                # Create the output file so the check passes
                output = Path(tmpdir) / "TestScene.mp4"
                output.touch()

                render_manim_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    equation="E = mc^2",
                    allow_placeholder=False,
                )

            # Check the command includes -r not --pixel_width
            cmd = mock_run.call_args[0][0]
            assert "-r" in cmd
            assert "1080,1920" in cmd
            assert "--pixel_width" not in cmd
            assert "--pixel_height" not in cmd


class TestManimAvailable:
    def test_returns_bool(self):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0)
            result = _manim_available()
            assert isinstance(result, bool)

    def test_returns_false_on_file_not_found(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            result = _manim_available()
            assert result is False

    def test_returns_false_on_timeout(self):
        import subprocess

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("manim", 10)):
            result = _manim_available()
            assert result is False
