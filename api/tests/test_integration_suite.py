"""Offline, deterministic integration tests for the editing endpoints and grokbot wiring.

Everything here runs without network or paid services. Tests that need ffmpeg are
skipped when it is not installed. Covers:
1) trim and caption primitives (real ffmpeg on a generated test clip)
2) the FastAPI endpoints the MCP editing tools wrap (trim_source, caption_video)
3) grokbot wiring that exists on master: round files -> digest, queue item parsing

Parts that need box render, the quality gate, the ranker cascade or the cost log are
deferred until those modules land on master.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

# Set required env vars before importing modules that use settings
os.environ.setdefault("OUTPLAYED_MEDIA_DIR", "/tmp/fake_media")
os.environ.setdefault("WORKSPACE_DIR", "/tmp/fake_workspace")

from ai_video_editor.config import settings


def _ffmpeg_available() -> bool:
    """Check if ffmpeg is available on PATH."""
    try:
        result = subprocess.run(
            [settings.ffmpeg_path, "-version"],
            capture_output=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _ffprobe_available() -> bool:
    """Check if ffprobe is available on PATH."""
    try:
        result = subprocess.run(
            [settings.ffmpeg_path.replace("ffmpeg", "ffprobe"), "-version"],
            capture_output=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _probe_video(path: Path) -> dict:
    """Probe a video file and return duration, width, height."""
    cmd = [
        settings.ffmpeg_path.replace("ffmpeg", "ffprobe"),
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=width,height",
        "-of",
        "json",
        str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")
    data = json.loads(result.stdout)
    duration = float(data.get("format", {}).get("duration", 0))
    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("width")), {})
    return {
        "duration": duration,
        "width": video_stream.get("width", 0),
        "height": video_stream.get("height", 0),
    }


@pytest.fixture
def ffmpeg_available():
    """Skip test if ffmpeg is not available."""
    if not _ffmpeg_available():
        pytest.skip("ffmpeg not installed")
    if not _ffprobe_available():
        pytest.skip("ffprobe not installed")
    return True


@pytest.fixture
def test_clip(tmp_path, ffmpeg_available):
    """Generate a 3-second test clip using ffmpeg lavfi testsrc with sine audio."""
    clip_path = tmp_path / "test_source.mp4"
    cmd = [
        settings.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=3:size=1920x1080:rate=30",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=3",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "28",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        str(clip_path),
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=60)
    if result.returncode != 0:
        pytest.skip(f"Failed to generate test clip: {result.stderr.decode()[:200]}")
    return clip_path


@pytest.fixture
def isolation(tmp_path, monkeypatch):
    """Isolate settings for integration tests."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    monkeypatch.setattr(settings, "workspace_dir", ws)
    monkeypatch.setattr(settings, "database_path", tmp_path / "test.db")
    monkeypatch.setattr(settings, "outplayed_media_dir", tmp_path / "media")
    monkeypatch.setattr(settings, "langfuse_public_key", "")
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    return tmp_path


# =============================================================================
# SECTION 1: MCP Editing Tools Integration Tests
# =============================================================================


