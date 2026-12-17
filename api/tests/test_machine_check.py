"""machine-check: what a machine lacks to edit (owner 2026-12-04)."""

from __future__ import annotations

from pathlib import Path

from ai_video_editor import machine_check as mc
from ai_video_editor.config import settings


def test_report_fails_on_a_required_miss_and_shows_the_fix():
    lines: list[str] = []
    rc = mc.report(
        [mc.Check("python", True, "3.10"), mc.Check("data repo", False, "no checkout", "clone it")],
        lines.append,
    )
    assert rc == 1
    assert any("MISS data repo" in ln and "clone it" in ln for ln in lines)
    assert lines[-1] == "not ready: data repo"


def test_optional_misses_never_fail():
    lines: list[str] = []
    rc = mc.report(
        [mc.Check("key RIOT_API_KEY", False, "not set", "x", required=False)], lines.append
    )
    assert rc == 0 and lines[0].startswith("warn") and lines[-1] == "ready to edit"


def test_supabase_names_the_wrong_key(monkeypatch):
    monkeypatch.setattr(settings, "supabase_s3_endpoint", "")
    (c,) = mc.check_supabase()
    assert not c.ok and "SUPABASE_KEY" in c.detail


def test_supabase_online_reaches_both_buckets(monkeypatch):
    monkeypatch.setattr(settings, "supabase_s3_endpoint", "https://x")
    monkeypatch.setattr(settings, "supabase_s3_access_key_id", "a")
    monkeypatch.setattr(settings, "supabase_s3_secret_access_key", "b")
    seen = []

    class S3:
        def head_bucket(self, Bucket):  # noqa: N803
            seen.append(Bucket)

    checks = mc.check_supabase(lambda: S3(), online=True)
    assert all(c.ok for c in checks) and seen == ["videos", "assets"]


def test_encoder_missing_says_libx264(monkeypatch):
    monkeypatch.setattr(settings, "ffmpeg_video_codec", "h264_nvenc")

    def run(cmd):
        if "-c:v" in cmd:
            return 1, "[h264_nvenc] Cannot load nvcuda.dll\n"
        return 0, "ffmpeg version 7.1.5\n"

    checks = {c.name: c for c in mc.check_ffmpeg(run)}
    assert checks["ffmpeg"].ok and checks["ffmpeg"].detail == "ffmpeg version 7.1.5"
    enc = checks["video encoder"]
    assert not enc.ok and "nvcuda" in enc.detail and "libx264" in enc.fix


def test_fonts_on_the_bot_computer(monkeypatch):
    lin = "/usr/share/fonts/truetype"
    have = {f"{lin}/noto/NotoColorEmoji.ttf", f"{lin}/dejavu/DejaVuSans-Bold.ttf",
            f"{lin}/dejavu/DejaVuSans.ttf"}  # fmt: skip
    monkeypatch.setattr(settings, "caption_impact_font_path", "C:/Windows/Fonts/impact.ttf")
    monkeypatch.setattr(settings, "caption_emoji_font_path", "C:/Windows/Fonts/seguiemj.ttf")
    monkeypatch.setattr(settings, "caption_font_path", "C:/Windows/Fonts/arial.ttf")
    checks = {c.name: c for c in mc.check_fonts(exists=lambda p: p in have)}
    assert checks["font emoji"].ok and "Noto" in checks["font emoji"].detail
    impact = checks["font impact"]
    assert not impact.ok and not impact.required and "Anton" in impact.fix


def test_data_repo_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "nope")
    c = mc.check_data_repo()
    assert not c.ok and "ai-video-editor-data" in c.fix


def test_assets_missing_points_at_assets_pull(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    (tmp_path / "sfx").mkdir()
    (tmp_path / "sfx" / "kaching.wav").write_bytes(b"x")
    c = mc.check_assets()
    assert not c.ok and "death.wav" in c.detail and c.fix == "uv run assets-pull"


def test_ram_low_is_a_warning():
    c = mc.check_ram(lambda: 2.9)
    assert not c.ok and not c.required and "one render at a time" in c.fix


def test_keys_print_names_never_values(monkeypatch):
    monkeypatch.setattr(settings, "riot_api_key", "RGAPI-secret")
    text = " ".join(f"{c.name} {c.detail}" for c in mc.check_keys())
    assert "secret" not in text and "key RIOT_API_KEY set" in text


def test_script_registered():
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'machine-check = "ai_video_editor.machine_check:main"' in text


def test_libass_present_is_ok_and_optional():
    listing = " ... ass               V->V       Render ASS subtitles using libass.\n"
    c = mc.check_libass(lambda cmd: (0, listing))
    assert c.ok and not c.required


def test_libass_missing_warns_with_a_fix_and_never_fails_the_run():
    listing = " T.C drawtext          V->V       Draw text.\n"
    c = mc.check_libass(lambda cmd: (0, listing))
    assert not c.ok and not c.required and "libass" in c.fix
    assert mc.report([c], lambda _l: None) == 0


def test_libass_unrunnable_ffmpeg_is_reported_not_raised():
    c = mc.check_libass(lambda cmd: (1, "ffmpeg: not found"))
    assert not c.ok and not c.required
