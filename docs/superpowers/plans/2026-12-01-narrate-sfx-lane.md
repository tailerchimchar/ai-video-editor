# Narrate page: take split key, region mute, editable SFX lane — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** S splits a selected take; a selected game-audio region gets a panel with mute; the SFX row becomes a lane the narration session owns (select, delete, copy, paste, drag, mute, volume, preview, export), seeded from the render.

**Architecture:** A join option `sfx: baked|narration` decides who owns the sounds. In narration mode the story renders without `_with_sfx`, the join without the whoosh, and `narration/sfx_service.py` seeds `SfxCue`s into the session from the join map + story plans (unseen event keys only). `narration/mix.py` mixes the cues into the game bus after the region levels and before the duck; `useMixPreview` does the same in Web Audio. The lane, the inspector and the clipboard live in the web page like the regions do, with the cues as a fourth part of the one undo history.

**Tech Stack:** FastAPI + pydantic v2 + ffmpeg filter graphs (api/, `uv run pytest`), React 18 + TypeScript + vitest + Web Audio (web/, bun), FastMCP (mcp/).

**Spec:** `docs/specs/spec-narrate-sfx-lane.md`

## Global Constraints

- Branch `feat/narrate-sfx-lane` off `master`; never commit to master; docs in the same commit as the code they describe.
- Never read `api/.env`.
- Old `session.json`, `story.json` and `.join.json` files must load unchanged: every new field has a default.
- Default volumes: kill 0.8, death 0.9, whoosh 1.0. `SWIPE_S = 0.5` (whoosh peak at piece start + 0.25).
- SFX join the game bus **after** region levels, **before** the sidechain duck. Without cues the export graph is unchanged.
- The Delete key never removes a take. Export still needs at least one unmuted take.
- `MIN_TAKE_S = 0.3`; `MIN_REGION_S = 0.2`.
- Lint/tests: `cd api && uv run ruff check . && uv run ruff format --check . && uv run pytest -q`; `cd mcp && uv run pytest -q`; `cd web && ./node_modules/.bin/tsc -b && ./node_modules/.bin/vitest run`.

## Review Focus

1. A re-join where a kill the owner deleted is still there must not bring the cue back (`sfx_seen` keeps the key) — Task 4 `test_seed_skips_seen_keys`.
2. A cue whose chapter was dropped must not vanish silently: it stays at its second and `sfx_over_removed` lists it — Task 4 `test_relock_keeps_over_removed_cue`.
3. A whoosh cue must land at `piece start + 0.25` with a fixed intro (game 1 starts at `intro_s`) — Task 4 `test_seed_whoosh_after_fixed_intro`.
4. A cue inside a muted region must still be heard, and a muted cue never reaches ffmpeg — Task 5 `test_sfx_after_region_levels` / `test_muted_cue_skipped`.
5. Pasting at a playhead past the video's end, or dragging a cue before 0, must clamp — Task 7 `sfxEdits.test.ts` `clamps to the video`.

---

### Task 1: S splits the selected take (web)

**Files:**
- Modify: `web/src/lib/takeEdits.ts` (add `canSplitAt`)
- Modify: `web/src/components/narration/TakeInspector.tsx`
- Modify: `web/src/pages/NarrationPage.tsx:494-510` (pass `onDeselect`)
- Test: `web/src/lib/__tests__/takeEdits.test.ts`

**Interfaces:**
- Produces: `canSplitAt(t: Take, atS: number): boolean` — true when `atS` is at least `MIN_TAKE_S` inside both effective ends.
- `TakeInspector` gains prop `onDeselect: () => void`.

- [ ] **Step 1: Write the failing test** in `takeEdits.test.ts`

```ts
describe("canSplitAt", () => {
  const t = take({ start_s: 14, duration_s: 10, offset_s: 0 }); // use the file's existing take factory
  it("needs 0.3 s on both sides", () => {
    expect(canSplitAt(t, 14.2)).toBe(false);
    expect(canSplitAt(t, 14.3)).toBe(true);
    expect(canSplitAt(t, 23.7)).toBe(true);
    expect(canSplitAt(t, 23.8)).toBe(false);
  });
  it("follows the nudge", () => {
    expect(canSplitAt({ ...t, offset_s: 1 }, 14.5)).toBe(false);
  });
});
```

- [ ] **Step 2: Run** `cd web && ./node_modules/.bin/vitest run src/lib/__tests__/takeEdits.test.ts` — FAIL: `canSplitAt` is not exported.

- [ ] **Step 3: Implement** `canSplitAt` in `takeEdits.ts` (uses `effectiveStart/End` and `MIN_TAKE_S`). In `TakeInspector`: replace the inline `canSplit` with `canSplitAt(take, playheadS)`; add a `useEffect` keydown listener (latest props through a ref, like `GameAudioLane`) using `blocksBrowser` + `editKeyOf(e, false)`: `"split"` → `e.preventDefault(); if (canSplit && !busy) onSplit(playheadS)`; `"escape"` → `onDeselect()`; `"delete"` ignored. Tooltip text: `"move the playhead inside the take (0.3 s from either end)"`. In the page pass `onDeselect={() => setSelectedTakeId(null)}`.

