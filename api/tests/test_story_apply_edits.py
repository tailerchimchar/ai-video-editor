"""`story-join --apply-edits`: hook edits -> managed extends -> re-render -> join."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_video_editor.config import settings
from ai_video_editor.league.riot_timeline import RiotTimeline, TimelineEvent
from ai_video_editor.story import apply_edits as ae
from ai_video_editor.story.hook_edits import (
    EditChapter,
    EditHook,
    EditPick,
    HookEdits,
    base_digest,
    edits_path,
    load_edits,
    save_edits,
)
from ai_video_editor.story.join import _load_plan
from ai_video_editor.story.join_map import (
    JoinChapter,
    JoinGame,
    JoinHook,
    JoinHookPick,
    JoinMap,
    JoinOptions,
    chapter_id,
)
from ai_video_editor.story.planner import Chapter, StoryPlan
from ai_video_editor.story.render import StoryRenderError
from ai_video_editor.story.requests import (
    Cut,
    Drop,
    Extend,
    StoryRequests,
    apply_requests,
    load_requests,
    save_requests,
)

R1 = "2026-11-23_2056_zeri_8-7-12"
R2 = "2026-11-24_1010_jhin_3-1-9"
STEM = "joined_x"
OFF = 10.0


def _plan(asset: str) -> StoryPlan:
    return StoryPlan(
        asset_id=asset,
        chapters=[
            # play-mode base window: 111..125 (kills 116/123, tail 2 s, max 14 s)
            Chapter(
                title="a",
                start_s=100.0,
                end_s=130.0,
                kind="fight",
                play_id="p1",
                kill_times_s=[116.0, 123.0],
            ),
            Chapter(title="b", start_s=200.0, end_s=230.0, kind="fight", play_id="p2"),
        ],
        total_s=60.0,
        mic_stream=None,
        audio="mic_over_game",
    )


def _hook_pick(pid: str, rnd: str, at: float) -> JoinHookPick:
    return JoinHookPick(
        id=pid,
        chapter_id=f"{rnd}:p1",
        round=rnd,
        chapter_index=0,
        rec_start_s=111.0,
        rec_end_s=125.0,
        offset_s=OFF,
        at_s=at,
        video_start_s=at,
        video_end_s=at + 15,
        chapter_rec_start_s=100.0,
        chapter_rec_end_s=130.0,
        text="wow" if pid == "A" else "",
    )


def _game(rnd: str) -> JoinGame:
    return JoinGame(
        round=rnd,
        label=rnd,
        video_start_s=0,
        story_start_s=0,
        video_end_s=60,
        story_json="",
        digest_json=None,
        offset_s=OFF,
        chapters=[
            JoinChapter(
                title="a",
                kind="fight",
                video_start_s=0,
                game_start_s=90.0,
                game_end_s=120.0,
                kills=1,
                deaths=0,
                play_id="p1",
                hook_rec_start_s=111.0,
                hook_rec_end_s=125.0,
            ),
            JoinChapter(
                title="b",
                kind="fight",
                video_start_s=30,
                game_start_s=190.0,
                game_end_s=220.0,
                kills=0,
                deaths=1,
                play_id="p2",
            ),
        ],
    )


def _map(root: Path) -> JoinMap:
    return JoinMap.model_validate_json(
        (root / "story" / f"{STEM}.join.json").read_text(encoding="utf-8")
    )


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    monkeypatch.setattr(settings, "workspace_dir", root)
    story = root / "story"
    for r, a in ((R1, "a1"), (R2, "a2")):
        (story / r).mkdir(parents=True)
        (story / r / "story.json").write_text(_plan(a).model_dump_json(), encoding="utf-8")
        (story / r / "story.mp4").write_bytes(b"x")  # rendered on this machine already
    hook = JoinHook(
        mode="play", title="T", picks=[_hook_pick("A", R1, 0.0), _hook_pick("B", R2, 20.0)]
    )
    jm = JoinMap(
        schema_version=2,
        video=str(story / f"{STEM}.mp4"),
        title="Series",
        duration_s=100,
        games=[_game(R1), _game(R2)],
        hook=hook,
        options=JoinOptions(subscribe_after=2, outro=True, music_start_s=3.0),
    )
    (story / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")
    return root


def _edits(root: Path, picks: list[EditPick], digest: str | None = None) -> HookEdits:
    e = HookEdits(
        video=STEM,
        base_digest=digest or base_digest(_map(root).hook, _map(root)),
        hook=EditHook(picks=picks, mode="play", title="T"),
    )
    save_edits(e)
    return e


class Rec:
    def __init__(self):
        self.renders: list[dict] = []
        self.joins: list[tuple] = []
        self.said: list[str] = []

    def render(self, **kw):
        self.renders.append(kw)

    def join(self, rounds, out, **kw):
        self.joins.append((rounds, out, kw))
        return Path(out)

    def run(self, **kw):
        return ae.apply_edits(STEM, say=self.said.append, render=self.render, join=self.join, **kw)


def test_apply_edits_refuses_stale_digest(ws):
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")], digest="sha256:old")
    r = Rec()
    with pytest.raises(StoryRenderError) as e:
        r.run()
    assert "sha256:old" in str(e.value)
    assert base_digest(_map(ws).hook, _map(ws)) in str(e.value)
    assert r.joins == []
    r.run(force=True)
    assert len(r.joins) == 1


def test_apply_edits_needs_a_file_and_a_v2_map(ws):
    with pytest.raises(StoryRenderError, match="no edits file"):
        Rec().run()
    (ws / "story" / f"{STEM}.join.json").unlink()
    with pytest.raises(StoryRenderError):
        Rec().run()


def test_apply_edits_reorders_and_passes_offsets(ws):
    _edits(
        ws,
        [
            EditPick(id="A", chapter_id=f"{R1}:p1", at_s=30.0, end_s=2.0),
            EditPick(id="B", chapter_id=f"{R2}:p1", at_s=0.0),
        ],
    )
    r = Rec()
    out = r.run()
    [(rounds, o, kw)] = r.joins
    assert rounds == [R1, R2] and out == o
    first, second = kw["hook"]
    assert (first.game, first.chapter, first.id) == (2, 1, "B")
    assert (second.game, second.chapter, second.id, second.text) == (1, 1, "A", "wow")
    assert second.end_s == 2.0 and second.mode == "play"
    assert kw["subscribe_after"] == 2 and kw["outro"] is True
    assert kw["music_start_s"] == 3.0 and kw["title"] == "Series" and kw["hook_title"] == "T"
    assert kw["sfx"] == "baked"
    assert r.renders == []  # 125 + 2 is inside the chapter (130)


def test_apply_edits_extends_the_chapter_once_and_renders_that_round(ws):
    _edits(
        ws,
        [
            EditPick(id="A", chapter_id=f"{R1}:p1", at_s=0.0, start_s=15.0, end_s=10.0),
            EditPick(id="B", chapter_id=f"{R2}:p1", at_s=40.0),
        ],
    )
    r = Rec()
    r.run()
    [ext] = load_requests(ws / "story" / R1).requests
    assert isinstance(ext, Extend) and ext.source == "clip_edit"
    assert ext.before_s == 4.0 and ext.after_s == 5.0  # 96..135 vs 100..130
    assert ext.at == 105.0  # game clock of the midpoint (115 - 10)
    assert r.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]
    assert load_requests(ws / "story" / R2).requests == []
    plan = _plan("a1")  # the re-render grew the chapter
    plan.chapters[0] = plan.chapters[0].model_copy(update={"start_s": 96.0, "end_s": 135.0})
    (ws / "story" / R1 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")
    # a second run replaces the managed request, never stacks a second one
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", start_s=16.0, end_s=10.0)])
    r2 = Rec()
    r2.run()
    [ext2] = load_requests(ws / "story" / R1).requests
    assert ext2.before_s == 5.0 and ext2.after_s == 5.0
    assert r2.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]


def test_apply_edits_keeps_other_requests_and_drops_stale_managed_ones(ws):
    d = ws / "story" / R1
    save_requests(
        d,
        StoryRequests(
            requests=[Drop(at=500), Extend(at=105, before_s=5, after_s=5, source="clip_edit")]
        ),
    )
    # the stored plan already has the extension, as a re-rendered story would
    plan = _plan("a1")
    plan.chapters[0] = plan.chapters[0].model_copy(update={"start_s": 95.0, "end_s": 135.0})
    (d / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")])  # back to the base window
    r = Rec()
    r.run()
    assert [type(x).__name__ for x in load_requests(d).requests] == ["Drop"]
    assert r.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]


def test_apply_edits_skips_unknown_chapters_and_says_so(ws):
    _edits(
        ws,
        [
            EditPick(id="A", chapter_id=f"{R1}:p1"),
            EditPick(id="Z", chapter_id=f"{R1}:gone", at_s=20.0),
        ],
    )
    r = Rec()
    r.run()
    assert any(f"skipped {R1}:gone" in s for s in r.said)
    [(_, _, kw)] = r.joins
    assert [p.id for p in kw["hook"]] == ["A"]


def test_apply_edits_deletes_the_file_after_the_join(ws):
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")])
    r = Rec()
    r.run()
    assert load_edits(STEM) is None and not edits_path(STEM).exists()

    def boom(*a, **k):
        raise StoryRenderError("ffmpeg died")

    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")])
    with pytest.raises(StoryRenderError):
        ae.apply_edits(STEM, say=lambda s: None, render=r.render, join=boom)
    assert load_edits(STEM) is not None  # kept for a retry


def test_apply_edits_passes_both_pieces_of_a_split_chapter(ws):
    _edits(
        ws,
        [
            EditPick(id="A", chapter_id=f"{R1}:p1", at_s=0.0, start_s=2.0, end_s=-9.0),
            EditPick(id="A2", chapter_id=f"{R1}:p1", at_s=20.0, start_s=-8.0, end_s=3.0),
        ],
    )
    r = Rec()
    r.run()
    [(_, _, kw)] = r.joins
    a, b = kw["hook"]
    assert (a.game, a.chapter, a.start_s, a.end_s, a.id) == (1, 1, 2.0, -9.0, "A")
    assert (b.game, b.chapter, b.start_s, b.end_s, b.id) == (1, 1, -8.0, 3.0, "A2")
    assert r.renders == []


def test_apply_edits_resolves_an_extended_non_play_chapter(ws):
    mp = ws / "story" / f"{STEM}.join.json"
    jm = _map(ws)
    ch = jm.games[0].chapters[0]
    ch.play_id, ch.kind = None, "opening"
    jm.hook.picks[0].chapter_id = f"{R1}:opening@100.0"
    mp.write_text(jm.model_dump_json(), encoding="utf-8")
    plan = _plan("a1")  # as a previous apply left it: extended, so id and start moved
    plan.chapters[0] = plan.chapters[0].model_copy(
        update={"play_id": None, "kind": "opening", "start_s": 95.0, "end_s": 135.0}
    )
    (ws / "story" / R1 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:opening@100.0", start_s=15.0, end_s=10.0)])
    r = Rec()
    r.run()
    assert not any("skipped" in s for s in r.said)
    [(_, _, kw)] = r.joins
    assert [(p.game, p.chapter) for p in kw["hook"]] == [(1, 1)]


def test_apply_edits_re_resolves_after_the_re_render_shifts_chapters(ws):
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", start_s=15.0, end_s=10.0)])
    r = Rec()

    def render(**kw):
        r.renders.append(kw)
        plan = _plan("a1")
        front = Chapter(title="new", start_s=20.0, end_s=40.0, kind="fight", play_id="p0")
        plan.chapters = [
            front,
            plan.chapters[0].model_copy(update={"start_s": 95.0, "end_s": 135.0}),
            *plan.chapters[1:],
        ]
        (ws / "story" / R1 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")

    ae.apply_edits(STEM, say=r.said.append, render=render, join=r.join)
    assert len(r.renders) == 1
    [(_, _, kw)] = r.joins
    assert [(p.game, p.chapter) for p in kw["hook"]] == [(1, 2)]


def _drift_ws(ws: Path) -> None:
    """Play mode, chapter 100..140, kills 103/110: base window 100..112."""
    plan = _plan("a1")
    plan.chapters[0] = plan.chapters[0].model_copy(
        update={"end_s": 140.0, "kill_times_s": [103.0, 110.0]}
    )
    (ws / "story" / R1 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")
    jm = _map(ws)
    jm.hook.picks = [
        jm.hook.picks[0].model_copy(
            update={"rec_start_s": 100.0, "rec_end_s": 112.0, "chapter_rec_end_s": 140.0}
        )
    ]
    (ws / "story" / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")


def _grow_render(ws: Path, r: Rec):
    """A render fake that does what story-render does: re-plan with the
    managed extend applied, so the chapter grows by the request."""

    def render(**kw):
        r.renders.append(kw)
        [ext] = [x for x in load_requests(ws / "story" / R1).requests if isinstance(x, Extend)]
        path = ws / "story" / R1 / "story.json"
        plan = StoryPlan.model_validate_json(path.read_text(encoding="utf-8"))
        c = plan.chapters[0]
        plan.chapters[0] = c.model_copy(
            update={"start_s": 100.0 - ext.before_s, "end_s": 140.0 + ext.after_s}
        )
        path.write_text(plan.model_dump_json(), encoding="utf-8")

    return render


def test_apply_edits_rebases_offsets_on_the_extended_base_window(ws):
    from ai_video_editor.story.join import hook_clips

    _drift_ws(ws)
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", start_s=3.0)])  # wanted 97..112
    r = Rec()
    ae.apply_edits(STEM, say=r.said.append, render=_grow_render(ws, r), join=r.join)
    [ext] = load_requests(ws / "story" / R1).requests
    assert ext.before_s == 3.0 and ext.after_s == 0.0
    [(rounds, _, kw)] = r.joins
    [pick] = kw["hook"]
    # the extended chapter (97..140) has base 98..112, so 1 s earlier = 97
    assert (pick.start_s, pick.end_s) == (1.0, 0.0)
    [clip] = hook_clips(rounds, kw["hook"])
    assert (clip.rec_start_s, clip.rec_end_s) == (97.0, 112.0)

    # the map the join writes: base 98..112 with the folded offsets
    jm = _map(ws)
    jm.hook.picks[0] = jm.hook.picks[0].model_copy(
        update={"rec_start_s": 98.0, "start_s": 1.0, "chapter_rec_start_s": 97.0}
    )
    (ws / "story" / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")
    # a second cycle with unchanged offsets: no further extend, no re-render
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", start_s=1.0)])
    r2 = Rec()
    ae.apply_edits(STEM, say=r2.said.append, render=_grow_render(ws, r2), join=r2.join)
    assert r2.renders == []
    [ext2] = load_requests(ws / "story" / R1).requests
    assert ext2.before_s == 3.0
    [(_, _, kw2)] = r2.joins
    assert (kw2["hook"][0].start_s, kw2["hook"][0].end_s) == (1.0, 0.0)


def test_apply_edits_rebases_an_end_extension_clamped_to_the_footage(ws):
    _drift_ws(ws)
    # 112 + 30 runs past the neighbour-free chapter end: extend to 142
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", end_s=30.0)])
    r = Rec()
    ae.apply_edits(STEM, say=r.said.append, render=_grow_render(ws, r), join=r.join)
    [(_, _, kw)] = r.joins
    [pick] = kw["hook"]
    # new base on 100..142: end = min(142, 110+2) = 112 -> wanted 142, offset 30
    assert pick.end_s == 30.0


def test_apply_edits_re_renders_with_plays_when_the_plan_has_play_ids(ws):
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", start_s=15.0)])
    r = Rec()
    r.run()
    assert r.renders and r.renders[0]["plays"] is True


def test_apply_edits_re_renders_without_plays_for_beat_stories(ws):
    plan = _plan("a1")
    plan.chapters = [c.model_copy(update={"play_id": None}) for c in plan.chapters]
    (ws / "story" / R1 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")
    jm = _map(ws)
    jm.hook.picks[0].chapter_id = f"{R1}:fight@90.0"
    (ws / "story" / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:fight@90.0", start_s=15.0)])
    r = Rec()
    r.run()
    assert r.renders and r.renders[0]["plays"] is None


def test_apply_edits_refuses_when_no_pick_resolves(ws):
    _edits(
        ws,
        [
            EditPick(id="Y", chapter_id=f"{R1}:gone"),
            EditPick(id="Z", chapter_id=f"{R2}:gone", at_s=20.0),
        ],
    )
    r = Rec()
    with pytest.raises(StoryRenderError, match="none of the 2 hook picks could be resolved"):
        r.run()
    assert r.joins == []
    assert load_edits(STEM) is not None


def test_apply_renders_missing_rounds_first(ws):
    for rnd in (R1, R2):
        (ws / "story" / rnd / "story.mp4").unlink()
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1"), EditPick(id="B", chapter_id=f"{R2}:p1")])
    r = Rec()
    r.run()
    assert r.renders == [
        {"asset_id": "a1", "round": R1, "plays": True, "sfx": True},
        {"asset_id": "a2", "round": R2, "plays": True, "sfx": True},
    ]
    assert f"rendering {R1} (no story.mp4 on this machine)" in r.said
    assert f"rendering {R2} (no story.mp4 on this machine)" in r.said
    assert len(r.joins) == 1


def test_apply_skips_render_when_story_mp4_exists(ws):
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")])
    r = Rec()
    r.run()
    assert r.renders == []
    assert not any("no story.mp4" in s for s in r.said)


def test_apply_renders_a_missing_extended_round_once(ws):
    for rnd in (R1, R2):
        (ws / "story" / rnd / "story.mp4").unlink()
    _edits(
        ws,
        [
            EditPick(id="A", chapter_id=f"{R1}:p1", at_s=0.0, start_s=15.0, end_s=10.0),
            EditPick(id="B", chapter_id=f"{R2}:p1", at_s=40.0),
        ],
    )
    r = Rec()
    r.run()
    assert [c["round"] for c in r.renders] == [R2, R1]  # R2 pre-render, R1 extend
    assert [s for s in r.said if "no story.mp4" in s] == [
        f"rendering {R2} (no story.mp4 on this machine)"
    ]


def test_apply_pre_render_reloads_the_plan(ws):
    for rnd in (R1, R2):
        (ws / "story" / rnd / "story.mp4").unlink()
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1"), EditPick(id="B", chapter_id=f"{R2}:p1")])
    r = Rec()

    def render(**kw):
        r.renders.append(kw)
        if kw["round"] == R2:  # the render shifts the chapters, as a real one can
            plan = _plan("a2")
            front = Chapter(title="new", start_s=20.0, end_s=40.0, kind="fight", play_id="p0")
            plan.chapters = [front, *plan.chapters]
            (ws / "story" / R2 / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")

    ae.apply_edits(STEM, say=r.said.append, render=render, join=r.join)
    [(_, _, kw)] = r.joins
    assert [(p.game, p.chapter, p.id) for p in kw["hook"]] == [(1, 1, "A"), (2, 2, "B")]


def test_apply_renders_a_round_with_a_stale_marker_and_removes_it(ws):
    marker = ws / "story" / R1 / "story.stale"
    marker.write_text("2026-11-28T00:00:00Z", encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1"), EditPick(id="B", chapter_id=f"{R2}:p1")])
    r = Rec()
    r.run()
    assert [c["round"] for c in r.renders] == [R1]
    assert f"rendering {R1} (plan changed since the last render on this machine)" in r.said
    assert not marker.exists()


def test_apply_removes_the_stale_marker_of_an_extended_round(ws):
    marker = ws / "story" / R1 / "story.stale"
    marker.write_text("t", encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1", at_s=0.0, start_s=15.0, end_s=10.0)])
    r = Rec()
    r.run()
    assert not marker.exists()
    assert [c["round"] for c in r.renders] == [R1]


# ---- phase 2: body chapter edits (v3 map) -> managed Cut requests ----------

RAW = {R1: _plan("a1"), R2: _plan("a2")}  # what the planner makes before requests


def _tl() -> RiotTimeline:
    evs = [TimelineEvent("kill", t - OFF, t, [], {}) for t in (116.0, 123.0)]
    return RiotTimeline("NA1_1", "high", OFF, None, evs, [])


def _v3_game(rnd: str, plan: StoryPlan) -> JoinGame:
    g = _game(rnd)
    g.rec_duration_s = 1000.0
    g.chapters = [
        JoinChapter(
            title=c.title,
            kind=c.kind,
            video_start_s=0,
            game_start_s=round(c.start_s - OFF, 1),
            game_end_s=round(c.end_s - OFF, 1),
            kills=len(c.kill_times_s),
            deaths=len(c.death_times_s),
            kill_times_s=[round(t - OFF, 1) for t in c.kill_times_s],
            play_id=c.play_id,
            id=chapter_id(rnd, c),
            rec_start_s=c.start_s,
            rec_end_s=c.end_s,
            split_from=c.split_from,
        )
        for c in plan.chapters
    ]
    return g


def _rejoin(root: Path) -> None:
    """What a re-join writes: a v3 map of the current plans (offsets folded)."""
    jm = _map(root)
    jm.schema_version = 3
    jm.games = [_v3_game(g.round, _load_plan(g.round)) for g in jm.games]
    (root / "story" / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")


@pytest.fixture
def ws3(ws):
    _rejoin(ws)
    return ws


def _cedits(root: Path, chapters: dict, picks: list[EditPick] | None = None) -> HookEdits:
    e = HookEdits(
        video=STEM,
        base_digest=base_digest(_map(root).hook, _map(root)),
        hook=EditHook(
            picks=picks if picks is not None else [EditPick(id="A", chapter_id=f"{R1}:p1")],
            mode="play",
            title="T",
        ),
        chapters=chapters,
    )
    save_edits(e)
    return e


def _real_render(root: Path, r: Rec):
    """A render fake that does what story-render does: the raw plan with the
    round's requests applied."""

    def render(**kw):
        r.renders.append(kw)
        rnd = kw["round"]
        plan, _ = apply_requests(RAW[rnd], load_requests(root / "story" / rnd), _tl())
        (root / "story" / rnd / "story.json").write_text(plan.model_dump_json(), encoding="utf-8")

    return render


