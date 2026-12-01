"""join_map: where each game and chapter sits in a joined video; YouTube chapters."""

from __future__ import annotations

from pathlib import Path

from ai_video_editor.story.broll import BRollInsert
from ai_video_editor.story.join_map import (
    SUBSCRIBE_LEAD_S,
    JoinHook,
    JoinHookEvent,
    JoinHookPick,
    JoinMap,
    build_join_map,
    chapter_id,
    youtube_chapters,
)
from ai_video_editor.story.planner import Chapter, StoryPlan


def _plan(*chapters: Chapter) -> StoryPlan:
    return StoryPlan(
        chapters=list(chapters), total_s=0.0, mic_stream=None, audio="mixed", cards=False
    )


def _ch(title, start, end, kills=(), deaths=(), broll=()) -> Chapter:
    return Chapter(
        title=title,
        start_s=start,
        end_s=end,
        kind="lane",
        kill_times_s=list(kills),
        death_times_s=list(deaths),
        broll=list(broll),
    )


def _map(subscribe=None, hook=None, rec_durations_s=None):
    p1 = _plan(_ch("The opening", 60, 160, kills=[100]), _ch("Fight", 300, 330, deaths=[310]))
    item = BRollInsert(item_id=3070, mic_start_s=400, mic_end_s=404, src_start_s=400, src_end_s=404)
    p2 = _plan(_ch("The opening", 20, 120, broll=[item]))
    return build_join_map(
        video=Path("j.mp4"),
        title="How to destroy lane in 5 minutes",
        rounds=["r1", "r2"],
        labels=["Xayah 5/0/2", "Kai'sa 7/1/3"],
        plans=[p1, p2],
        offsets_s=[-10.0, 40.0],
        story_durations_s=[130.0, 100.0],
        card_s=2.5,
        story_card_s=2.5,
        story_jsons=[Path("a/story.json"), Path("b/story.json")],
        digest_jsons=[Path("a/digest.json"), None],
        subscribe=subscribe,
        hook=hook,
        rec_durations_s=rec_durations_s,
    )


def test_games_and_chapters_are_placed_after_each_card():
    jm = _map()
    g1, g2 = jm.games
    assert (g1.video_start_s, g1.story_start_s, g1.video_end_s) == (0.0, 2.5, 132.5)
    assert (g2.video_start_s, g2.story_start_s, g2.video_end_s) == (132.5, 135.0, 235.0)
    assert [c.video_start_s for c in g1.chapters] == [2.5, 102.5]  # 100 s opening, no cards
    assert (g1.chapters[0].game_start_s, g1.chapters[0].game_end_s) == (70.0, 170.0)  # rec - offset
    assert (g1.chapters[0].kills, g1.chapters[1].deaths) == (1, 1)
    assert g2.chapters[0].items == [3070]
    assert g1.digest_json and g2.digest_json is None
    assert jm.duration_s == 235.0 and jm.inserts == []


def test_swipe_overlap_without_cards():
    p1 = _plan(_ch("The opening", 60, 160))
    p2 = _plan(_ch("The opening", 20, 120))
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1", "r2"],
        labels=["A", "B"],
        plans=[p1, p2],
        offsets_s=[0.0, 0.0],
        story_durations_s=[100.0, 100.0],
        card_s=0.0,
        story_card_s=2.5,
        story_jsons=[Path("a"), Path("b")],
        digest_jsons=[None, None],
        subscribe=(1, 5.0, Path("sub.mov")),
        transition_s=0.5,
    )
    g1, g2 = jm.games
    assert (g1.video_start_s, g1.video_end_s) == (0.0, 100.0)
    assert (g2.video_start_s, g2.story_start_s, g2.video_end_s) == (99.5, 99.5, 199.5)
    assert jm.duration_s == 199.5 and jm.inserts[0].at_s == 99.5 + SUBSCRIBE_LEAD_S