- [ ] **Step 4: Run** the test file and `./node_modules/.bin/tsc -b` — PASS, clean.

- [ ] **Step 5: Commit** `feat(narration): S / Ctrl+S splits the selected take at the playhead`

---

### Task 2: Region `muted` flag (API) and the region panel (web)

**Files:**
- Modify: `api/src/ai_video_editor/narration/models.py` (`GameAudioRegion.muted: bool = False`)
- Modify: `api/src/ai_video_editor/narration/mix.py:99-103`
- Test: `api/tests/test_narration_mix.py`
- Modify: `web/src/types/narration.ts` (`muted?: boolean` on `GameAudioRegion` → make it required `muted: boolean`, default false where regions are created)
- Modify: `web/src/lib/mixSchedule.ts` (`regionLevelAt`), `web/src/lib/regions.ts` (`splitRegion` keeps `muted`; new `toggleMute`)
- Modify: `web/src/components/narration/timeline/GameAudioLane.tsx` (selection lifted; muted drawn dimmed with "muted" label)
- Create: `web/src/components/narration/RegionInspector.tsx`
- Modify: `web/src/components/narration/timeline/Timeline.tsx` (props `selectedRegionId`, `onSelectRegion`), `web/src/pages/NarrationPage.tsx`
- Test: `web/src/lib/__tests__/regions.test.ts`, `web/src/lib/__tests__/mixSchedule.test.ts`

**Interfaces:**
- Produces (API): `GameAudioRegion.muted`; effective level in the graph `0` when muted.
- Produces (web): `toggleMute(regions, id): GameAudioRegion[]`; `regionLevelAt` returns `0` inside a muted region; `GameAudioLaneProps` gains `selectedId: string | null; onSelect: (id: string | null) => void` and loses `deselect`/`onSelectRegion`; `RegionInspector({ region, video, onChange(region), onSplit(atS), onDelete, onDeselect })`.