def _run(root: Path, r: Rec):
    return ae.apply_edits(STEM, say=r.said.append, render=_real_render(root, r), join=r.join)


SPLIT_P2 = {
    R1: [
        EditChapter(id=f"{R1}:p2", end_s=-15.0),
        EditChapter(id="abcd1234", split_from=f"{R1}:p2", rec_split_s=215.0),
    ]
}


def test_apply_writes_one_cut_per_changed_chapter_and_renders_once(ws3):
    _cedits(ws3, SPLIT_P2)
    r = Rec()
    _run(ws3, r)
    [cut] = load_requests(ws3 / "story" / R1).requests
    assert isinstance(cut, Cut) and cut.source == "clip_edit"
    assert cut.at == 205.0  # game clock of p2's midpoint (215 - 10)
    assert cut.windows == [(190.0, 205.0), (205.0, 220.0)]
    assert cut.split_from == f"{R1}:p2"
    assert load_requests(ws3 / "story" / R2).requests == []
    assert r.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]
    plan = _load_plan(R1)
    assert [(c.title, c.start_s, c.end_s, c.play_id) for c in plan.chapters[1:]] == [
        ("b", 200.0, 215.0, "p2"),
        ("b · 2", 215.0, 230.0, None),
    ]
    assert not edits_path(STEM).exists()
    [(_, _, kw)] = r.joins
    assert [(p.game, p.chapter, p.id) for p in kw["hook"]] == [(1, 1, "A")]


