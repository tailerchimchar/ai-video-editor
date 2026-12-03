"""story-join: one video from several games' story.mp4, a swipe between games.

Rendered in segments (bodies + swipes, video only), one soundtrack pass and a
copy concat, so no ffmpeg pass holds more than two videos."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.story import join
from ai_video_editor.story.bookends import HookPick
from ai_video_editor.story.planner import Chapter, StoryPlan
from ai_video_editor.story.render import StoryRenderError

R1 = "2026-11-23_2056_zeri_8-7-12"
R2 = "2026-11-24_1010_jhin_3-1-9"
R3 = "2026-11-26_0235_xayah_5-0-2"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path / "ws")
    return tmp_path / "ws"


def _story(ws: Path, name: str) -> Path:
    p = ws / "story" / name / "story.mp4"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def _asset(ws: Path, parts: tuple[str, ...]) -> Path:
    a = ws.joinpath(*parts)
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_bytes(b"a")
    return a


@pytest.fixture
def fakes(monkeypatch):
    calls: dict = {"ffmpeg": [], "join_files": [], "bookends": []}

    def write_files(
        rounds,
        out,
        *,
        transition_s,
        title=None,
        subscribe=None,
        lead_s=0.0,
        outro=None,
        hook=None,
        options=None,
    ):
        calls["join_files"].append((list(rounds), transition_s, subscribe))
        calls["bookends"].append((lead_s, outro))
        calls["map"] = (hook, options)
        return Path(out).with_suffix(".join.json")

    def run(cmd, timeout):
        calls["ffmpeg"].append(cmd)
        return True, None

    monkeypatch.setattr(join, "_duration", lambda path: 100.0)
    monkeypatch.setattr(join, "write_join_files", write_files)
    monkeypatch.setattr(join, "_run_ffmpeg", run)
    return calls


def _graph(cmd: list[str]) -> str:
    return cmd[cmd.index("-filter_complex") + 1] if "-filter_complex" in cmd else ""


def _segments(calls) -> list[list[str]]:
    return [c for c in calls["ffmpeg"] if "-an" in c]


def _audio(calls) -> list[str]:
    [a] = [c for c in calls["ffmpeg"] if "-vn" in c]
    return a


def _inputs(cmd: list[str]) -> list[str]:
    return [cmd[i + 1] for i, x in enumerate(cmd) if x == "-i"]


def test_round_label():
    assert join.round_label(R1) == "Zeri 8/7/12"
    assert join.round_label("weird_name") == "weird_name"


def test_swipe_offsets_overlap_each_game():
    assert join.swipe_offsets([100.0, 50.0, 30.0], 0.5) == [99.5, 149.0]


def test_frames_s_snaps_down_to_the_frame_grid():
    assert join.frames_s(100.0) == 100.0
    assert join.frames_s(250.9) == pytest.approx(7527 / 30)
    assert join.frames_s(250.99) == pytest.approx(7529 / 30)


def test_plan_segments_cover_the_joined_length():
    segs = join.plan_segments([10.0, 20.0, 30.0], 0.5, 0.5)
    assert [(s.kind, s.piece) for s in segs] == [
        ("body", 0),
        ("swipe", 0),
        ("body", 1),
        ("swipe", 1),
        ("body", 2),
    ]
    assert [s.start_s for s in segs] == [0.0, 9.0, 1.0, 19.0, 1.0]
    assert [s.dur_s for s in segs] == [9.0, 1.5, 18.0, 1.5, 29.0]
    assert sum(s.dur_s for s in segs) == 60.0 - 2 * 0.5
    # piece 2 starts mid-swipe, where swipe_offsets puts it
    assert segs[1].at_s + 0.5 == join.swipe_offsets([10.0, 20.0, 30.0])[0]
    assert segs[2].frames == 540


def test_plan_segments_rejects_a_piece_shorter_than_two_swipes():
    with pytest.raises(StoryRenderError):
        join.plan_segments([10.0, 1.5, 10.0])


def test_join_swipes_right_to_left_in_segments(ws, fakes, tmp_path):
    s1, s2 = _story(ws, R1), _story(ws, R2)
    out = tmp_path / "o.mp4"
    assert join.join_stories([R1, R2], out) == out
    segs = _segments(fakes)
    assert len(segs) == 3  # body, swipe, body
    assert all(len(_inputs(c)) <= 2 for c in segs)
    body0, swipe, body1 = segs
    assert _inputs(body0) == [s1.as_posix()] and body0[body0.index("-frames:v") + 1] == "2970"
    assert _inputs(swipe) == [s1.as_posix(), s2.as_posix()]
    assert swipe[swipe.index("-ss") + 1] == "99.0"
    assert "xfade=transition=slideleft:duration=0.5:offset=0.5" in _graph(swipe)
    assert body1[body1.index("-ss") + 1] == "1.0"
    g = _graph(_audio(fakes))
    # sample-exact placement: piece 2 delayed to 99.5 s, faded over the swipe
    assert "afade=t=out:st=99.5:d=0.5" in g and "afade=t=in:d=0.5" in g
    assert "adelay=0S|0S" in g and f"adelay={99.5 * 48000:.0f}S|{99.5 * 48000:.0f}S" in g
    assert "amix=inputs=2:duration=longest:normalize=0" in g
    assert "apad=whole_dur=199.5,atrim=duration=199.5" in g
    concat = fakes["ffmpeg"][-1]
    assert concat[:3] == [settings.ffmpeg_path, "-y", "-f"] and concat[-1] == out.as_posix()
    assert "copy" in concat
    assert all("overlay" not in _graph(c) for c in fakes["ffmpeg"])
    assert fakes["join_files"] == [([R1, R2], 0.5, None)]


def test_whoosh_peak_lands_mid_swipe(ws, fakes, tmp_path):
    for r in (R3, R1, R2):
        _story(ws, r)
    wh = _asset(ws, join.WHOOSH_ASSET)
    wh.with_suffix(".json").write_text('{"peak_s": 0.25}')
    join.join_stories([R3, R1, R2], tmp_path / "j.mp4", subscribe_after=None)
    g = _graph(_audio(fakes))
    assert "asplit=2" in g
    assert "adelay=99500|99500" in g  # 99.5 + 0.25 - 0.25
    assert "adelay=199000|199000" in g
    assert "amix=inputs=5:duration=longest:normalize=0" in g  # 3 games + 2 whooshes


def test_narration_sfx_drops_whoosh(ws, fakes, tmp_path):
    for r in (R1, R2):
        _story(ws, r)
    _asset(ws, join.WHOOSH_ASSET)
    join.join_stories([R1, R2], tmp_path / "j.mp4", subscribe_after=None, sfx="narration")
    g = _graph(_audio(fakes))
    assert "asplit" not in g and "amix=inputs=2:" in g
    assert fakes["map"][1].sfx == "narration"


def test_narration_sfx_rerenders_baked_rounds(ws, fakes, tmp_path):
    from ai_video_editor.story.planner import StoryPlan

    rendered = []
    for r in (R1, R2):
        _story(ws, r)
        plan = StoryPlan(asset_id=r, chapters=[], total_s=1.0, mic_stream=None, audio="mixed")
        (ws / "story" / r / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")

    def render(asset_id, round, *, plays=None, sfx=True):
        rendered.append((round, sfx))
        p = ws / "story" / round / "story.json"
        plan = StoryPlan.model_validate_json(p.read_text(encoding="utf-8"))
        p.write_text(plan.model_copy(update={"sfx_baked": sfx}).model_dump_json(), encoding="utf-8")

    join.join_stories([R1, R2], tmp_path / "j.mp4", sfx="narration", render=render)
    assert rendered == [(R1, False), (R2, False)]
    rendered.clear()
    join.join_stories([R1, R2], tmp_path / "k.mp4", sfx="narration", render=render)
    assert rendered == []  # already without the sounds
    join.join_stories([R1, R2], tmp_path / "l.mp4", sfx="baked", render=render)
    assert rendered == [(R1, True), (R2, True)]  # and back


def test_cli_sfx_flag_reaches_apply_edits(ws, monkeypatch):
    from ai_video_editor.story import apply_edits as ae

    seen = {}
    monkeypatch.setattr(ae, "apply_edits", lambda stem, **kw: seen.update(kw) or Path("o"))
    assert join.main(["--apply-edits", "joined_x", "--sfx", "narration"]) == 0
    assert seen["sfx"] == "narration"
    assert join.main(["--apply-edits", "joined_x"]) == 0
    assert seen["sfx"] is None


def test_missing_story_names_it(ws, fakes, tmp_path):
    _story(ws, R1)
    with pytest.raises(StoryRenderError, match=R2):
        join.join_stories([R1, R2], tmp_path / "o.mp4")


def test_cli_default_out(ws, fakes):
    _story(ws, R1)
    _story(ws, R2)
    assert join.main([R1, R2]) == 0
    expected = ws / "story" / "joined_2026-11-23_zeri-jhin.mp4"
    assert fakes["ffmpeg"][-1][-1] == expected.as_posix()


def test_cli_hook_mode_sets_pick_mode(ws, monkeypatch):
    seen = {}
    monkeypatch.setattr(join, "join_stories", lambda *a, **k: seen.update(k) or Path("o.mp4"))
    assert join.main(["r1", "r2", "--hook", "1:1", "--hook-mode", "play"]) == 0
    assert seen["hook"] == [HookPick(1, 1, "", mode="play")]
    join.main(["r1", "r2", "--hook", "1:1"])
    assert seen["hook"][0].mode == "tease"


def test_cli_needs_two_rounds(ws, fakes):
    with pytest.raises(SystemExit):
        join.main([R1])


def test_subscribe_overlay_after_game_one_bottom_centre(ws, fakes, tmp_path):
    # Owner 2026-11-26: after game 1, bottom centre above the ability bar.
    for r in (R3, R1, R2):
        _story(ws, r)
    asset = _asset(ws, join.SUBSCRIBE_ASSET)
    join.join_stories([R3, R1, R2], tmp_path / "j.mp4")
    with_sub = [c for c in _segments(fakes) if asset.as_posix() in c]
    [seg] = with_sub
    # game 2 starts at 99.5; its body segment starts 1.0 s in, at 100.5
    g = _graph(seg)
    assert f"setpts=PTS-STARTPTS+{99.5 + join.SUBSCRIBE_LEAD_S - 100.5}/TB" in g
    assert "overlay=x=(main_w-overlay_w)/2:y=main_h*0.84-overlay_h" in g
    assert "eof_action=pass" in g
    assert _inputs(seg)[0] == join.story_path(R1).as_posix()
    [(rounds, swipe, sub)] = fakes["join_files"]
    assert rounds == [R3, R1, R2] and swipe == 0.5 and sub[0] == 1


def test_no_subscribe_without_asset_or_when_disabled(ws, fakes, tmp_path):
    _story(ws, R1)
    _story(ws, R2)
    join.join_stories([R1, R2], tmp_path / "a.mp4")  # no asset on disk
    _asset(ws, join.SUBSCRIBE_ASSET)
    join.join_stories([R1, R2], tmp_path / "b.mp4", subscribe_after=None)
    join.join_stories([R1, R2], tmp_path / "c.mp4", subscribe_after=2)  # after the last game
    assert all("overlay" not in _graph(c) for c in fakes["ffmpeg"])
    assert all(sub is None for _, _, sub in fakes["join_files"])


def _hook_plan() -> StoryPlan:
    chapters = [
        Chapter(title="a", start_s=0, end_s=60, kind="lane"),
        Chapter(
            title="c", start_s=100, end_s=140, kind="fight", kill_times_s=[120, 128], play_id="p00"
        ),
    ]
    return StoryPlan(chapters=chapters, total_s=100, mic_stream=None, audio="mixed", cards=False)


def test_hook_clips_apply_offsets_inside_the_chapter(ws, monkeypatch):
    plan = StoryPlan(
        chapters=[
            Chapter(
                title="c",
                start_s=100,
                end_s=140,
                kind="fight",
                kill_times_s=[120, 128],
                play_id="p00",
            )
        ],
        total_s=40,
        mic_stream=None,
        audio="mixed",
        cards=False,
    )
    monkeypatch.setattr(join, "_load_plan", lambda r: plan)
    clip = join.hook_clips(["r1"], [HookPick(1, 1, "", mode="play", start_s=3.0, end_s=20.0)])[0]
    assert (clip.rec_start_s, clip.rec_end_s) == (113.0, 140.0)  # end clamped to the chapter
    assert (clip.start_s, clip.end_s) == (13.0, 40.0)


def test_hook_and_outro_wrap_the_games(ws, fakes, tmp_path, monkeypatch):
    from ai_video_editor.story import bookends

    for r in (R3, R1, R2):
        _story(ws, r)
    asset = _asset(ws, join.SUBSCRIBE_ASSET)
    seen: dict = {}

    def fake_hook(clips, work, *, title):
        seen["hook"] = (clips, title)
        return [work / "hook_1.mp4", work / "hook_2.mp4"]

    def fake_outro(last, work, *, subscribe, music, music_start_s):
        seen["outro"] = last
        return work / "outro.mp4"

    monkeypatch.setattr(join, "hook_clips", lambda rounds, picks: list(picks))
    monkeypatch.setattr(join, "_load_plan", lambda r: _hook_plan())
    monkeypatch.setattr(join, "_offset", lambda plan: 0.0)
    monkeypatch.setattr(bookends, "render_hook", fake_hook)
    monkeypatch.setattr(bookends, "render_outro", fake_outro)
    out = tmp_path / "j.mp4"
    picks = [bookends.HookPick(3, 2), bookends.HookPick(2, 2)]
    join.join_stories([R3, R1, R2], out, hook=picks, hook_title="Want to know?", outro=True)
    work = join.parts_dir(out)
    assert seen == {"hook": (picks, "Want to know?"), "outro": join.story_path(R2)}
    audio_in = _inputs(_audio(fakes))
    assert audio_in[:2] == [(work / "hook_1.mp4").as_posix(), (work / "hook_2.mp4").as_posix()]
    assert audio_in[5] == (work / "outro.mp4").as_posix()
    segs = _segments(fakes)
    assert sum("slideleft" in _graph(c) for c in segs) == 5
    # 6 pieces of 100 s: game 1 starts at 199.0, game 2 at 298.5 -> overlay in game 2's body
    [sub_seg] = [c for c in segs if asset.as_posix() in c]
    assert _inputs(sub_seg)[0] == join.story_path(R1).as_posix()
    [(lead, outro)] = fakes["bookends"]
    assert lead == 199.0 and outro == (100.0, work / "outro.mp4")


def test_parts_dir_is_hidden_under_story(ws, tmp_path):
    assert join.parts_dir(tmp_path / "joined_x.mp4") == ws / "story" / "_joined" / "joined_x"


def test_join_writes_hook_block_and_options(ws, fakes, tmp_path, monkeypatch):
    from ai_video_editor.story import bookends
    from ai_video_editor.story.bookends import HookClip

    for r in (R1, R2):
        _story(ws, r)
    clips = [
        HookClip(join.story_path(R1), 10.0, 20.0, "", rec_start_s=110.0, rec_end_s=120.0),
        HookClip(join.story_path(R2), 5.0, 12.0, "", rec_start_s=105.0, rec_end_s=112.0),
    ]
    monkeypatch.setattr(join, "hook_clips", lambda rounds, picks: clips)
    monkeypatch.setattr(join, "_load_plan", lambda r: _hook_plan())
    monkeypatch.setattr(join, "_offset", lambda plan: 5.0)
    monkeypatch.setattr(
        bookends, "render_hook", lambda c, work, *, title: [work / "h1.mp4", work / "h2.mp4"]
    )
    monkeypatch.setattr(bookends, "render_outro", lambda *a, **k: Path("o.mp4"))
    picks = [HookPick(1, 2, "", id="keep0001"), HookPick(2, 2)]
    join.join_stories([R1, R2], tmp_path / "j.mp4", hook=picks, hook_title="t", outro=True)
    hook, options = fakes["map"]
    assert [p.at_s for p in hook.picks] == [0.0, 100.0]  # rendered piece lengths
    assert hook.picks[0].id == "keep0001" and len(hook.picks[1].id) == 8
    assert hook.picks[0].chapter_id == f"{R1}:p00" and hook.picks[0].offset_s == 5.0
    assert [e.rec_s for e in hook.picks[0].events] == [120, 128]
    assert hook.picks[1].video_start_s == 99.5 and hook.picks[0].video_end_s == 100.0
    assert options.outro is True and options.subscribe_after == 1


def test_cli_apply_edits_needs_no_rounds(ws, monkeypatch):
    from ai_video_editor.story import apply_edits as ae

    seen = {}

    def fake(stem, *, force=False, **kw):
        seen.update(stem=stem, force=force)
        return Path("o.mp4")

    monkeypatch.setattr(ae, "apply_edits", fake)
    assert join.main(["--apply-edits", "joined_x"]) == 0
    assert seen == {"stem": "joined_x", "force": False}
    assert join.main(["--apply-edits", "joined_x", "--force-edits"]) == 0
    assert seen["force"] is True
    with pytest.raises(SystemExit):
        join.main(["--apply-edits", "joined_x", R1])


@pytest.mark.parametrize(
    "extra",
    [
        ["--out", "x.mp4"],
        ["--title", "T"],
        ["--hook", "1:2"],
        ["--hook-mode", "play"],
        ["--hook-title", "Hi"],
        ["--outro"],
        ["--music", "m.mp3"],
        ["--music-start", "3"],
        ["--subscribe-after", "2"],
    ],
)
def test_cli_apply_edits_refuses_join_flags(ws, monkeypatch, extra, capsys):
    from ai_video_editor.story import apply_edits as ae

    called = []
    monkeypatch.setattr(ae, "apply_edits", lambda *a, **k: called.append(a) or Path("o"))
    with pytest.raises(SystemExit):
        join.main(["--apply-edits", "joined_x", *extra])
    assert called == []
    assert extra[0] in capsys.readouterr().err


def test_write_join_files_records_each_recording_length(ws, tmp_path, monkeypatch):
    from ai_video_editor.story.join_map import JoinHook, JoinMap

    for r in (R1, R2):
        _story(ws, r)
    plans = {R1: _hook_plan(), R2: _hook_plan().model_copy(update={"asset_id": "a2"})}
    monkeypatch.setattr(join, "_load_plan", lambda r: plans[r])
    monkeypatch.setattr(join, "_offset", lambda plan: 0.0)
    monkeypatch.setattr(join, "_duration", lambda path: 100.0)
    monkeypatch.setattr(join, "_rec_duration", lambda plan: 1800.5 if plan.asset_id else None)
    path = join.write_join_files([R1, R2], tmp_path / "j.mp4", hook=JoinHook())
    jm = JoinMap.model_validate_json(path.read_text(encoding="utf-8"))
    assert jm.schema_version == 3
    assert [g.rec_duration_s for g in jm.games] == [None, 1800.5]
    assert jm.games[0].chapters[1].id == f"{R1}:p00"


def test_rec_duration_probes_the_asset_source(tmp_path, monkeypatch):
    from ai_video_editor.narration import strips
    from ai_video_editor.story import cli

    src = tmp_path / "vod.mp4"
    src.write_bytes(b"v")
    plan = _hook_plan().model_copy(update={"asset_id": "a1"})
    monkeypatch.setattr(cli, "asset_path", lambda a: str(src) if a == "a1" else None)
    monkeypatch.setattr(strips, "probe_duration", lambda p: 1834.567)
    assert join._rec_duration(plan) == 1834.57


def test_rec_duration_is_none_on_any_failure(tmp_path, monkeypatch):
    from ai_video_editor.narration import strips
    from ai_video_editor.story import cli

    def boom(p):
        raise ValueError("bad probe")

    plan = _hook_plan().model_copy(update={"asset_id": "a1"})
    assert join._rec_duration(_hook_plan()) is None  # no asset id
    monkeypatch.setattr(cli, "asset_path", lambda a: None)
    assert join._rec_duration(plan) is None  # unknown asset
    monkeypatch.setattr(cli, "asset_path", lambda a: str(tmp_path / "gone.mp4"))
    assert join._rec_duration(plan) is None  # file not on this machine
    (tmp_path / "gone.mp4").write_bytes(b"v")
    monkeypatch.setattr(strips, "probe_duration", boom)
    assert join._rec_duration(plan) is None
    monkeypatch.setattr(cli, "asset_path", lambda a: (_ for _ in ()).throw(OSError("db")))
    assert join._rec_duration(plan) is None


def test_intro_replaces_the_montage_hook(ws, fakes, tmp_path, monkeypatch):
    from ai_video_editor.story import bookends

    for r in (R1, R2):
        _story(ws, r)
    intro = ws / "assets" / "hook" / "hook_v2.mp4"
    intro.parent.mkdir(parents=True)
    intro.write_bytes(b"x")

    def no_hook(*a, **k):
        raise AssertionError("the montage hook must not render")

    monkeypatch.setattr(bookends, "render_hook", no_hook)
    monkeypatch.setattr(join, "_load_plan", lambda r: _hook_plan())
    monkeypatch.setattr(join, "_offset", lambda plan: 0.0)
    join.join_stories([R1, R2], tmp_path / "j.mp4", intro=intro)
    assert _inputs(_audio(fakes))[0] == intro.as_posix()
    [(lead, _)] = fakes["bookends"]
    assert lead == 99.5  # the 100 s intro minus the swipe into game 1
    hook, options = fakes["map"]
    assert hook.mode == "play" and hook.picks == []
    assert options.intro == "assets/hook/hook_v2.mp4"  # WORKSPACE-relative: both machines


def test_intro_and_hook_clips_are_exclusive(ws, fakes, tmp_path):
    for r in (R1, R2):
        _story(ws, r)
    with pytest.raises(ValueError, match="intro replaces the hook"):
        join.join_stories([R1, R2], tmp_path / "j.mp4", hook=[HookPick(1, 1)], intro=tmp_path)
    with pytest.raises(StoryRenderError, match="intro video missing"):
        join.join_stories([R1, R2], tmp_path / "j.mp4", intro=tmp_path / "nope.mp4")


def test_intro_path_resolves_relative_refs_under_workspace(ws, tmp_path):
    assert join.intro_path("assets/hook/h.mp4") == ws / "assets" / "hook" / "h.mp4"
    assert join.intro_ref(ws / "assets" / "h.mp4") == "assets/h.mp4"
    outside = tmp_path / "elsewhere" / "h.mp4"
    assert join.intro_ref(outside) == outside.resolve().as_posix()
    assert join.intro_path(join.intro_ref(outside)) == outside.resolve()


def test_cli_publishes_the_join_unless_no_publish(ws, monkeypatch):
    from ai_video_editor.story import apply_edits as ae

    monkeypatch.setattr(ae, "apply_edits", lambda stem, **kw: Path("o"))
    pushed: list[str] = []
    monkeypatch.setattr(join, "_publish", lambda stem: pushed.append(stem) or "pushed")
    assert join.main(["--apply-edits", "joined_x"]) == 0
    assert pushed == ["joined_x"]
    assert join.main(["--apply-edits", "joined_x", "--no-publish"]) == 0
    assert pushed == ["joined_x"]


def test_cli_new_join_publishes_its_stem(ws, fakes, monkeypatch):
    _story(ws, R1)
    _story(ws, R2)
    pushed: list[str] = []
    monkeypatch.setattr(join, "_publish", lambda stem: pushed.append(stem) or "pushed")
    assert join.main([R1, R2]) == 0
    assert pushed == ["joined_2026-11-23_zeri-jhin"]
