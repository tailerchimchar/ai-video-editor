"""Narration export orchestration: load → stale check → argv → run →
`narrated.mp4`.

DIP: depends only on the `NarrationTarget` / `NarrationStore` protocols,
which are passed in. Every side effect (fingerprint, frame probe, camera
placement, ffmpeg) is an injectable callable with a real default, so the
flow is unit-tested with fakes and new targets/stores need no edit here.
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Callable
from pathlib import Path

from ..config import settings
from ..edits import _run_ffmpeg
from . import targets
from .camera_windows import BoxFor, CameraWindow, windows_for
from .mix import SfxInput, TakeInput, export_cmd, game_stem_cmd, voice_stem_cmd
from .models import CameraBox, NarrationSession, PixelBox, SfxCue, TargetRef
from .service import sfx_mode
from .sfx_service import SfxSound, library
from .store import NarrationStore
from .targets import NarrationTarget

_log = logging.getLogger(__name__)

Runner = Callable[[list[str]], tuple[bool, str | None]]
Probe = Callable[[Path], tuple[int, int]]
Fingerprint = Callable[[Path], str]


class StaleNarrationError(RuntimeError):
    """The video changed after the takes were recorded; re-lock or force."""


class NarrationExportError(RuntimeError):
    """ffmpeg failed; the message carries its stderr tail."""


def probe_frame_size(video: Path) -> tuple[int, int]:
    """(width, height) of the first video stream, via ffprobe."""
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=s=x:p=0",
            video.as_posix(),
        ],
        capture_output=True,
        text=True,
    )
    try:
        w, h = (int(v) for v in r.stdout.strip().split("x")[:2])
    except ValueError as exc:
        raise NarrationExportError(f"cannot read frame size of {video}: {r.stderr}") from exc
    return w, h


def layout_box(camera: CameraBox, game: str, frame_w: int, frame_h: int) -> PixelBox:
    """Default camera placement: `layout.camera_box` (imported lazily so this
    module does not depend on the layout implementation at import time)."""
    from .layout import camera_box

    return camera_box(camera, game, frame_w, frame_h)


def export_narration(
    ref: TargetRef,
    *,
    target: NarrationTarget,
    store: NarrationStore,
    force: bool = False,
    run: Runner = _run_ffmpeg,
    fingerprint: Fingerprint | None = None,
    probe: Probe = probe_frame_size,
    box_for: BoxFor = layout_box,
    stems: bool = False,
) -> Path:
    """Mix the session's takes over the target video into
    `store.export_path(ref)`. Raises ValueError("no takes"),
    StaleNarrationError (unless `force`), NarrationExportError.

    `stems`: also write `stems/voice.m4a`, `stems/game.m4a` and the SFX cue
    sheet `stems/cues.json` next to the export (spec-every-stage-travels D2),
    so a later re-mix never has to filter the finished file. Best effort: a
    failed stem is logged and leaves `narrated.mp4` in place."""
    session = store.load(ref)
    if session is None or not session.takes:
        raise ValueError("no takes")
    video = target.video_path(ref.key)
    current = (fingerprint or targets.fingerprint)(video)
    if current != session.video_fingerprint and not force:
        raise StaleNarrationError(
            f"{ref.kind}/{ref.key}: the video changed since the takes were recorded"
        )
    takes = _take_inputs(ref, session, store)
    windows = _camera_windows(session, takes, video, target.game(ref.key), probe, box_for)
    out = store.export_path(ref)
    mode = sfx_mode(ref, target)
    sounds = {s.kind: s for s in library()} if mode == "narration" else {}
    _render(
        export_cmd(
            video,
            takes,
            out,
            mix=session.mix,
            game_regions=session.game_regions,
            camera_windows=windows,
            rounded=session.camera.rounded,
            sfx=_sfx_inputs(session.sfx, sounds) if mode == "narration" else (),
        ),
        run,
    )
    if stems:
        write_stems(out.parent / "stems", video, takes, session, mode, sounds, run)
    return out


def write_stems(
    folder: Path,
    video: Path,
    takes: list[TakeInput],
    session: NarrationSession,
    mode: str,
    sounds: dict[str, SfxSound],
    run: Runner,
) -> None:
    """voice.m4a, game.m4a and cues.json (every SFX cue, muted ones too, with
    its library file and hit second). Never raises over a stem."""
    folder.mkdir(parents=True, exist_ok=True)
    jobs = (
        voice_stem_cmd(takes, folder / "voice.m4a", mix=session.mix),
        game_stem_cmd(
            video, folder / "game.m4a", mix=session.mix, game_regions=session.game_regions
        ),
    )
    for cmd in jobs:
        try:
            _render(cmd, run)
        except NarrationExportError as e:
            _log.warning("stem %s not written: %s", Path(cmd[-1]).name, e)
    cues = []
    for c in sorted(session.sfx, key=lambda c: c.at_s):
        sound = sounds.get(c.kind)
        cues.append(
            {
                "id": c.id,
                "kind": c.kind,
                "file": sound.url.removeprefix("/workspace/") if sound else None,
                "at_s": c.at_s,
                "hit_s": sound.hit_s if sound else None,
                "volume": c.volume,
                "muted": c.muted,
            }
        )
    (folder / "cues.json").write_text(
        json.dumps({"mode": mode, "cues": cues}, indent=2), encoding="utf-8"
    )


def _sfx_inputs(cues: list[SfxCue], sounds: dict[str, SfxSound]) -> list[SfxInput]:
    """Unmuted cues with a library sound, in time order; the sound's file
    is its `/workspace/...` url under the workspace."""
    out = []
    for c in sorted(cues, key=lambda c: c.at_s):
        sound = sounds.get(c.kind)
        if c.muted or sound is None:
            continue
        rel = sound.url.removeprefix("/workspace/")
        out.append(
            SfxInput(
                path=Path(settings.workspace_dir) / rel,
                at_s=c.at_s,
                hit_s=sound.hit_s,
                volume=c.volume,
            )
        )
    return out


def _take_inputs(
    ref: TargetRef, session: NarrationSession, store: NarrationStore
) -> list[TakeInput]:
    """Unmuted takes at their effective start (start + offset), in time order."""
    live = sorted((t for t in session.takes if not t.muted), key=lambda t: t.start_effective_s)
    if not live:
        raise ValueError("no takes")
    return [
        TakeInput(
            path=store.take_path(ref, t.media),
            start_s=max(0.0, t.start_effective_s),
            duration_s=t.duration_s,
            has_camera=t.has_camera,
            media_in_s=t.media_in_s,
            gain=t.gain,
        )
        for t in live
    ]


def _camera_windows(
    session: NarrationSession,
    takes: list[TakeInput],
    video: Path,
    game: str,
    probe: Probe,
    box_for: BoxFor,
) -> list[CameraWindow]:
    """The camera overlays in output pixels; no probe unless a camera take
    exists and something (default box or a region) can show it."""
    camera = [(k, t) for k, t in enumerate(takes, start=1) if t.has_camera]
    shown = session.camera.enabled or any(r.box.enabled for r in session.camera_regions)
    if not camera or not shown:
        return []
    frame = probe(video)
    return windows_for(camera, session.camera_regions, session.camera, game, frame, box_for)


def _render(cmd: list[str], run: Runner) -> None:
    """Run into a temp file and move it into place, so a failed export
    never leaves a half-written `narrated.mp4`."""
    out = Path(cmd[-1])
    part = out.with_name(f"{out.stem}.part{out.suffix}")
    ok, err = run([*cmd[:-1], part.as_posix()])
    if not ok:
        part.unlink(missing_ok=True)
        raise NarrationExportError(f"narration export failed: {err}")
    part.replace(out)