def test_apply_replaces_the_cut_on_the_next_run(ws3):
    _cedits(ws3, SPLIT_P2)
    _run(ws3, Rec())
    _rejoin(ws3)
    # on the re-joined map the left piece is "R1:p2" (200..215): drop it
    _cedits(ws3, {R1: [EditChapter(id=f"{R1}:p2", dropped=True)]})
    r = Rec()
    _run(ws3, r)
    [cut] = load_requests(ws3 / "story" / R1).requests
    assert cut.at == 205.0 and cut.windows == [(205.0, 220.0)]  # composed, never stacked
    assert r.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]
    assert [(c.start_s, c.end_s) for c in _load_plan(R1).chapters] == [
        (100.0, 130.0),
        (215.0, 230.0),
    ]


def test_apply_twice_writes_nothing_and_renders_nothing(ws3, monkeypatch):
    _cedits(ws3, SPLIT_P2)
    _run(ws3, Rec())
    _rejoin(ws3)
    saved: list = []
    real = ae.save_requests
    monkeypatch.setattr(ae, "save_requests", lambda d, q: saved.append(d) or real(d, q))
    # the same edits, re-folded: nothing differs from the map (a no-op entry included)
    _cedits(ws3, {R1: [EditChapter(id=f"{R1}:p2")]})
    r = Rec()
    _run(ws3, r)
    assert saved == [] and r.renders == []
    assert len(r.joins) == 1