- [ ] **Step 1: API test** in `test_narration_mix.py` (follow the file's existing `export_cmd` + graph string helpers):

```python
def test_muted_region_is_silent(tmp_path):
    regions = [GameAudioRegion(id="r1", start_s=5, end_s=9, level=0.5, muted=True)]
    graph = _graph(export_cmd(VIDEO, [TAKE], tmp_path / "o.mp4", mix=AudioMix(), game_regions=regions))
    assert "volume=0:enable='between(t,5.0,9.0)'" in graph
```

- [ ] **Step 2: Run** `cd api && uv run pytest tests/test_narration_mix.py -q -k muted_region` — FAIL (unexpected field / level 0.5 in graph).

- [ ] **Step 3: Implement**: the field; in `_audio_graph` the level expression uses `0 if r.muted else r.level`.

- [ ] **Step 4: Run** the file — PASS. Run `uv run pytest -q tests/test_narration_router.py tests/test_narration_edits.py` — PASS (the field has a default).

- [ ] **Step 5: Web tests**: `regions.test.ts` — `toggleMute` flips `muted` on one region and keeps `level`; `splitRegion` keeps `muted` on both halves. `mixSchedule.test.ts` — `regionLevelAt([{…level:0.5, muted:true}], 1, 6)` is `0`.

- [ ] **Step 6: Run** both files — FAIL. Implement `toggleMute`, the `regionLevelAt` change, and `muted: false` wherever the lane creates a region (`draftAt` create branch).

- [ ] **Step 7: Lift the selection**: `GameAudioLane` takes `selectedId`/`onSelect` from props (delete its `selectedId` state, `deselect` and `onSelectRegion`); its key listener keys off `props.selectedId`. `Timeline` threads `selectedRegionId`/`onSelectRegion`. In the page add `const [selectedRegionId, setSelectedRegionId] = useState<string | null>(null)`; selecting a region clears take/hook/chapter selection and vice versa (extend the existing `selectTake/selectHook/selectChapter` helpers, same pattern as `selectedTakeId`).

- [ ] **Step 8: `RegionInspector`** (same visual grammar as `TakeInspector`): header `game audio {mmss(start)} → {mmss(end)} · {len.toFixed(1)} s`, `muted` badge; `SliderRow` label `level`, min 0, max 2, step 0.05, format `${Math.round(v*100)}%`, debounced 300 ms via `useDebouncedDraft`; buttons: `mute`/`unmute` (`toggleMute`), `split at playhead` (disabled unless `splitRegion(regions, id, playheadS)` is non-null; title `"move the playhead inside the region"`), `delete` (danger, right). Mount it in the page where the take panel is, when `selectedRegionId` resolves to a region, keyed by id; every change goes through `changeRegions` (one undo step each).

- [ ] **Step 9: Run** `./node_modules/.bin/tsc -b && ./node_modules/.bin/vitest run` — PASS.

- [ ] **Step 10: Commit** `feat(narration): region panel with mute, level, split and delete; muted flag on game regions`

---

### Task 3: Who owns the sounds — `sfx` join option, `sfx_baked` on the plan, render/join/apply-edits threading

**Files:**
- Modify: `api/src/ai_video_editor/story/planner.py:120-129` (`StoryPlan.sfx_baked: bool = True`)
- Modify: `api/src/ai_video_editor/story/render.py:700-770` (`render_story(..., sfx: bool = True)`)
- Modify: `api/src/ai_video_editor/story/cli.py:359-440` (`render_round(..., sfx: bool = True)`)
- Modify: `api/src/ai_video_editor/story/join_map.py:118-125` (`JoinOptions.sfx: Literal["baked","narration"] = "baked"`)
- Modify: `api/src/ai_video_editor/story/join.py` (`join_stories(..., sfx: str = "baked")`, `--sfx`, apply-edits flag guard)
- Modify: `api/src/ai_video_editor/story/apply_edits.py:115-121, 371-395, 405-440`
- Test: `api/tests/test_story_render_sfx.py`, `api/tests/test_story_join.py`, `api/tests/test_story_join_map.py`, `api/tests/test_story_apply_edits.py`

**Interfaces:**
- Produces: `render_story(asset_path, plan, out_dir, *, cards=True, review=False, items=None, sfx: bool = True) -> Path` — with `sfx=False` no `_with_sfx`, and the written `story.json` has `sfx_baked == sfx`.
- `render_round(..., sfx: bool = True)` passes it through.
- `join_stories(rounds, out, *, …, sfx: Literal["baked","narration"] = "baked")` — `"narration"` → `render_joined(whoosh=None)`; the map's `options.sfx` records it.
- `apply_edits(video_stem, *, force=False, say=print, render=None, join=None, sfx: str | None = None)`: `sfx` given overrides the map's option for this apply (the new join writes it); it re-renders any round whose `plan.sfx_baked != (wanted == "baked")` and calls `render(asset_id=…, round=…, plays=…, sfx=<bool>)`; joins with `sfx=wanted`. With `sfx` given and no edits file, it uses `hook_edits.fresh_edits(jm, stem)` (identity edits) so a video can be switched over without pending edits.
- CLI: `--sfx {baked,narration}` default `None`; a plain join uses `args.sfx or "baked"`; it is the one join flag `--apply-edits` accepts (`apply_edits(stem, force=…, sfx=args.sfx)`).

- [ ] **Step 1: Tests**
  - `test_story_render_sfx.py::test_sfx_false_skips_mix_and_marks_plan`: render with `sfx=False` (reuse the file's fakes for `_run_ffmpeg`/`_concat`/`level_audio`) → `calls == []` and `json.loads((out_dir/"story.json").read_text())["sfx_baked"] is False`; with the default → `sfx_baked` True.
  - `test_story_join_map.py::test_options_sfx_default_and_roundtrip`: a map JSON without `sfx` loads as `"baked"`; `JoinOptions(sfx="narration")` round-trips; `JoinOptions(sfx="loud")` raises.
  - `test_story_join.py::test_narration_sfx_drops_whoosh` (follow the file's `render_joined` monkeypatch pattern): `join_stories(..., sfx="narration")` → the captured `whoosh` kwarg is `None` and the written map's `options.sfx == "narration"`; `main(["--apply-edits","x","--sfx","narration"])` calls `apply_edits("x", force=False, sfx="narration")` (monkeypatched).
  - `test_story_apply_edits.py::test_rerenders_rounds_whose_sfx_disagrees`: map `options.sfx="narration"`, both rounds' `story.json` have `sfx_baked` True (the default), no chapter edits → the fake `render` is called for every round with `sfx=False`; the fake `join` receives `sfx="narration"`. And `test_apply_edits_keeps_baked_rounds`: `options.sfx="baked"`, plans default → render not called for untouched rounds (today's behaviour). And `test_sfx_flag_without_edits_file_uses_fresh_edits`: no edits file, `sfx="narration"` → no error, every round re-rendered with `sfx=False`, join called with `sfx="narration"`.

- [ ] **Step 2: Run** `uv run pytest tests/test_story_render_sfx.py tests/test_story_join.py tests/test_story_join_map.py tests/test_story_apply_edits.py -q` — new tests FAIL.

- [ ] **Step 3: Implement**: the model fields; `render_story` writes `plan.model_copy(update={"sfx_baked": sfx})` to `story.json` and uses `part` directly when `not sfx`; `render_round(sfx=)` → `render_story(sfx=sfx)`; `join_stories(sfx=)` → `whoosh=None` when `sfx == "narration"`, `JoinOptions(sfx=sfx)`; CLI `--sfx` (choices `baked`/`narration`, default `baked`) added to `join_flags`; `apply_edits`: `wanted_baked = jm.options.sfx == "baked"`, `_render_plan(render, rnd, plan, sfx=wanted_baked)`, the "render on this machine" loop also renders when `plans[rnd].sfx_baked != wanted_baked` (say `f"re-rendering {rnd} ({'with' if wanted_baked else 'without'} the baked sounds)"`), and `join(..., sfx=jm.options.sfx)`.

- [ ] **Step 4: Run** the four files, then `uv run pytest -q` — PASS; `uv run ruff check . && uv run ruff format --check .` — clean.

- [ ] **Step 5: Commit** `feat(story): --sfx narration leaves the sounds to the narration page; plans remember sfx_baked`

---

### Task 4: `SfxCue` model, seeding and relock (`narration/sfx_service.py`)

**Files:**
- Modify: `api/src/ai_video_editor/narration/models.py` (`SfxCue`, `NarrationSession.sfx`, `.sfx_seen`)
- Create: `api/src/ai_video_editor/narration/sfx_service.py`
- Modify: `api/src/ai_video_editor/narration/service.py` (`SessionView.sfx_mode`, `.sfx_over_removed`; `load_or_create` seeds; `relock`; new `set_sfx`, `reset_sfx`)
- Modify: `api/src/ai_video_editor/narration/edits.py:105-125` (`shift_session` moves cues)
- Test: `api/tests/test_narration_sfx_service.py` (new), `api/tests/test_narration_edits.py`

**Interfaces:**
- `SfxCue(id: str [KEY_PATTERN], kind: str, at_s: float ≥ 0, volume: float = 1.0 [0..2], muted: bool = False, anchor: TakeAnchor | None = None, at_game: str | None = None)`
- `NarrationSession.sfx: list[SfxCue] = []`, `sfx_seen: list[str] = []`
- `sfx_service.SEED_VOLUMES = {"kill": 0.8, "death": 0.9, "whoosh": 1.0}`; `KINDS = frozenset(SEED_VOLUMES)`
- `sfx_service.event_key(round_: str, kind: str, rec_s: float) -> str` → `f"{round_}:{kind}:{rec_s:.3f}"`; whoosh keys `f"whoosh:{round}"`, `"whoosh:outro"`, `f"whoosh:hook:{pick.id}"`.
- `sfx_service.seed_cues(jm: JoinMap, plans: Mapping[str, StoryPlan], seen: Iterable[str], *, whoosh: bool, new_id: Callable[[], str]) -> tuple[list[SfxCue], list[str]]` — pure: new cues (sorted by `at_s`) and their keys.
- `sfx_service.load_plans(jm) -> dict[str, StoryPlan]` (reads `JoinGame.story_json`; unreadable → skipped).
- `sfx_service.seed_session(session, jm, plans, *, whoosh: bool, new_id=...) -> bool` — appends, extends `sfx_seen`, True when anything was added.
- `sfx_service.relock_cues(cues, jm, shift_s: float) -> tuple[list[SfxCue], list[str]]` — moved cues and over-removed ids.
- `sfx_service.over_removed(cues, jm) -> list[str]`.
- `service.set_sfx(ref, target, store, cues: list[SfxCue]) -> NarrationSession` (raises `ValueError` on a kind not in `KINDS`; sorts; anchors new/moved cues like `_reanchor`), `service.reset_sfx(ref, target, store) -> NarrationSession` (clears `sfx` and `sfx_seen`, re-seeds at once when in narration mode).
- `service.sfx_mode(ref, target) -> Literal["baked","narration"]` (`"baked"` without a map).
- `SessionView.sfx_mode: str = "baked"`, `SessionView.sfx_over_removed: list[str] = []`.

Seeding rules (from the spec §6.3.3): for each `JoinChapter` with `rec_start_s`/`rec_end_s`/`id` and a plan chapter whose `[start_s, end_s]` holds `rec_start_s`: `tmap = effect_time_map([] if ch.broll else ch.effects, ch.start_s, ch.end_s)`; for `t` in `ch.kill_times_s` (kind kill) and `ch.death_times_s` (kind death) with `rec_start_s <= t < rec_end_s`: `at = round(c.video_start_s + tmap(t) - tmap(c.rec_start_s), 3)`, dropped if `at >= c.video_end_s`; key `event_key(g.round, kind, t)`; `anchor = anchors.anchor_at(jm, at)`. Hook picks: for `ev` in `p.events`: `at = round(p.video_start_s + ev.rec_s - (p.rec_start_s - p.start_s), 3)` inside `[video_start_s, video_end_s)`; key `event_key(p.round, ev.kind, ev.rec_s)`. Whoosh (only when `whoosh`): every `JoinGame` with `video_start_s > 0` (`at_game=round`), every hook pick after the first (`anchor` via `anchor_at`, `at_game=None`), the `inserts` entry with `kind == "outro"` (`at_game="outro"`); `at_s = start + SWIPE_S / 2`.

Relock rules (§6.3.4): anchor → `anchors.resolve` (None → unchanged, listed); `at_game` → `{g.round: g.video_start_s} | {"outro": outro insert at_s}` + 0.25 (missing → unchanged, listed); else `max(0, at_s + shift_s)`.

- [ ] **Step 1: Tests** in `test_narration_sfx_service.py`, built on the golden map (`tests/fixtures/chapter_edits_golden.json["map"]`, see `test_narration_take_anchors.py` helpers) plus a minimal `StoryPlan` per round whose chapters match the map's rec windows (helper `_plan(round, chapters=[(start_s, end_s, kills, deaths, effects)])`):
  - `test_seed_places_kill_in_chapter`: one kill at rec 305 in a chapter rec 300-330 / video 190-220 → one cue kind kill `at_s == 195.0`, volume 0.8, anchor chapter id set; key `"r1:kill:305.000"`.
  - `test_seed_slowmo_shifts_later_kills`: chapter with a `slow_mo` effect (factor 0.5 over rec 305-310) and a kill at 320 → `at_s == 190 + (20 + 5)`.
  - `test_seed_skips_seen_keys`: seen contains the kill's key → no cue, no new key.
  - `test_seed_hook_pick_events`: a pick with an event → cue with `anchor.hook is True`.
  - `test_seed_whoosh_after_fixed_intro`: map with `intro_s=17.87`, game 1 `video_start_s=17.87` → whoosh cue `at_s == 18.12`, `at_game == "r1"`; with `whoosh=False` none.
  - `test_seed_whoosh_outro`: insert kind outro at 736.01 → whoosh `at_s == 736.26`, `at_game == "outro"`.
  - `test_relock_moves_anchored_cue`: golden map vs `_longer_early` map → the cue moves +5.
  - `test_relock_keeps_over_removed_cue`: `_drop_p02` → the cue keeps `at_s`, its id is in the returned list.
  - `test_relock_whoosh_follows_game_start`: game 2 start moved → whoosh moved.
  - `test_relock_shifts_plain_cue`: no anchor, no at_game, `shift_s=2` → +2, clamped at 0.
  - `test_shift_session_moves_cues` in `test_narration_edits.py`.
  - Session model: `test_sfx_cue_rejects_volume_above_2` (pydantic `ValidationError`), old session JSON without `sfx` loads.

- [ ] **Step 2: Run** `uv run pytest tests/test_narration_sfx_service.py tests/test_narration_edits.py -q` — FAIL (module missing).

- [ ] **Step 3: Implement** the model, `sfx_service.py` (pure functions + `load_plans`), `shift_session` (cues like regions), and in `service.py`: `sfx_mode`; `load_or_create` → when `sfx_mode == "narration"` and `_anchor_map` is not None: `seed_session(session, jm, load_plans(jm), whoosh=whoosh_asset().is_file())` and save when True; `relock` → after the takes, `session.sfx, _ = relock_cues(session.sfx, jm, shift_s)` (when `jm` is None the cues shift via `shift_session` only) then seed again; `set_sfx` / `reset_sfx`; `build_view` fills `sfx_mode` and `sfx_over_removed`.

- [ ] **Step 4: Run** the files, then `uv run pytest -q tests/test_narration*.py` — PASS.

- [ ] **Step 5: Commit** `feat(narration): sfx cues in the session, seeded from the render and relocked through anchors`

---

### Task 5: Library endpoint, `/sfx` routes, export mix

**Files:**
- Modify: `api/src/ai_video_editor/narration/sfx_service.py` (`SfxSound`, `library()`)
- Modify: `api/src/ai_video_editor/narration/mix.py` (`SfxInput`, `export_cmd(..., sfx=())`, `_audio_graph`)
- Modify: `api/src/ai_video_editor/narration/export.py` (`_sfx_inputs`)
- Modify: `api/src/ai_video_editor/routers/narration.py` (docstring table + 3 routes)
- Test: `api/tests/test_narration_mix.py`, `api/tests/test_narration_export.py`, `api/tests/test_narration_router.py`

**Interfaces:**
- `SfxSound(kind: str, label: str, url: str, hit_s: float, default_volume: float)`; `sfx_service.library() -> list[SfxSound]` — kill → `kaching_path()` (label "ka-ching"), death → `death_path()` ("death"), whoosh → `story.join.whoosh_asset()` ("whoosh") only when the file exists; `hit_s` via `sfx_hit_s` (kaching/death) and `story.join._whoosh_peak` (whoosh); `url = "/workspace/" + path relative to `settings.workspace_dir` (posix).
- `mix.SfxInput(path: Path, at_s: float, hit_s: float, volume: float)`; `export_cmd(video, takes, out, *, mix, game_regions=(), camera_windows=(), rounded=True, sfx: Sequence[SfxInput] = ())`. Inputs: video, takes, then sfx in order. Graph per cue `n`: `[n:a]adelay={D}|{D},volume={V},aformat=channel_layouts=stereo[s{i}]` with `D = max(0, round((at_s - hit_s) * 1000))`; game chain `[0:a]volume=…{levels}[game0]` + `[game0][s1]…[sK]amix=inputs={K+1}:normalize=0:duration=first[game]` only when there are cues, else today's `[game]` label.
- `export._sfx_inputs(session, sounds: dict[str, SfxSound]) -> list[SfxInput]` — unmuted cues with a known kind, by `at_s`; path = the sound's file (`settings.workspace_dir / url-relative`).
- Routes: `GET /narration/sfx-library -> list[SfxSound]`; `PUT /narration/{kind}/{key}/sfx` body `list[SfxCue]` → `SessionView` (422 on `ValueError`); `DELETE /narration/{kind}/{key}/sfx` → `SessionView`.

- [ ] **Step 1: Tests**
  - `test_narration_mix.py`: `test_graph_unchanged_without_sfx` (the argv equals the one built before this task for the same inputs — assert no `[game0]` and no `[s1]`); `test_sfx_input_order_and_delay` (`SfxInput(Path("k.wav"), at_s=10.0, hit_s=0.12, volume=0.8)` → inputs `-i k.wav` after the take, `adelay=9880|9880`, `volume=0.8`); `test_sfx_after_region_levels` (`[0:a]volume=1.0,volume=0:enable='between(t,5.0,9.0)'[game0]` then `[game0][s1]amix=inputs=2:normalize=0:duration=first[game]` then the sidechain reads `[game]`); `test_sfx_negative_delay_clamps` (`at_s=0.05, hit_s=0.2` → `adelay=0|0`).
  - `test_narration_export.py`: `test_muted_cue_skipped` and `test_unknown_kind_skipped` on `_sfx_inputs`.
  - `test_narration_router.py` (use the file's app/store fixtures): `test_put_sfx_sorts_and_returns_view` (PUT two cues out of order → `session.sfx` sorted, `sfx_mode` present), `test_put_sfx_unknown_kind_422`, `test_delete_sfx_clears`, `test_sfx_library_lists_kinds` (monkeypatch the path helpers to files under `tmp_path`, hit_s fakes → kinds `["kill","death"]`, urls start with `/workspace/`).

- [ ] **Step 2: Run** the three files — FAIL.

- [ ] **Step 3: Implement** as in Interfaces; in `export_narration` pass `sfx=_sfx_inputs(session, {s.kind: s for s in library()})`.

- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run ruff format --check .` — PASS, clean.

- [ ] **Step 5: Commit** `feat(narration): sfx library endpoint, PUT/DELETE sfx, cues mixed into the export after the region levels`

---

### Task 6: MCP tools

**Files:**
- Modify: `mcp/src/ai_video_editor_mcp/server.py` (near `narration_set_game_regions`, and `story_join`)
- Test: `mcp/tests/` (follow the file that covers `narration_set_game_regions`; add the same shape)

**Interfaces:**
- `narration_set_sfx(kind, key, cues: list[dict]) -> dict` → PUT `/sfx`; `narration_reset_sfx(kind, key) -> dict` → DELETE `/sfx`; `narration_sfx_library() -> list[dict]` → GET `/api/v1/narration/sfx-library`; `story_join(..., sfx: str = "baked")` passes `--sfx`/the API field the existing tool uses (match how `hook_mode` travels in that tool).
- All three registered wherever `narration_set_game_regions` is classified (`registry.NON_EFFECT_TOOLS` or equivalent in this repo).

- [ ] **Step 1: Tests** (same fake-HTTP style as the existing narration tool tests): the three tools hit the right method + path and return the JSON; `story_join(sfx="narration")` forwards it.
- [ ] **Step 2: Run** `cd mcp && uv run pytest -q` — FAIL; implement; PASS; `uv run ruff check . && uv run ruff format --check .`.
- [ ] **Step 3: Commit** `feat(mcp): narration_set_sfx, narration_reset_sfx, narration_sfx_library; story_join sfx`

---

### Task 7: Web pure layer — types, client, `sfxEdits`, schedule, keys, history

**Files:**
- Modify: `web/src/types/narration.ts` (`SfxCue`, `SfxSound`, `NarrationSession.sfx/sfx_seen`, `SessionView.sfx_mode/sfx_over_removed`)
- Modify: `web/src/api/narration.ts` (`putSfx`, `resetSfx`, `getSfxLibrary`)
- Modify: `web/src/hooks/useNarrationSession.ts` (`saveSfx`, `resetSfx` mutations), new `web/src/hooks/useSfxLibrary.ts` (react-query, key `["narration","sfx-library"]`)
- Create: `web/src/lib/sfxEdits.ts`
- Modify: `web/src/lib/mixSchedule.ts` (`scheduleSfxFrom`), `web/src/lib/editKeys.ts` (`"copy" | "paste"`), `web/src/lib/editHistory.ts` + `web/src/hooks/useEditHistory.ts` (fourth part `"sfx"`)
- Test: `web/src/lib/__tests__/sfxEdits.test.ts` (new), `mixSchedule.test.ts`, `editKeys.test.ts`, `editHistory.test.ts`

**Interfaces:**
- `SfxCue { id; kind; at_s; volume; muted; anchor?: TakeAnchor | null; at_game?: string | null }`; `SfxSound { kind; label; url; hit_s; default_volume }`.
- `sfxEdits.ts`: `SfxClip = { kind: string; volume: number }`; `newCueId(): string` (12 hex like `newRegionId`); `addCue(cues, kind, atS, volume, durationS, newId = newCueId): SfxCue[]`; `moveCue(cues, id, atS, durationS): SfxCue[]`; `removeCue(cues, id)`; `patchCue(cues, id, patch: Partial<Pick<SfxCue,"volume"|"muted">>)`; `pasteCue(cues, clip, atS, durationS, newId?)`; `clipOf(cue): SfxClip`. All clamp `at_s` to `[0, durationS]` and return sorted copies; `anchor`/`at_game` are cleared on a moved/added cue (the server re-anchors).
- `scheduleSfxFrom(cues, sounds: Map<string, { hitS: number; durationS: number }>, nowS): ScheduledSfx[]` with `ScheduledSfx { cueId; kind; whenS; offsetS; gain }` — file start `s = at_s - hitS`; skip muted, unknown kinds, and `s + durationS <= nowS`; `whenS = max(0, s - nowS)`, `offsetS = max(0, nowS - s)`.
- `editKeyOf`: Ctrl/⌘+C → `"copy"`, Ctrl/⌘+V → `"paste"` (never while typing).
- `EditPart` adds `"sfx"`; `EditState<P, C, R, S>` adds `sfx?: S`; `createEditHistory<P, C, R, S>`; `NarrationHistory = EditHistory<TrackClip[], ChapterEdits, GameAudioRegion[], SfxCue[]>`.

- [ ] **Step 1: Tests**
  - `sfxEdits.test.ts`: `addCue` inserts sorted with the volume; `moveCue` `clamps to the video` (−1 → 0, 999 → durationS) and clears `anchor`/`at_game`; `pasteCue` copies kind+volume with a new id; `patchCue` keeps the others untouched; `removeCue`.
  - `mixSchedule.test.ts`: `scheduleSfxFrom` — cue at 10 with hit 0.12, now 5 → `whenS 4.88, offsetS 0`; now 10 → `whenS 0, offsetS 0.12`; muted skipped; finished skipped; unknown kind skipped.
  - `editKeys.test.ts`: Ctrl+C → copy, Ctrl+V → paste, plain `c` → null, Ctrl+C in an input → null.
  - `editHistory.test.ts`: `record("sfx", …)` is its own step and `changed` names only `sfx`.

- [ ] **Step 2: Run** `./node_modules/.bin/vitest run src/lib` — FAIL; implement; PASS; `./node_modules/.bin/tsc -b` clean (the page still compiles: new fields are optional on the view until Task 8 wires them).

- [ ] **Step 3: Commit** `feat(narration-web): sfx cue types, client, pure edits, preview schedule, copy/paste keys, sfx history part`

---

### Task 8: Web — buffers, preview, lane, inspector, page wiring

**Files:**
- Create: `web/src/hooks/useSfxBuffers.ts`, `web/src/components/narration/SfxInspector.tsx`, `web/src/hooks/useSfxKeys.ts`
- Modify: `web/src/hooks/useMixPreview.ts`, `web/src/components/narration/timeline/SfxLane.tsx`, `web/src/components/narration/timeline/Timeline.tsx`, `web/src/pages/NarrationPage.tsx`, `web/src/lib/sfxCues.ts` (export `SFX` labels unchanged; add `kind → color` lookup helper if needed)

**Interfaces:**
- `useSfxBuffers(library: SfxSound[] | undefined, ctx: AudioContext | null): Map<string, AudioBuffer>` (kind → buffer, `useTakeBuffers` pattern, fetch `sound.url`).
- `useMixPreview` options gain `sfx: SfxCue[] | undefined`, `sfxBuffers: Map<string, AudioBuffer>`, `library: SfxSound[] | undefined`; schedules `scheduleSfxFrom(cues, sounds, video.currentTime)` sources (gain = `gain`, `playbackRate = rate`) into `g.duckGain`; reschedules on cue/buffer changes; returns `playSound(kind: string, volume: number): void` (one-shot into `duckGain`, after `ensure()`).
- `SfxLane` props: `view, cues: SfxCue[], editable: boolean, selectedId: string | null, onSelect(id | null), onMove(id, atS), onSeek(s), disabled?`. Baked mode: the page passes the derived cues (`sfxCues(...)` as today, mapped to `SfxCue` shape with ids `baked-<i>`) and `editable=false`. Tick + label as today; selected = brighter + outline; muted = 40 % opacity; drag (pointer capture, 3 px threshold) moves a draft tick and calls `onMove` on release; click = select; click empty = `onSelect(null)` + seek.
- `useSfxKeys({ enabled, recording, selectedId, cues, clipboard: MutableRefObject<SfxClip | null>, getPlayheadS, durationS, onChange(cues), onSelect(id | null) })` — `delete` removes the selected cue, `escape` deselects, `copy` stores `clipOf(selected)`, `paste` → `pasteCue(cues, clip, getPlayheadS(), durationS)` and selects the new cue (works with nothing selected). Uses `blocksBrowser` + `editKeyOf`.
- `SfxInspector({ cue, sound: SfxSound | undefined, video, onEdit(patch), onPlay, onDelete, onDeselect })`: header `{label} at {mmss(at_s)}`, `muted` badge, `SliderRow` label `volume` min 0.05 max 2 step 0.05 shown in dB (reuse `TakeInspector`'s `decibels`, export it), buttons `play`, `mute`/`unmute`, `delete` (right).
- `SfxAddRow({ library, onAdd(kind) })`: "add at playhead:" + one small button per sound (label).
- Page: `selectedSfxId` state (exclusive with take/region/hook/chapter), `sfxClipboard = useRef<SfxClip | null>(null)`, `changeSfx(next)` → `history.record("sfx", next)` + `narration.saveSfx.mutate(next)`; history seed on first load; `travelHistory` gets `sfx: (value, back) => narration.saveSfx.mutate(value, { onError: back })`; relock `onSuccess` records both regions and sfx. In narration mode the inspector slot shows `SfxAddRow` always and `SfxInspector` when a cue is selected; in baked mode a `<p>` note: `re-join with --sfx narration to edit the sounds`. The lane's `onMove` → `changeSfx(moveCue(...))`; `SfxInspector.onEdit` → `changeSfx(patchCue(...))` (volume debounced 300 ms); `onPlay` → `playSound(cue.kind, cue.volume)`; `onAdd(kind)` → `changeSfx(addCue(cues, kind, playheadS, sound.default_volume, durationS))`.
- `Timeline` threads `sfx` props to the lane and exposes `getPlayheadS` (already there) to the page via a prop callback if the page needs it (or the page keeps its own `usePlayhead`-free getter: `() => video?.currentTime ?? 0`).

- [ ] **Step 1: Implement** in this order, checking `tsc -b` after each: `useSfxBuffers` → `useMixPreview` → `SfxLane` → `useSfxKeys` → `SfxInspector`/`SfxAddRow` → page wiring → `Timeline`.
- [ ] **Step 2: Run** `./node_modules/.bin/tsc -b && ./node_modules/.bin/vitest run` — PASS.
- [ ] **Step 3: Smoke on the PC** (API restarted with the branch, dev server running): open `http://localhost:5173/narrate/joined/joined_2026-11-26_xayah-kaisa-yunara`; in baked mode the lane still draws and the note shows; select a take, press S inside it → two takes; select a region → panel, mute → bars drop, unmute restores the level.
- [ ] **Step 4: Commit** `feat(narration-web): editable sfx lane with inspector, clipboard, preview and add-at-playhead`

---

### Task 9: Docs, vault, spec status, final gates

**Files:**
- Modify: `web/docs/features/narration.md`, `web/docs/features/timeline.md`, `api/docs/codebase-tour.md`, `docs/specs/spec-narration-v2.md` (D10 row: "built for SFX, see spec-narrate-sfx-lane"), `docs/specs/spec-narrate-sfx-lane.md` (status → built, branch), `knowledge/series/Narration.md` (S splits takes too; region mute; the SFX lane: select/delete/copy/paste/drag/volume; what seeding does; `--sfx narration` is one re-join), `knowledge/Story-join.md` (`--sfx` flag; apply-edits re-renders rounds whose sounds disagree), `CLAUDE.md` Machines row if the PC's duties change (they do not: one line that the PC's apply-edits also switches sounds).

- [ ] **Step 1: Write** the docs (each in the words of the feature it sits next to; no history, present tense).
- [ ] **Step 2: Run all gates**: `cd api && uv run ruff check . && uv run ruff format --check . && uv run pytest -q`; `cd mcp && uv run pytest -q`; `cd web && ./node_modules/.bin/tsc -b && ./node_modules/.bin/vitest run`.
- [ ] **Step 3: Commit** `docs: narrate page sfx lane, region mute and take split key` and push `feat/narrate-sfx-lane`.
- [ ] **Step 4: Report**: branch pushed, gates green; the hand check is `story-join --apply-edits joined_2026-11-26_xayah-kaisa-yunara --sfx narration` on the PC (re-renders all three rounds). Merge only on the owner's word.
