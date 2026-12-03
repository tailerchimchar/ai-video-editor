"""The export as a finished stage: transcript, then the push (T3)."""

from __future__ import annotations

from ai_video_editor.config import settings
from ai_video_editor.narration import publish as pub
from ai_video_editor.narration.models import TargetRef
from ai_video_editor.routers import narration as narration_router

STEM = "joined_2026-11-26_xayah-kaisa"


def test_after_export_transcribes_then_pushes_the_narration_stage(monkeypatch):
    monkeypatch.setattr(settings, "narration_auto_transcribe", True)
    seen = []
    lines = pub.after_export(
        TargetRef(kind="joined", key=STEM),
        transcribe=lambda stem: seen.append(("tx", stem)) or "12 words",
        publish=lambda stem, stages: seen.append(("push", stem, stages)) or "pushed",
    )
    assert seen == [("tx", STEM), ("push", STEM, ["narration"])]
    assert lines == ["12 words", "pushed"]


def test_a_failed_transcript_still_publishes(monkeypatch):
    monkeypatch.setattr(settings, "narration_auto_transcribe", True)

    def boom(stem):
        raise RuntimeError("no whisper")

    pushed = []
    lines = pub.after_export(
        TargetRef(kind="story", key="2026-11-26_0050_xayah_5-0-2"),
        transcribe=boom,
        publish=lambda stem, stages: pushed.append(stem) or "pushed",
    )
    assert pushed and "no whisper" in lines[0]


def test_transcribe_off(monkeypatch):
    monkeypatch.setattr(settings, "narration_auto_transcribe", False)
    seen = []
    pub.after_export(
        TargetRef(kind="joined", key=STEM),
        transcribe=lambda s: seen.append(s) or "",
        publish=lambda s, st: "pushed",
    )
    assert seen == []


def test_other_kinds_publish_nothing():
    lines = pub.after_export(
        TargetRef(kind="fake", key="x"),
        transcribe=lambda s: (_ for _ in ()).throw(AssertionError),
        publish=lambda s, st: (_ for _ in ()).throw(AssertionError),
    )
    assert "nothing published" in lines[0]


def test_the_api_exporter_is_export_and_publish():
    assert narration_router.get_exporter() is pub.export_and_publish