def test_apply_refuses_a_dropped_chapter_the_hook_uses_before_any_render(ws3):
    _cedits(ws3, {R1: [EditChapter(id=f"{R1}:p1", dropped=True)]})
    r = Rec()
    with pytest.raises(StoryRenderError, match="remove it from the hook first"):
        _run(ws3, r)
    assert r.renders == [] and r.joins == []
    assert load_requests(ws3 / "story" / R1).requests == []
    assert load_edits(STEM) is not None


def test_apply_refuses_an_unknown_round(ws3):
    _cedits(ws3, {"2026-01-01_0000_nobody_0-0-0": [EditChapter(id="x:p1", dropped=True)]})
    r = Rec()
    with pytest.raises(StoryRenderError, match="2026-01-01_0000_nobody_0-0-0"):
        _run(ws3, r)
    assert r.renders == []


def test_apply_refuses_chapter_edits_on_a_v2_map(ws):
    _cedits(ws, SPLIT_P2)
    with pytest.raises(StoryRenderError, match="re-join on master to edit chapters"):
        _run(ws, Rec())


def test_apply_hook_pick_follows_the_piece_that_holds_its_start(ws3):
    # split p1 at 108: the pick (111..125) is in the right piece
    _cedits(
        ws3,
        {
            R1: [
                EditChapter(id=f"{R1}:p1", end_s=-22.0),
                EditChapter(id="right001", split_from=f"{R1}:p1", rec_split_s=108.0),
            ]
        },
    )
    r = Rec()
    _run(ws3, r)
    [cut] = load_requests(ws3 / "story" / R1).requests
    assert cut.windows == [(90.0, 98.0), (98.0, 120.0)]
    [(_, _, kw)] = r.joins
    [pick] = kw["hook"]
    assert (pick.game, pick.chapter, pick.id) == (1, 2, "A")


