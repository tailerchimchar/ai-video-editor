"""narration-transcribe (spec-every-stage-travels T3, D1): takes -> the
narration transcript in timeline seconds, the shape story-polish reads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.narration import transcribe as tx
from ai_video_editor.narration.models import NarrationSession, Take, TargetRef

STEM = "joined_2026-11-26_xayah-kaisa"


def _seg(start, end, words):
    return {
        "start_seconds": start,
        "end_seconds": end,
        "text": " ".join(w for w, _, _ in words),
        "words": [{"word": w, "start": s, "end": e} for w, s, e in words],
    }


class FakeBackend:
    name = "fake"

    def __init__(self, by_file: dict[str, list[dict]]) -> None:
        self.by_file = by_file
        self.calls: list[tuple[str, str | None]] = []

    def transcribe_raw(self, video_path, *, initial_prompt=None, condition_on_previous_text=True):
        self.calls.append((Path(video_path).name, initial_prompt))
        return self.by_file.get(Path(video_path).name, [])


def _take(id_, start, dur, *, media_in=0.0, offset=0.0, muted=False):
    return Take(
        id=id_,
        start_s=start,
        duration_s=dur,
        media=f"{id_}.webm",
        created_at="2026-12-01T00:00:00Z",
        media_in_s=media_in,
        offset_s=offset,
        muted=muted,
    )


def _session(*takes):
    return NarrationSession(target=TargetRef(kind="joined", key=STEM), takes=list(takes))


def test_words_land_on_timeline_seconds():
    # a 3 s take recorded at 100 s, nudged +0.5 s, playing from 1.0 s into its media
    backend = FakeBackend({"t1.webm": [_seg(0.8, 3.0, [("um", 0.8, 0.9), ("Cull", 1.2, 1.5)])]})
    recs = tx.transcribe_takes(
        _session(_take("t1", 100.0, 3.0, media_in=1.0, offset=0.5)),
        lambda media: Path(media),
        backend,
    )
    assert recs == [
        {
            "take": "t1",
            "s": 100.7,
            "e": 101.0,
            "text": "Cull",
            "words": [{"w": "Cull", "s": 100.7, "e": 101.0}],
        }
    ]


def test_words_after_the_trimmed_end_are_dropped():
    backend = FakeBackend({"t1.webm": [_seg(0, 5, [("keep", 0.5, 0.8), ("cut", 2.5, 2.8)])]})
    recs = tx.transcribe_takes(_session(_take("t1", 10.0, 2.0)), Path, backend)
    assert [w["w"] for r in recs for w in r["words"]] == ["keep"]


def test_muted_takes_are_skipped_and_order_is_the_timeline():
    backend = FakeBackend(
        {
            "a.webm": [_seg(0, 1, [("second", 0.1, 0.4)])],
            "b.webm": [_seg(0, 1, [("first", 0.1, 0.4)])],
            "m.webm": [_seg(0, 1, [("muted", 0.1, 0.4)])],
        }
    )
    recs = tx.transcribe_takes(
        _session(_take("a", 50.0, 1.0), _take("b", 5.0, 1.0), _take("m", 1.0, 1.0, muted=True)),
        Path,
        backend,
    )
    assert [r["text"] for r in recs] == ["first", "second"]
    assert [c[0] for c in backend.calls] == ["b.webm", "a.webm"]


def test_the_prompt_carries_the_league_vocabulary():
    backend = FakeBackend({})
    tx.transcribe_takes(_session(_take("t1", 0.0, 1.0)), Path, backend)
    assert "League of Legends" in backend.calls[0][1]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    nar = tmp_path / "story" / "_joined" / STEM / "narration"
    nar.mkdir(parents=True)
    (nar / "takes").mkdir()
    (nar / "takes" / "t1.webm").write_bytes(b"x")
    (nar / "session.json").write_text(
        _session(_take("t1", 12.0, 3.0)).model_dump_json(), encoding="utf-8"
    )
    return nar


def test_cli_writes_transcript_json_next_to_the_session(ws):
    backend = FakeBackend({"t1.webm": [_seg(0, 1, [("hello", 0.2, 0.5)])]})
    out: list[str] = []
    rc = tx.main([STEM], backend_factory=lambda: backend, out=out.append)
    assert rc == 0, out
    data = json.loads((ws / "transcript.json").read_text(encoding="utf-8"))
    assert data[0]["words"] == [{"w": "hello", "s": 12.2, "e": 12.5}]
    assert "1 word" in out[-1]


def test_cli_without_a_session_fails_cleanly(ws):
    (ws / "session.json").unlink()
    out: list[str] = []
    assert tx.main([STEM], backend_factory=lambda: FakeBackend({}), out=out.append) == 1
    assert "session" in out[-1]


def test_script_registered():
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'narration-transcribe = "ai_video_editor.narration.transcribe:main"' in text