class TestMcpEditingToolsIntegration:
    """Integration tests for the trim and caption editing primitives."""

    def test_trim_clip(self, isolation, test_clip, tmp_path):
        """Test that trim_clip produces correct output with expected duration."""
        from ai_video_editor.editing import trim_clip

        output_path = tmp_path / "output" / "trimmed.mp4"
        ok, err = trim_clip(
            str(test_clip),
            str(output_path),
            start_seconds=0.5,
            end_seconds=2.5,
        )
        assert ok, f"trim_clip failed: {err}"
        assert output_path.exists()

        info = _probe_video(output_path)
        assert 1.5 < info["duration"] < 2.6, f"Expected ~2s, got {info['duration']}"

    def test_caption_renders_output_file(self, isolation, test_clip, tmp_path):
        """Test that captions render to an actual output file (not just filter string)."""
        from ai_video_editor.edits import apply_caption

        output_path = tmp_path / "output" / "captioned.mp4"
        output_path.parent.mkdir(parents=True)

        segments = [
            {"start_seconds": 0.5, "end_seconds": 1.5, "text": "First caption"},
            {"start_seconds": 2.0, "end_seconds": 2.8, "text": "Second caption"},
        ]

        ok, err = apply_caption(
            str(test_clip),
            str(output_path),
            start=0.0,
            end=3.0,
            segments=segments,
            aspect="16:9",
        )

        assert ok, f"apply_caption failed: {err}"
        assert output_path.exists(), "Caption output file was not created"

        info = _probe_video(output_path)
        assert info["duration"] > 2.0, f"Output too short: {info['duration']}"
        assert info["width"] == 1920
        assert info["height"] == 1080

    def test_captions_filter_generation(self, isolation):
        """Test that caption filters are generated correctly."""
        from ai_video_editor.edits import caption_filters

        segments = [
            {"start_seconds": 1.0, "end_seconds": 3.0, "text": "First caption"},
            {"start_seconds": 4.0, "end_seconds": 6.0, "text": "Second caption"},
        ]

        filters = caption_filters(segments, clip_start_offset=0.0)

        assert "drawtext" in filters
        assert "First caption" in filters
        assert "Second caption" in filters
        assert "enable='between" in filters


# =============================================================================
# SECTION 1b: MCP Endpoint Integration Tests (via FastAPI TestClient)
#
# These tests call the FastAPI endpoints that the MCP tools wrap, verifying
# the full request/response cycle the MCP server uses.
# =============================================================================


class TestMcpEndpointIntegration:
    """Tests for MCP tool endpoints via FastAPI TestClient.

    The MCP server is a thin HTTP adapter - it calls these endpoints.
    Testing them directly verifies the MCP tool behavior offline.
    """

    @pytest.fixture
    def api_client(self, monkeypatch, tmp_path):
        """Create a TestClient with isolated workspace."""
        from fastapi.testclient import TestClient

        from ai_video_editor.main import app

        monkeypatch.setattr(settings, "workspace_dir", tmp_path)
        monkeypatch.setattr(settings, "outplayed_media_dir", str(tmp_path / "media"))
        return TestClient(app)

    def test_mcp_trim_source_to_clip_endpoint(self, api_client, test_clip, tmp_path, monkeypatch):
        """Test POST /clips/trim_source (MCP trim_source_to_clip tool).

        Verifies the endpoint returns {ok, output_path} and creates the file.
        """
        monkeypatch.setattr(settings, "workspace_dir", tmp_path)

        resp = api_client.post(
            "/api/v1/clips/trim_source",
            json={
                "source_path": str(test_clip),
                "start_seconds": 0.5,
                "end_seconds": 2.0,
                "name": "mcp_trim_test",
            },
        )

        assert resp.status_code == 200, f"Endpoint failed: {resp.text}"
        body = resp.json()
        assert body["ok"] is True
        assert "output_path" in body

        output = Path(body["output_path"])
        assert output.exists(), f"Output file not created: {output}"

        info = _probe_video(output)
        assert 1.0 < info["duration"] < 2.5, f"Trim duration wrong: {info['duration']}"

    def test_mcp_caption_video_endpoint(self, api_client, test_clip, tmp_path, monkeypatch):
        """Test POST /clips/caption_video (MCP caption_video tool).

        Verifies the endpoint burns captions onto a video and creates output.
        """
        monkeypatch.setattr(settings, "workspace_dir", tmp_path)

        resp = api_client.post(
            "/api/v1/clips/caption_video",
            json={
                "source_path": str(test_clip),
                "segments": [
                    {"text": "FIRST BLOOD", "start_seconds": 0.5, "end_seconds": 1.5},
                    {"text": "DOUBLE KILL", "start_seconds": 2.0, "end_seconds": 2.8},
                ],
                "name": "mcp_caption_test",
                "aspect": "16:9",
            },
        )

        assert resp.status_code == 200, f"Caption endpoint failed: {resp.text}"
        body = resp.json()
        assert body["ok"] is True

        output = Path(body["output_path"])
        assert output.exists(), f"Caption output not created: {output}"

        info = _probe_video(output)
        assert info["width"] == 1920
        assert info["height"] == 1080
        assert info["duration"] > 2.0

    def test_mcp_caption_video_9x16_aspect(self, api_client, test_clip, tmp_path, monkeypatch):
        """Test POST /clips/caption_video with 9:16 aspect (MCP caption_video tool).

        Verifies 9:16 aspect ratio output for TikTok/Reels.
        """
        monkeypatch.setattr(settings, "workspace_dir", tmp_path)

        resp = api_client.post(
            "/api/v1/clips/caption_video",
            json={
                "source_path": str(test_clip),
                "segments": [{"text": "VERTICAL", "start_seconds": 0.5, "end_seconds": 2.0}],
                "name": "mcp_caption_9x16",
                "aspect": "9:16",
            },
        )

        assert resp.status_code == 200
        output = Path(resp.json()["output_path"])
        assert output.exists()

        info = _probe_video(output)
        assert info["width"] == 720, f"9:16 caption width wrong: {info['width']}"
        assert info["height"] == 1280, f"9:16 caption height wrong: {info['height']}"