def test_apply_widens_the_cut_piece_for_a_hook_extend(ws3):
    _cedits(
        ws3,
        {
            R1: [
                EditChapter(id=f"{R1}:p1", end_s=-22.0),
                EditChapter(id="right001", split_from=f"{R1}:p1", rec_split_s=108.0),
            ]
        },
        picks=[EditPick(id="A", chapter_id=f"{R1}:p1", end_s=10.0)],  # 111..135
    )
    r = Rec()
    _run(ws3, r)
    reqs = load_requests(ws3 / "story" / R1).requests
    assert [type(x).__name__ for x in reqs] == ["Cut"]  # no Extend: the cut covers it
    assert reqs[0].windows == [(90.0, 98.0), (98.0, 125.0)]
    assert r.renders == [{"asset_id": "a1", "round": R1, "plays": True, "sfx": True}]


def test_apply_hook_extend_and_chapter_cut_in_one_round(ws3):
    _cedits(ws3, SPLIT_P2, picks=[EditPick(id="A", chapter_id=f"{R1}:p1", start_s=15.0)])
    r = Rec()
    _run(ws3, r)
    kinds = sorted(type(x).__name__ for x in load_requests(ws3 / "story" / R1).requests)
    assert kinds == ["Cut", "Extend"]
    assert [c["round"] for c in r.renders] == [R1]


