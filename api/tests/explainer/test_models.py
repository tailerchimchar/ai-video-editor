"""Tests for explainer script models."""

import json
import tempfile
from pathlib import Path

import pytest

from ai_video_editor.explainer.models import (
    Beat,
    BeatTiming,
    ExplainerScript,
    VisualSpec,
    VisualType,
    WordTiming,
)


class TestVisualSpec:
    def test_manim_requires_scene(self):
        with pytest.raises(ValueError, match="requires 'scene'"):
            VisualSpec(type=VisualType.MANIM)

    def test_blender_requires_scene(self):
        with pytest.raises(ValueError, match="requires 'scene'"):
            VisualSpec(type=VisualType.BLENDER)

    def test_image_requires_image_path(self):
        with pytest.raises(ValueError, match="requires 'image'"):
            VisualSpec(type=VisualType.IMAGE)

    def test_manim_with_scene(self):
        spec = VisualSpec(type=VisualType.MANIM, scene="TestScene")
        assert spec.type == VisualType.MANIM
        assert spec.scene == "TestScene"

    def test_image_with_path(self):
        spec = VisualSpec(type=VisualType.IMAGE, image="/path/to/image.png")
        assert spec.type == VisualType.IMAGE
        assert spec.image == "/path/to/image.png"

    def test_data_path_optional(self):
        spec = VisualSpec(type=VisualType.MANIM, scene="Orbit", data="sim.json")
        assert spec.data == "sim.json"


class TestBeat:
    def test_narration_required(self):
        with pytest.raises(ValueError):
            Beat(
                narration="",
                visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
            )

    def test_equation_optional(self):
        beat = Beat(
            narration="Hello world",
            visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
        )
        assert beat.equation is None

    def test_duration_override_bounds(self):
        with pytest.raises(ValueError):
            Beat(
                narration="Test",
                visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
                duration_override_s=0.5,  # too short
            )

        with pytest.raises(ValueError):
            Beat(
                narration="Test",
                visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
                duration_override_s=60,  # too long
            )

    def test_valid_beat(self):
        beat = Beat(
            narration="The Schwarzschild radius defines the event horizon.",
            equation="r_s = \\frac{2GM}{c^2}",
            visual=VisualSpec(type=VisualType.MANIM, scene="Equation"),
            duration_override_s=5.0,
        )
        assert beat.narration
        assert beat.equation
        assert beat.duration_override_s == 5.0


class TestExplainerScript:
    def test_empty_beats_rejected(self):
        with pytest.raises(ValueError):
            ExplainerScript(title="Test", beats=[])

    def test_title_required(self):
        with pytest.raises(ValueError):
            ExplainerScript(
                title="",
                beats=[
                    Beat(
                        narration="Test",
                        visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
                    )
                ],
            )

    def test_duration_bounds(self):
        with pytest.raises(ValueError):
            ExplainerScript(
                title="Test",
                duration_target_s=10,  # too short
                beats=[
                    Beat(
                        narration="Test",
                        visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
                    )
                ],
            )

    def test_valid_script(self):
        script = ExplainerScript(
            title="Event Horizon",
            channel_name="Physics Channel",
            duration_target_s=55,
            beats=[
                Beat(
                    narration="What is an event horizon?",
                    visual=VisualSpec(type=VisualType.MANIM, scene="Intro"),
                ),
                Beat(
                    narration="It's where escape velocity equals light speed.",
                    equation="r_s = \\frac{2GM}{c^2}",
                    visual=VisualSpec(type=VisualType.MANIM, scene="Equation"),
                ),
            ],
        )
        assert script.title == "Event Horizon"
        assert len(script.beats) == 2
        assert script.total_narration_words() == 12

    def test_json_round_trip(self):
        script = ExplainerScript(
            title="Test Script",
            beats=[
                Beat(
                    narration="Hello world",
                    visual=VisualSpec(type=VisualType.MANIM, scene="Test"),
                )
            ],
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as f:
            script.to_json(f.name)
            loaded = ExplainerScript.from_json(f.name)

        assert loaded.title == script.title
        assert len(loaded.beats) == len(script.beats)
        Path(f.name).unlink()

    def test_load_sample_script(self):
        """Load the bundled sample script."""
        sample_path = (
            Path(__file__).parent.parent.parent
            / "src"
            / "ai_video_editor"
            / "explainer"
            / "sample_scripts"
            / "event_horizon.json"
        )
        if sample_path.exists():
            script = ExplainerScript.from_json(sample_path)
            assert script.title
            assert len(script.beats) > 0


class TestWordTiming:
    def test_timing_fields(self):
        timing = WordTiming(word="hello", start_s=0.0, end_s=0.5)
        assert timing.word == "hello"
        assert timing.start_s == 0.0
        assert timing.end_s == 0.5


class TestBeatTiming:
    def test_beat_timing(self):
        timing = BeatTiming(
            index=0,
            narration="Hello world",
            audio_path="/tmp/beat_00.wav",
            duration_s=2.5,
            words=[
                WordTiming(word="Hello", start_s=0.0, end_s=1.0),
                WordTiming(word="world", start_s=1.0, end_s=2.5),
            ],
        )
        assert timing.index == 0
        assert len(timing.words) == 2
