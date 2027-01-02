"""Regression tests for the explainer pipeline review fixes (fully offline)."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ai_video_editor.config import settings
from ai_video_editor.explainer import blender_render, cli, manim_render, pipeline, tts
from ai_video_editor.explainer.models import ExplainerScript, WordTiming

PACKAGE = Path(pipeline.__file__).parent
SAMPLE = PACKAGE / "sample_scripts" / "event_horizon.json"
BUNDLED = PACKAGE / "scenes" / "event_horizon_scenes.py"


@pytest.fixture
def isolated_pipeline(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "Rules.md").write_text("---\nstatus: active\n---\n# Rules\n", encoding="utf-8")
    monkeypatch.setattr(settings, "explainer_enabled", True)
    monkeypatch.setattr(settings, "explainer_allow_placeholder", False)
    monkeypatch.setattr(settings, "explainer_vault_dir", str(vault))
    monkeypatch.setattr(settings, "explainer_channel_slug", "test-channel")

    calls: list[list[str]] = []
    state = {"fallback": False}

    def fake_synth(text, output_dir, beat_index, **kwargs):
        assert kwargs["allow_placeholder"] is False
        words = text.split()
        duration = 4.0
        step = duration / len(words)
        fallback = state["fallback"] and beat_index == 0
        return tts.TTSResult(
            audio_path=Path(output_dir) / f"beat_{beat_index:02d}.wav",
            duration_s=duration,
            words=[
                WordTiming(word=w, start_s=i * step, end_s=(i + 1) * step)
                for i, w in enumerate(words)
            ],
            alignment="estimated" if fallback else "whisper",
            alignment_fallback_reason="whisper_unavailable" if fallback else None,
        )

    def fake_run(cmd, **kwargs):
        calls.append(list(map(str, cmd)))
        if cmd[0] == "manim" and cmd[1] == "render":
            media = Path(kwargs["cwd"]) / "media" / "videos"
            media.mkdir(parents=True, exist_ok=True)
            name = cmd[cmd.index("-o") + 1]
            (media / name).write_bytes(b"stub")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[0] == str(settings.ffmpeg_path):
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        raise AssertionError(f"Unexpected subprocess: {cmd}")

    monkeypatch.setattr(tts, "synthesize_beat", fake_synth)
    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    monkeypatch.setattr(manim_render, "_manim_available", lambda: True)
    monkeypatch.setattr(pipeline, "_normalize_beat", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_concat_clips", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_burn_captions", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_add_title_banner", lambda *a, **k: None)
    return {"calls": calls, "state": state, "vault": vault}


def _run_cli(monkeypatch, tmp_path, *extra):
    out = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        ["explainer-short", "--script", str(SAMPLE), "--output", str(out), "--no-music", *extra],
    )
    return cli.main(), out


def test_sample_cli_resolves_all_bundled_scenes_without_placeholder(
    isolated_pipeline, tmp_path, monkeypatch, capsys
):
    code, out = _run_cli(monkeypatch, tmp_path)
    captured = capsys.readouterr()
    assert code == 0, captured.out + captured.err

    renders = [c for c in isolated_pipeline["calls"] if c[:2] == ["manim", "render"]]
    script = ExplainerScript.from_json(SAMPLE)
    expected = [beat.visual.scene for beat in script.beats]
    assert len(expected) == 7
    assert [c[-1] for c in renders] == expected
    assert all(Path(c[-2]) == BUNDLED for c in renders)

    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["is_placeholder"] is False
    assert manifest["placeholders"] == []
    assert Path(manifest["output"]).name == "test-channel_final.mp4"
    assert Path(manifest["tiktok"]).name == "test-channel_final_tiktok.mp4"
    assert manifest["channel_slug"] == "test-channel"
    assert manifest["vault"] == {
        "path": str(isolated_pipeline["vault"]),
        "available": True,
        "notes": [{"name": "Rules.md", "status": "active"}],
    }
    assert manifest["alignment_fallback"] is False
    assert all(item["method"] == "whisper" for item in manifest["word_alignment"])


def test_manifest_records_whisper_fallback(isolated_pipeline, tmp_path, monkeypatch):
    isolated_pipeline["state"]["fallback"] = True
    script = ExplainerScript.from_json(SAMPLE)
    manifest = pipeline.render_explainer(script, tmp_path / "out", with_music=False)
    saved = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert manifest["alignment_fallback"] is True
    assert saved["word_alignment"][0] == {
        "beat": 0,
        "method": "estimated",
        "fallback": True,
        "reason": "whisper_unavailable",
    }
    assert saved["word_alignment"][1]["fallback"] is False


def test_resolve_custom_legacy_duplicate_and_missing_scenes(tmp_path):
    legacy = tmp_path / "Legacy.py"
    legacy.write_text("# Blender script\n")
    (tmp_path / "a.py").write_text("class Shared: pass\nclass Only: pass\n")
    (tmp_path / "b.py").write_text("class Shared: pass\n")
    (tmp_path / "broken.py").write_text("def broken(:\n")

    assert pipeline.resolve_scene_file("Legacy", tmp_path) == legacy
    assert pipeline.resolve_scene_file("Only", tmp_path) == tmp_path / "a.py"
    assert pipeline.resolve_scene_file("Missing", tmp_path) is None
    with pytest.raises(pipeline.ExplainerError, match="multiple modules"):
        pipeline.resolve_scene_file("Shared", tmp_path)
    with pytest.raises(pipeline.ExplainerError, match="Invalid scene name"):
        pipeline.resolve_scene_file("../escape", tmp_path)


@pytest.mark.parametrize("kind", ["manim", "pipeline", "blender"])
def test_placeholder_cards_show_placeholder_text(kind, tmp_path, monkeypatch):
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0, b"", b""))
    monkeypatch.setattr(subprocess, "run", run)
    target = tmp_path / "card.mp4"
    target.touch()
    if kind == "manim":
        manim_render._create_placeholder_video(target, 1.0, "Scene", allow_placeholder=True)
    elif kind == "blender":
        blender_render._create_placeholder_video(target, 1.0, "Scene", allow_placeholder=True)
    else:
        pipeline._create_placeholder_video(target, 1.0, "Scene")
    cmd = run.call_args[0][0]
    filters = cmd[cmd.index("-vf") + 1]
    assert "drawtext=text='PLACEHOLDER'" in filters
    assert "Scene" in filters


def test_tts_uses_configured_ffmpeg(tmp_path, monkeypatch):
    ffmpeg = tmp_path / "ffmpeg"
    ffprobe = tmp_path / "ffprobe"
    ffmpeg.touch()
    ffprobe.touch()
    monkeypatch.setattr(settings, "ffmpeg_path", str(ffmpeg))
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0, "2.5\n", ""))
    monkeypatch.setattr(subprocess, "run", run)

    assert tts._get_audio_duration(tmp_path / "a.wav") == 2.5
    assert run.call_args[0][0][0] == str(ffprobe)
    tts._create_placeholder_audio(tmp_path / "a.wav", "hello")
    assert run.call_args[0][0][0] == str(ffmpeg)


def test_kokoro_uses_paths_from_settings(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    voices = tmp_path / "voices.bin"
    model.touch()
    voices.touch()
    monkeypatch.setattr(settings, "explainer_kokoro_model_path", model)
    monkeypatch.setattr(settings, "explainer_kokoro_voices_path", voices)

    import numpy as np

    kokoro = MagicMock()
    kokoro.return_value.create.return_value = (np.ones(2400, dtype=np.float32), 24000)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=kokoro))
    monkeypatch.setitem(sys.modules, "soundfile", types.SimpleNamespace(write=MagicMock()))

    tts._synthesize_kokoro("hello", tmp_path / "out.wav")
    kokoro.assert_called_once_with(str(model), str(voices))

    explicit = tmp_path / "explicit.onnx"
    explicit.touch()
    tts._synthesize_kokoro("hello", tmp_path / "out.wav", model_path=explicit)
    assert kokoro.call_args[0] == (str(explicit), str(voices))


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("missing", "whisper_unavailable"),
        ("empty", "no_words"),
        ("error", "whisper_error"),
        ("ok", None),
    ],
)
def test_tts_alignment_metadata(mode, reason, tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "_kokoro_available", lambda: False)
    monkeypatch.setattr(tts, "_piper_available", lambda: True)
    monkeypatch.setattr(tts, "_synthesize_piper", lambda *a, **k: 2.0)
    monkeypatch.setattr(tts, "_get_audio_duration", lambda *a, **k: 2.0)

    whisper = MagicMock()
    model = whisper.return_value
    if mode == "error":
        model.transcribe.side_effect = RuntimeError("failed")
    elif mode == "ok":
        word = types.SimpleNamespace(word=" hello", start=0.1, end=0.5)
        model.transcribe.return_value = ([types.SimpleNamespace(words=[word])], None)
    else:
        model.transcribe.return_value = ([], None)
    fake = None if mode == "missing" else types.SimpleNamespace(WhisperModel=whisper)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)

    result = tts.synthesize_beat("hello world", tmp_path, 0)
    assert result.alignment == ("whisper" if reason is None else "estimated")
    assert result.alignment_fallback_reason == reason


def test_empty_channel_slug_uses_channel_name(monkeypatch):
    monkeypatch.setattr(settings, "explainer_channel_slug", "")
    monkeypatch.setattr(settings, "explainer_channel_name", "New Channel")
    assert pipeline._channel_slug() == "new_channel"


def test_relative_and_missing_vault(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(settings, "explainer_vault_dir", "missing-vault")
    assert pipeline._read_vault()["available"] is False

    vault = tmp_path / "notes"
    vault.mkdir()
    (vault / "Note.md").write_text("# No frontmatter", encoding="utf-8")
    monkeypatch.setattr(settings, "explainer_vault_dir", "notes")
    assert pipeline._read_vault()["notes"] == [{"name": "Note.md", "status": None}]


def test_simulation_data_can_come_from_vault(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    data = vault / "sim.json"
    data.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "explainer_vault_dir", str(vault))
    renderer = MagicMock()
    renderer.render.return_value = (tmp_path / "video.mp4", False)
    monkeypatch.setattr(pipeline, "get_renderer", lambda _: renderer)
    monkeypatch.setattr(pipeline, "_normalize_beat", lambda *a, **k: None)

    script = ExplainerScript.from_json(SAMPLE)
    beat = script.beats[0]
    beat.visual.data = "sim.json"
    audio = tts.TTSResult(audio_path=tmp_path / "a.wav", duration_s=2.0, words=[])
    pipeline.render_beat(beat, 0, audio, tmp_path / "work")
    assert renderer.render.call_args.kwargs["sim_data"] == data
    assert renderer.render.call_args.kwargs["scene_file"] == BUNDLED


def test_equation_captions_avoid_center_and_respect_boundaries(isolated_pipeline, tmp_path):
    script = ExplainerScript.from_json(SAMPLE)
    out = tmp_path / "out"
    pipeline.render_explainer(script, out, with_music=False)
    lines = (out / "_work" / "captions.ass").read_text(encoding="utf-8").splitlines()
    styles = {
        line.split(":", 1)[1].strip().split(",")[0]: line.split(":", 1)[1].strip().split(",")
        for line in lines
        if line.startswith("Style:")
    }
    assert set(styles) == {"Pop", "PopEquation"}

    font_size = float(styles["PopEquation"][2])
    center_bottom = 1920 - int(styles["Pop"][-2])
    equation_bottom = 1920 - int(styles["PopEquation"][-2])
    assert 750 <= center_bottom <= 1150
    # Captions are at most two lines, anchored at their bottom edge.
    assert equation_bottom - 2 * font_size * 1.2 >= 1150
    assert equation_bottom <= 1632

    equation_beats = {2, 3, 4}
    seen = set()
    for line in lines:
        if not line.startswith("Dialogue:"):
            continue
        fields = line.split(":", 1)[1].strip().split(",", 9)
        start = pipeline._parse_ass_time(fields[1])
        end = pipeline._parse_ass_time(fields[2])
        beat = int(start // 4.0)
        last_beat = int((end - 0.001) // 4.0)
        expected = "PopEquation" if beat in equation_beats else "Pop"
        last_expected = "PopEquation" if last_beat in equation_beats else "Pop"
        assert fields[3] == expected == last_expected
        seen.add(beat)
    assert seen == set(range(7))


def test_generated_equation_stays_above_equation_captions():
    source = manim_render._generate_equation_scene("E=mc^2", "Generated", 3.0)
    namespace: dict = {}
    manim = types.ModuleType("manim")

    class Equation:
        width = 12.0
        height = 2.0
        position = None

        def scale(self, factor):
            self.width *= factor
            self.height *= factor

        def set_color(self, color):
            pass

        def scale_to_fit_width(self, width):
            self.scale(width / self.width)

        def scale_to_fit_height(self, height):
            self.scale(height / self.height)

        def move_to(self, position):
            self.position = position

    equation = Equation()
    values = {
        "Scene": object,
        "MathTex": lambda text: equation,
        "WHITE": "white",
        "FadeIn": lambda obj: obj,
        "FadeOut": lambda obj: obj,
    }
    for name, value in values.items():
        setattr(manim, name, value)
    old = sys.modules.get("manim")
    sys.modules["manim"] = manim
    try:
        exec(compile(source, "generated_scene.py", "exec"), namespace)
    finally:
        if old is None:
            del sys.modules["manim"]
        else:
            sys.modules["manim"] = old

    scene = namespace["Generated"]()
    scene.camera = types.SimpleNamespace()
    scene.play = lambda *a, **k: None
    scene.wait = lambda *a, **k: None
    scene.construct()
    bottom = equation.position[1] - equation.height / 2
    bottom_px = (8 - bottom) / 16 * 1920
    assert bottom_px <= pipeline._EQUATION_CAPTION_TOP
    assert equation.width <= 8.2