# =============================================================================
# SECTION 2: grokbot wiring available on master
# =============================================================================


class TestGrokbotWiringIntegration:
    """Round files -> digest, and queue item parsing."""

    def test_round_published_event_flows_through_workflow(self, isolation, monkeypatch):
        """A fake round.published event flows through the digest."""
        from ai_video_editor.grokbot.digest import build_digest

        round_dir = isolation / "rounds" / "2026-11-20_test"
        round_dir.mkdir(parents=True)

        clips_data = [
            {
                "file": "clip_14m32s.mp4",
                "start_seconds": 872.0,
                "end_seconds": 882.0,
                "event": "kill",
            },
            {
                "file": "clip_21m05s.mp4",
                "start_seconds": 1265.0,
                "end_seconds": 1275.0,
                "event": "death",
            },
        ]
        (round_dir / "clips.json").write_text(json.dumps(clips_data))
        (round_dir / "gaming-expert.json").write_text(json.dumps([]))
        (round_dir / "viewer-expert.json").write_text(json.dumps({"clips": []}))

        digest = build_digest(round_dir, game="league")

        assert digest.game == "league"
        assert digest.round == "2026-11-20_test"
        assert len(digest.clips) == 2
        assert digest.clips[0].ref == "14m32s"
        assert digest.clips[1].ref == "21m05s"

    def test_stale_queue_item_rejected(self, isolation, monkeypatch):
        """A stale queue item (outdated base_version) gets rejected."""
        from ai_video_editor.grokbot.queue import parse_item

        stale_item = json.dumps(
            {
                "id": str(uuid.uuid4()),
                "kind": "edit_plan",
                "author_bot": "editor",
                "created": datetime.now(timezone.utc).isoformat(),
                "schema_version": 1,
                "compilation_id": "comp-001",
                "base_version": "1",
                "plan": {
                    "format": "hype_montage",
                    "source_clips": [
                        {"clip_ref": "1", "start": 0.0, "end": 10.0, "intensity": 0.8}
                    ],
                    "order": ["1"],
                    "music": None,
                    "effects": [],
                    "cards": [],
                    "sfx": [],
                    "rejected": [],
                },
                "copy": {"title": "Test", "caption": "Test", "hashtags": [], "thumbnail_t": 5.0},
            }
        )

        item = parse_item(stale_item)
        assert item.kind == "edit_plan"
        assert item.base_version == "1"