def test_hook_lead_and_outro_shift_the_map_and_chapters():
    p1 = _plan(_ch("The opening", 60, 160))
    p2 = _plan(_ch("The opening", 20, 120))
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1", "r2"],
        labels=["A", "B"],
        plans=[p1, p2],
        offsets_s=[0.0, 0.0],
        story_durations_s=[100.0, 100.0],
        card_s=0.0,
        story_card_s=2.5,
        story_jsons=[Path("a"), Path("b")],
        digest_jsons=[None, None],
        transition_s=0.5,
        lead_s=19.0,
        outro=(12.0, Path("outro.mp4")),
    )
    g1, g2 = jm.games
    assert (g1.video_start_s, g2.video_start_s, g2.video_end_s) == (19.0, 118.5, 218.5)
    assert (jm.intro_s, jm.outro_s, jm.duration_s) == (19.0, 12.0, 230.0)
    assert [i.kind for i in jm.inserts] == ["hook", "outro"] and jm.inserts[1].at_s == 218.0
    lines = youtube_chapters(jm).splitlines()
    assert lines[:2] == ["0:00 Intro", "0:19 A: The opening"]
    assert lines[-2:] == ["1:58 B: The opening", "3:38 Outro"]


def test_subscribe_insert_lands_in_the_game_after_n():
    jm = _map(subscribe=(1, 4.0, Path("sub.mov")))
    [ins] = jm.inserts
    assert ins.kind == "subscribe" and ins.at_s == 135.0 + SUBSCRIBE_LEAD_S and ins.dur_s == 4.0


def test_subscribe_after_the_last_game_is_ignored():
    assert _map(subscribe=(2, 4.0, Path("sub.mov"))).inserts == []


def test_youtube_chapters_start_at_zero_and_skip_short_entries():
    text = youtube_chapters(_map())
    lines = text.strip().splitlines()
    assert lines[0] == "0:00 Xayah 5/0/2: The opening"
    assert "1:42 Fight" in lines  # 102.5 s
    assert "2:12 Kai'sa 7/1/3: The opening" in lines  # game card at 132.5 s
    assert all(len(line.split(" ", 1)) == 2 for line in lines)


def test_chapter_name_cleans_planner_play_titles():
    from ai_video_editor.story.join_map import chapter_name

    assert (
        chapter_name(
            "4v3 objective_fight in top_lane, owner follow_up, won 2-for-1, then DRAGON/AIR_DRAGON"
        )
        == "4v3 objective fight · won 2-for-1 · air dragon"
    )
    assert (
        chapter_name("2v2 skirmish in bot_lane, owner initiator_kill, won 2-for-0")
        == "2v2 skirmish · won 2-for-0"
    )
    assert chapter_name("First back") == "First back"


def test_chapter_id_uses_play_id_or_kind_and_start():
    play = Chapter(title="x", start_s=240.6, end_s=260.7, kind="lane", play_id="p01")
    assert chapter_id("r1", play) == "r1:p01"
    early = Chapter(title="The opening", start_s=50.0, end_s=204.1, kind="early")
    assert chapter_id("r1", early) == "r1:early@50.0"


def test_map_v2_carries_hook_block_and_event_times():
    pick = JoinHookPick(
        id="a1b2c3d4",
        chapter_id="r1:p01",
        round="r1",
        chapter_index=1,
        rec_start_s=300.0,
        rec_end_s=312.0,
        offset_s=-10.0,
        at_s=0.0,
        video_start_s=0.0,
        video_end_s=12.0,
        events=[JoinHookEvent(rec_s=310.0, kind="death")],
        chapter_rec_start_s=300.0,
        chapter_rec_end_s=330.0,
    )
    jm = _map(hook=JoinHook(mode="play", title="t", picks=[pick]))
    assert jm.schema_version == 3 and jm.hook.picks[0].chapter_id == "r1:p01"
    assert len(jm.hook.picks[0].id) == 8
    assert jm.games[0].chapters[0].kill_times_s == [110.0]  # rec 100 - offset -10
    assert jm.games[0].chapters[1].death_times_s == [320.0]
    assert JoinMap.model_validate_json(jm.model_dump_json()).hook == jm.hook


def test_map_without_hook_is_v1():
    assert _map().schema_version == 1 and _map().hook is None
    assert _map().options.subscribe_after == 1


