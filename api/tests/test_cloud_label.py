"""The upload label carries the recording's Outplayed events (kills, deaths,
clutches), so a machine without the local log can still cut on them."""

from ai_video_editor.routers import cloud

_ASSET = {
    "id": "a1",
    "filename": "Valorant_12-22-2026_22-31-58-950.mp4",
    "path": r"C:\out\Valorant\s\Valorant_12-22-2026_22-31-58-950.mp4",
    "game": "Valorant_12-22-2026_21-24-54-284",
    "duration_seconds": 2400.0,
}
_EVENTS = (
    {"type": "kill", "time_ms_in_video": 12000, "data": "1"},
    {"type": "clutch", "time_ms_in_video": 15000, "data": ""},
)


def _patch(monkeypatch, *, events, existing=None):
    written: dict = {}
    monkeypatch.setattr(cloud, "events_for_video", lambda path: events)
    monkeypatch.setattr(cloud, "game_for_video", lambda path: "Valorant" if events else None)
    monkeypatch.setattr(cloud.storage, "get_json", lambda s3, bucket, key: existing)
    monkeypatch.setattr(
        cloud.storage, "put_json", lambda s3, bucket, key, data: written.update({key: data})
    )
    return written


def test_write_label_includes_the_log_events(monkeypatch):
    written = _patch(monkeypatch, events=_EVENTS)
    label = cloud._write_label(None, "outplayed", "Valorant/s/v.mp4", _ASSET)
    assert written["Valorant/s/v.mp4.meta.json"] == label
    assert label["events"]["counts"] == {"kill": 1, "clutch": 1}
    assert label["events"]["items"][0] == {"type": "kill", "t_s": 12.0, "data": "1"}
    assert label["label"].startswith("Valorant 1/0/0")


def test_write_label_keeps_earlier_events_once_the_log_has_rotated(monkeypatch):
    earlier = {"source": "outplayed_log", "title": "Valorant", "counts": {"kill": 31}, "items": []}
    _patch(monkeypatch, events=None, existing={"events": earlier})
    label = cloud._write_label(None, "outplayed", "Valorant/s/v.mp4", _ASSET)
    assert label["events"] == earlier
    assert label["label"].startswith("Valorant 31/0/0")


def test_write_label_without_any_events(monkeypatch):
    _patch(monkeypatch, events=None)
    label = cloud._write_label(None, "outplayed", "Valorant/s/v.mp4", _ASSET)
    assert label["events"] is None