def test_apply_edits_keeps_the_intro_and_ignores_hook_clips(ws):
    intro = ws / "assets" / "hook" / "hook_v2.mp4"
    intro.parent.mkdir(parents=True)
    intro.write_bytes(b"x")
    mp = ws / "story" / f"{STEM}.join.json"
    jm = _map(ws)
    jm.hook = JoinHook(mode="play")
    jm.options = jm.options.model_copy(update={"intro": "assets/hook/hook_v2.mp4"})
    mp.write_text(jm.model_dump_json(), encoding="utf-8")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1")])
    r = Rec()
    r.run(force=True)
    [(_, _, kw)] = r.joins
    assert kw["intro"] == intro and kw["hook"] == []
    assert any("opens on hook_v2.mp4" in s for s in r.said)


def test_apply_edits_refuses_a_missing_intro(ws):
    mp = ws / "story" / f"{STEM}.join.json"
    jm = _map(ws)
    jm.hook = JoinHook(mode="play")
    jm.options = jm.options.model_copy(update={"intro": "assets/hook/gone.mp4"})
    mp.write_text(jm.model_dump_json(), encoding="utf-8")
    _edits(ws, [])
    with pytest.raises(StoryRenderError, match="intro video missing on this machine"):
        Rec().run(force=True)


def _set_map_sfx(root: Path, sfx: str) -> None:
    jm = _map(root)
    jm.options.sfx = sfx
    (root / "story" / f"{STEM}.join.json").write_text(jm.model_dump_json(), encoding="utf-8")


def test_rerenders_rounds_whose_sfx_disagrees(ws):
    _set_map_sfx(ws, "narration")
    _edits(ws, [EditPick(id="A", chapter_id=f"{R1}:p1"), EditPick(id="B", chapter_id=f"{R2}:p1")])
    r = Rec()
    r.run()
    assert sorted(x["round"] for x in r.renders) == sorted([R1, R2])
    assert all(x["sfx"] is False for x in r.renders)
    [(_, _, kw)] = r.joins
    assert kw["sfx"] == "narration"
    assert any("without the baked sounds" in m for m in r.said)


def test_sfx_flag_without_edits_file_uses_fresh_edits(ws):
    r = Rec()
    r.run(sfx="narration")
    assert sorted(x["round"] for x in r.renders) == sorted([R1, R2])
    [(rounds, _, kw)] = r.joins
    assert rounds == [R1, R2] and kw["sfx"] == "narration"
    assert [p.id for p in kw["hook"]] == ["A", "B"]  # the map's own picks, unchanged
    assert load_edits(STEM) is None