def test_hook_block_at_s_follows_rendered_lengths_with_the_freeze():
    from ai_video_editor.story.bookends import HookClip, HookPick
    from ai_video_editor.story.join_map import hook_block

    plan = _plan(_ch("c", 100, 140, kills=[120]))
    clips = [HookClip(Path("s.mp4"), 0.0, 10.0, ""), HookClip(Path("s.mp4"), 0.0, 10.0, "")]
    hook = hook_block(
        ["r1"],
        [plan],
        [HookPick(1, 1), HookPick(1, 1)],
        clips,
        [0.0, 10.9],
        [11.4, 9.0],
        [0.0],
        mode="tease",
        title=None,
    )
    assert [p.at_s for p in hook.picks] == [0.0, 11.4]


def test_map_chapters_carry_play_id_and_hook_base_window():
    from ai_video_editor.story.bookends import hook_window_rec

    quiet = _ch("The opening", 60, 160)
    play = _ch("Fight, owner won", 300, 330, kills=[310]).model_copy(update={"play_id": "p01"})
    plan = _plan(quiet, play)
    kw = dict(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1"],
        labels=["X"],
        plans=[plan],
        offsets_s=[-10.0],
        story_durations_s=[100.0],
        card_s=0.0,
        story_card_s=0.0,
        story_jsons=[Path("a/story.json")],
        digest_jsons=[None],
    )
    for mode in ("tease", "play"):
        jm = build_join_map(**kw, hook_mode=mode)
        a, b = jm.games[0].chapters
        assert (a.play_id, a.hook_rec_start_s, a.hook_rec_end_s) == (None, None, None)
        assert b.play_id == "p01"
        assert (b.hook_rec_start_s, b.hook_rec_end_s) == hook_window_rec(plan, 1, mode)
        assert jm.games[0].offset_s == -10.0
        assert JoinMap.model_validate_json(jm.model_dump_json()) == jm
    assert (
        build_join_map(**kw).games[0].chapters[1].hook_rec_start_s
        == hook_window_rec(plan, 1, "tease")[0]
    )


def test_too_short_chapter_gets_no_hook_window():
    plan = _plan(_ch("Blink", 300, 301, kills=[300.5]))
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1"],
        labels=["X"],
        plans=[plan],
        offsets_s=[0.0],
        story_durations_s=[10.0],
        card_s=0.0,
        story_card_s=0.0,
        story_jsons=[Path("a/story.json")],
        digest_jsons=[None],
        hook_mode="play",
    )
    assert jm.games[0].chapters[0].hook_rec_start_s is None


def test_old_maps_without_the_new_fields_still_parse():
    jm = _map()
    raw = jm.model_dump()
    for g in raw["games"]:
        g.pop("offset_s")
        for c in g["chapters"]:
            for k in ("play_id", "hook_rec_start_s", "hook_rec_end_s"):
                c.pop(k)
    old = JoinMap.model_validate(raw)
    assert old.games[0].offset_s == 0.0 and old.games[0].chapters[0].play_id is None


def _pick() -> JoinHookPick:
    return JoinHookPick(
        id="a1b2c3d4",
        chapter_id="r1:p01",
        round="r1",
        chapter_index=1,
        rec_start_s=300.0,
        rec_end_s=312.0,
        offset_s=-10.0,
        at_s=0.0,
        video_start_s=0.0,
        video_end_s=12.0,
        chapter_rec_start_s=300.0,
        chapter_rec_end_s=330.0,
    )


def _assert_v3_chapters(jm: JoinMap, plans: list[StoryPlan], card: float) -> None:
    from ai_video_editor.story.hook_edits import chapter_id_of

    for g, plan in zip(jm.games, plans, strict=True):
        for n, (c, pc) in enumerate(zip(g.chapters, plan.chapters, strict=True)):
            assert c.id == chapter_id_of(g, c)
            assert (c.rec_start_s, c.rec_end_s) == (pc.start_s, pc.end_s)
            assert c.split_from is None
            assert c.video_start_s <= c.video_end_s <= g.video_end_s
            if n + 1 < len(g.chapters):
                assert c.video_end_s == round(g.chapters[n + 1].video_start_s - card, 2)
            else:
                assert c.video_end_s == g.video_end_s


