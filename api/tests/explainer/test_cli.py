"""Tests for the explainer CLI (fully offline)."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch


class TestExplainerCli:
    def test_missing_script_returns_error(self):
        """Should return 1 when script file doesn't exist."""
        with patch("sys.argv", ["explainer-short", "--script", "/nonexistent.json"]):
            from ai_video_editor.explainer.cli import main

            result = main()
            assert result == 1

    def test_invalid_script_returns_error(self):
        """Should return 1 when script JSON is invalid."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            f.write("not valid json")
            f.flush()

            with patch("sys.argv", ["explainer-short", "--script", f.name]):
                from ai_video_editor.explainer.cli import main

                result = main()
                assert result == 1

    def test_disabled_flag_returns_error(self):
        """Should return 1 when explainer_enabled is False."""
        script = {
            "title": "Test",
            "beats": [
                {
                    "narration": "Test narration",
                    "visual": {"type": "manim", "scene": "TestScene"},
                }
            ],
        }

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            json.dump(script, f)
            f.flush()

            with (
                patch("sys.argv", ["explainer-short", "--script", f.name]),
                patch("ai_video_editor.explainer.pipeline.settings") as mock_settings,
            ):
                mock_settings.explainer_enabled = False
                mock_settings.explainer_allow_placeholder = False

                from ai_video_editor.explainer.cli import main

                result = main()
                assert result == 1

    def test_placeholder_output_returns_2(self):
        """Should return 2 when output contains placeholders."""
        script = {
            "title": "Test",
            "beats": [
                {
                    "narration": "Test narration",
                    "visual": {"type": "manim", "scene": "TestScene"},
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            script_path = Path(tmpdir) / "script.json"
            script_path.write_text(json.dumps(script))

            with (
                patch(
                    "sys.argv",
                    [
                        "explainer-short",
                        "--script",
                        str(script_path),
                        "--output",
                        tmpdir,
                        "--placeholder",
                    ],
                ),
                patch("ai_video_editor.explainer.cli.settings") as mock_cli_settings,
                patch("ai_video_editor.explainer.pipeline.settings") as mock_pipe_settings,
                patch("ai_video_editor.explainer.pipeline.render_explainer") as mock_render,
            ):
                mock_cli_settings.workspace_dir = Path(tmpdir)
                mock_pipe_settings.explainer_enabled = True
                mock_pipe_settings.explainer_allow_placeholder = True

                mock_render.return_value = {
                    "output": str(Path(tmpdir) / "final_placeholder.mp4"),
                    "tiktok": str(Path(tmpdir) / "final_tiktok_placeholder.mp4"),
                    "duration_s": 10.0,
                    "is_placeholder": True,
                    "placeholders": ["beat_0_tts"],
                }

                from ai_video_editor.explainer.cli import main

                result = main()
                assert result == 2

    def test_output_dir_uses_slugified_title(self):
        """C4: Output directory should use safe slugified title."""
        script = {
            "title": "What's happening?",
            "beats": [
                {
                    "narration": "Test",
                    "visual": {"type": "manim", "scene": "TestScene"},
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            script_path = Path(tmpdir) / "script.json"
            script_path.write_text(json.dumps(script))

            with (
                patch(
                    "sys.argv",
                    ["explainer-short", "--script", str(script_path), "--placeholder"],
                ),
                patch("ai_video_editor.explainer.cli.settings") as mock_cli_settings,
                patch("ai_video_editor.explainer.pipeline.settings") as mock_pipe_settings,
                patch("ai_video_editor.explainer.pipeline.render_explainer") as mock_render,
            ):
                mock_cli_settings.workspace_dir = Path(tmpdir)
                mock_pipe_settings.explainer_enabled = True
                mock_pipe_settings.explainer_allow_placeholder = True

                mock_render.return_value = {
                    "output": str(Path(tmpdir) / "final.mp4"),
                    "tiktok": str(Path(tmpdir) / "final_tiktok.mp4"),
                    "duration_s": 10.0,
                    "is_placeholder": False,
                }

                from ai_video_editor.explainer.cli import main

                main()

                # Check the output_dir passed to render_explainer
                call_args = mock_render.call_args
                output_dir = call_args[0][1]
                # Should not contain apostrophes
                assert "'" not in str(output_dir)


class TestSlugifyIntegration:
    def test_slugify_removes_apostrophes(self):
        from ai_video_editor.explainer.pipeline import _slugify

        assert "'" not in _slugify("What's happening")

    def test_slugify_removes_question_marks(self):
        from ai_video_editor.explainer.pipeline import _slugify

        assert "?" not in _slugify("What happens?")
