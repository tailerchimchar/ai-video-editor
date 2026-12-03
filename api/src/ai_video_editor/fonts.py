"""Font files per machine (owner 2026-12-04: the Grok bots' Linux computer is
a third editing machine, so the Windows-only defaults are not enough).

Each kind has an ordered candidate list: the Windows font first (the laptop
and PC look unchanged), then Linux and macOS equivalents. A configured path
that exists always wins; one that does not (a Windows default on Linux) falls
back to the first candidate found.

| Kind | Windows | Linux |
|---|---|---|
| `regular` | Arial | Liberation Sans, DejaVu Sans |
| `bold` | Arial Bold | Liberation Sans Bold, DejaVu Sans Bold |
| `impact` | Impact | Impact (msttcorefonts), Anton (OFL, the free look-alike), DejaVu Sans Bold |
| `emoji` | Segoe UI Emoji | Noto Color Emoji |

`machine-check` reports which file each kind resolved to and says when the
caption font fell back to a non-Impact face.
"""

from __future__ import annotations

from pathlib import Path

_HOME_FONTS = (Path.home() / ".local" / "share" / "fonts", Path.home() / ".fonts")
_LIN = "/usr/share/fonts/truetype"

CANDIDATES: dict[str, tuple[str, ...]] = {
    "regular": (
        "C:/Windows/Fonts/arial.ttf",
        f"{_LIN}/liberation2/LiberationSans-Regular.ttf",
        f"{_LIN}/liberation/LiberationSans-Regular.ttf",
        f"{_LIN}/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ),
    "bold": (
        "C:/Windows/Fonts/arialbd.ttf",
        f"{_LIN}/liberation2/LiberationSans-Bold.ttf",
        f"{_LIN}/liberation/LiberationSans-Bold.ttf",
        f"{_LIN}/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ),
    "impact": (
        "C:/Windows/Fonts/impact.ttf",
        f"{_LIN}/msttcorefonts/Impact.ttf",
        *(str(d / "Anton-Regular.ttf") for d in _HOME_FONTS),
        "/usr/local/share/fonts/Anton-Regular.ttf",
        f"{_LIN}/anton/Anton-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        f"{_LIN}/dejavu/DejaVuSans-Bold.ttf",
    ),
    "emoji": (
        "C:/Windows/Fonts/seguiemj.ttf",
        f"{_LIN}/noto/NotoColorEmoji.ttf",
        "/usr/share/fonts/noto/NotoColorEmoji.ttf",
        "/usr/share/fonts/google-noto-emoji/NotoColorEmoji.ttf",
        "/System/Library/Fonts/Apple Color Emoji.ttc",
    ),
}

# Faces that are only a stand-in for the look the vault asks for.
FALLBACK_FACES = {"impact": ("DejaVuSans-Bold.ttf",)}


def resolve(kind: str, configured: str | None = None, *, exists=None) -> str | None:
    """The configured path when it exists, else the first candidate that
    does; None when nothing is installed."""
    is_file = exists or (lambda p: Path(p).is_file())
    if configured and is_file(configured):
        return configured
    for path in CANDIDATES[kind]:
        if is_file(path):
            return path
    return None


def resolve_or_keep(kind: str, configured: str, *, exists=None) -> str:
    """`resolve`, but keep the configured path when nothing is found, so the
    error a render raises still names the font it wanted."""
    return resolve(kind, configured, exists=exists) or configured


def is_fallback(kind: str, path: str | None) -> bool:
    return bool(path) and Path(path).name in FALLBACK_FACES.get(kind, ())


def drawtext_fontfile(path: str | None) -> str:
    """`fontfile='…':` for ffmpeg drawtext (the drive colon escaped), or ""."""
    if not path:
        return ""
    return "fontfile='" + path.replace("\\", "/").replace(":", "\\:") + "':"