def test_map_v3_chapters_carry_ids_recording_windows_and_video_ends():
    jm = _map(hook=JoinHook(picks=[_pick()]), rec_durations_s=[1800.0, None])
    assert jm.schema_version == 3
    p1 = _plan(_ch("The opening", 60, 160, kills=[100]), _ch("Fight", 300, 330, deaths=[310]))
    p2 = _plan(_ch("The opening", 20, 120))
    _assert_v3_chapters(jm, [p1, p2], 0.0)
    assert [c.id for c in jm.games[0].chapters] == ["r1:lane@60.0", "r1:lane@300.0"]
    assert [c.video_end_s for c in jm.games[0].chapters] == [102.5, 132.5]
    assert [g.rec_duration_s for g in jm.games] == [1800.0, None]
    assert JoinMap.model_validate_json(jm.model_dump_json()) == jm


def test_map_v3_video_end_stops_before_the_next_card():
    plan = StoryPlan(
        chapters=[_ch("a", 60, 160), _ch("b", 300, 330).model_copy(update={"play_id": "p01"})],
        total_s=0.0,
        mic_stream=None,
        audio="mixed",
        cards=True,
    )
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1"],
        labels=["X"],
        plans=[plan],
        offsets_s=[-10.0],
        story_durations_s=[135.0],
        card_s=0.0,
        story_card_s=2.5,
        story_jsons=[Path("a/story.json")],
        digest_jsons=[None],
        hook=JoinHook(),
    )
    _assert_v3_chapters(jm, [plan], 2.5)
    a, b = jm.games[0].chapters
    assert (a.video_start_s, a.video_end_s, b.video_start_s) == (2.5, 102.5, 105.0)
    assert b.id == "r1:p01" and b.video_end_s == 135.0
    assert jm.games[0].rec_duration_s is None


def test_map_v3_chapter_carries_split_from():
    piece = Chapter(title="x", start_s=310.0, end_s=330.0, kind="fight", split_from="r1:p01")
    assert Chapter.model_validate_json(piece.model_dump_json()).split_from == "r1:p01"
    assert _ch("y", 0, 10).split_from is None
    plan = _plan(_ch("a", 60, 160), piece)
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1"],
        labels=["X"],
        plans=[plan],
        offsets_s=[0.0],
        story_durations_s=[120.0],
        card_s=0.0,
        story_card_s=0.0,
        story_jsons=[Path("a/story.json")],
        digest_jsons=[None],
        hook=JoinHook(),
    )
    a, b = jm.games[0].chapters
    assert (a.split_from, b.split_from) == (None, "r1:p01")
    assert b.id == "r1:fight@310.0"


def test_v2_maps_without_the_v3_fields_still_parse():
    raw = _map(hook=JoinHook(picks=[_pick()]), rec_durations_s=[1800.0, 1500.0]).model_dump()
    raw["schema_version"] = 2
    for g in raw["games"]:
        g.pop("rec_duration_s")
        for c in g["chapters"]:
            for k in ("id", "rec_start_s", "rec_end_s", "video_end_s", "split_from"):
                c.pop(k)
    old = JoinMap.model_validate(raw)
    assert old.schema_version == 2 and old.games[0].rec_duration_s is None
    c = old.games[0].chapters[0]
    assert (c.id, c.rec_start_s, c.rec_end_s, c.video_end_s, c.split_from) == (None,) * 5


def test_ending_card_sits_between_the_last_game_and_the_outro():
    p1 = _plan(_ch("The opening", 60, 160))
    p2 = _plan(_ch("The opening", 20, 120))
    jm = build_join_map(
        video=Path("j.mp4"),
        title="t",
        rounds=["r1", "r2"],
        labels=["A", "B"],
        plans=[p1, p2],
        offsets_s=[0.0, 0.0],
        story_durations_s=[100.0, 100.0],
        card_s=0.0,
        story_card_s=2.5,
        story_jsons=[Path("a"), Path("b")],
        digest_jsons=[None, None],
        transition_s=0.5,
        lead_s=19.0,
        outro=(12.0, Path("outro.mp4")),
        ending=(4.2, Path("ladder.mp4")),
    )
    assert jm.games[1].video_end_s == 218.5
    assert [i.kind for i in jm.inserts] == ["hook", "ending", "outro"]
    _, ending, outro = jm.inserts
    assert (ending.at_s, ending.dur_s, ending.asset) == (218.0, 4.2, "ladder.mp4")
    assert outro.at_s == 221.7  # swiped in 0.5 s before the card ends
    assert (jm.ending_s, jm.duration_s) == (4.2, 233.7)
