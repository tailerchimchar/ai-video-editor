"""Tests for Blender rendering stub (fully offline)."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ai_video_editor.explainer.blender_render import (
    BlenderError,
    MissingToolError,
    render_blender_scene,
)


class TestRenderBlenderScene:
    def test_always_creates_placeholder_when_allowed(self):
        """Blender stub should always create placeholder."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "TestScene.mp4"

            def create_file(cmd, **kwargs):
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch("ai_video_editor.explainer.blender_render.settings") as mock_settings,
                patch("subprocess.run", side_effect=create_file) as mock_run,
            ):
                mock_settings.ffmpeg_path = None
                path = render_blender_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    allow_placeholder=True,
                )

            assert "_placeholder" in path.name
            mock_run.assert_called_once()

    def test_raises_when_no_placeholder_allowed(self):
        """Should raise MissingToolError when allow_placeholder=False."""
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            pytest.raises(MissingToolError),
        ):
            render_blender_scene(
                "TestScene",
                Path(tmpdir),
                5.0,
                allow_placeholder=False,
            )

    def test_placeholder_has_3d_marker(self):
        """Placeholder should indicate it's for 3D content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "TestScene.mp4"

            def create_file(cmd, **kwargs):
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch("ai_video_editor.explainer.blender_render.settings") as mock_settings,
                patch("subprocess.run", side_effect=create_file) as mock_run,
            ):
                mock_settings.ffmpeg_path = None
                render_blender_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    allow_placeholder=True,
                )

            cmd = mock_run.call_args[0][0]
            # Should include [3D] marker in the text
            vf_idx = cmd.index("-vf")
            vf_arg = cmd[vf_idx + 1]
            assert "[3D]" in vf_arg

    def test_ffmpeg_uses_configured_path(self):
        """Should use configured ffmpeg path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "TestScene.mp4"

            def create_file(cmd, **kwargs):
                output_path.touch()
                return MagicMock(returncode=0)

            with (
                patch("subprocess.run", side_effect=create_file) as mock_run,
                patch("ai_video_editor.explainer.blender_render.settings") as mock_settings,
            ):
                mock_settings.ffmpeg_path = "/custom/ffmpeg"
                render_blender_scene(
                    "TestScene",
                    Path(tmpdir),
                    5.0,
                    allow_placeholder=True,
                )

            cmd = mock_run.call_args[0][0]
            assert cmd[0] == "/custom/ffmpeg"


class TestBlenderError:
    def test_is_runtime_error(self):
        err = BlenderError("test")
        assert isinstance(err, RuntimeError)


class TestMissingToolError:
    def test_is_blender_error(self):
        err = MissingToolError("test")
        assert isinstance(err, BlenderError)
