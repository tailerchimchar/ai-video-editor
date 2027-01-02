"""Measure caption text with the font that libass renders."""

from __future__ import annotations

import logging
import os
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import fonts

_log = logging.getLogger(__name__)
_REFERENCE_SIZE = 1000


@dataclass
class CaptionFontMetrics:
    font: Any
    scale: float

    def __call__(self, text: str) -> float:
        """Rendered width as a fraction of the ASS font size."""
        return float(self.font.getlength(text)) / _REFERENCE_SIZE * self.scale


_CACHE: dict[str, CaptionFontMetrics] = {}


def _libass_scale(path: Path, index: int = 0) -> float:
    """Convert PIL's em-based size to libass's ascender-to-descender size."""
    with path.open("rb") as f:
        header = f.read(12)
        if header[:4] == b"ttcf":
            f.seek(12 + 4 * index)
            offset = struct.unpack(">I", f.read(4))[0]
            f.seek(offset)
            header = f.read(12)
        count = struct.unpack_from(">H", header, 4)[0]
        tables: dict[bytes, int] = {}
        for _ in range(count):
            tag, _, offset, _ = struct.unpack(">4sIII", f.read(16))
            tables[tag] = offset
        f.seek(tables[b"head"] + 18)
        units = struct.unpack(">H", f.read(2))[0]
        ascent = descent = 0
        if b"OS/2" in tables:
            f.seek(tables[b"OS/2"] + 74)
            ascent, descent = struct.unpack(">HH", f.read(4))
        if ascent + descent == 0 and b"hhea" in tables:
            f.seek(tables[b"hhea"] + 4)
            a, d = struct.unpack(">hh", f.read(4))
            ascent, descent = a, -d
        if units <= 0 or ascent + descent <= 0:
            raise ValueError("Font has no usable size metrics")
        return units / (ascent + descent)


def _find_font(family: str) -> tuple[Path, int] | None:
    from PIL import ImageFont

    candidates = list(fonts.CANDIDATES["impact"]) if family.casefold() == "impact" else []
    if family.casefold() == "impact":
        candidates.insert(0, str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/impact.ttf"))
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            try:
                name = ImageFont.truetype(str(path), 20).getname()
            except OSError:
                continue
            if family.casefold() in {
                (name[0] or "").casefold(),
                f"{name[0]} {name[1]}".strip().casefold(),
            }:
                return path, 0

    executable = shutil.which("fc-match")
    if executable:
        pattern = family
        for char in ("\\", "-", ":", ","):
            pattern = pattern.replace(char, "\\" + char)
        result = subprocess.run(
            [executable, "-f", "%{file}\n%{index}\n", pattern],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=5,
        )
        lines = result.stdout.splitlines()
        if lines and lines[0]:
            index = int(lines[1]) & 0xFFFF if len(lines) > 1 and lines[1].strip() else 0
            return Path(lines[0]), index

    return None


def load_caption_font(family: str) -> CaptionFontMetrics | None:
    """Load the rendered font, or return None so the caller can estimate widths."""
    if family in _CACHE:
        return _CACHE[family]
    try:
        from PIL import ImageFont

        found = _find_font(family)
        if found is None:
            return None
        path, index = found
        metrics = CaptionFontMetrics(
            font=ImageFont.truetype(str(path), _REFERENCE_SIZE, index=index),
            scale=_libass_scale(path, index),
        )
    except Exception as e:
        _log.warning("Could not measure caption font %s (%s); using estimated widths", family, e)
        return None
    _CACHE[family] = metrics
    return metrics
