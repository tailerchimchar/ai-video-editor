"""Font resolution on Windows and Linux (the Grok bot computer, 2026-12-04)."""

from __future__ import annotations

from ai_video_editor import fonts

LIN = "/usr/share/fonts/truetype"


def _on(*present: str):
    have = set(present)
    return lambda p: p in have


def test_windows_defaults_are_unchanged():
    on_windows = _on("C:/Windows/Fonts/impact.ttf", f"{LIN}/dejavu/DejaVuSans-Bold.ttf")
    path = fonts.resolve("impact", "C:/Windows/Fonts/impact.ttf", exists=on_windows)
    assert path == "C:/Windows/Fonts/impact.ttf"


def test_linux_falls_back_from_the_windows_default():
    bot = _on(f"{LIN}/noto/NotoColorEmoji.ttf", f"{LIN}/dejavu/DejaVuSans-Bold.ttf",
              f"{LIN}/dejavu/DejaVuSans.ttf")  # fmt: skip
    assert fonts.resolve("emoji", "C:/Windows/Fonts/seguiemj.ttf", exists=bot) == (
        f"{LIN}/noto/NotoColorEmoji.ttf"
    )
    assert fonts.resolve("regular", "C:/Windows/Fonts/arial.ttf", exists=bot) == (
        f"{LIN}/dejavu/DejaVuSans.ttf"
    )
    impact = fonts.resolve("impact", "C:/Windows/Fonts/impact.ttf", exists=bot)
    assert impact == f"{LIN}/dejavu/DejaVuSans-Bold.ttf"
    assert fonts.is_fallback("impact", impact)


def test_anton_beats_the_dejavu_stand_in():
    anton = str(fonts._HOME_FONTS[0] / "Anton-Regular.ttf")
    bot = _on(anton, f"{LIN}/dejavu/DejaVuSans-Bold.ttf")
    path = fonts.resolve("impact", "C:/Windows/Fonts/impact.ttf", exists=bot)
    assert path == anton and not fonts.is_fallback("impact", path)


def test_a_configured_font_that_exists_wins():
    bot = _on("/opt/my.ttf", f"{LIN}/noto/NotoColorEmoji.ttf")
    assert fonts.resolve("emoji", "/opt/my.ttf", exists=bot) == "/opt/my.ttf"


def test_nothing_installed_keeps_the_configured_name():
    assert fonts.resolve("emoji", "C:/x.ttf", exists=_on()) is None
    assert fonts.resolve_or_keep("emoji", "C:/x.ttf", exists=_on()) == "C:/x.ttf"


def test_drawtext_fontfile_escapes_the_drive_colon():
    assert fonts.drawtext_fontfile("C:/Windows/Fonts/arial.ttf") == (
        "fontfile='C\\:/Windows/Fonts/arial.ttf':"
    )
    assert fonts.drawtext_fontfile(f"{LIN}/dejavu/DejaVuSans.ttf") == (
        f"fontfile='{LIN}/dejavu/DejaVuSans.ttf':"
    )
    assert fonts.drawtext_fontfile(None) == ""
