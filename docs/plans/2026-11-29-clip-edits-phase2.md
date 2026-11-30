# Clip Edits Phase 2 (body chapters) Implementation Plan

> **For agentic workers:** one implementer subagent per task, fresh context, TDD
> (red test first). Read this whole file, the spec, and the files named in your
> task before writing code. Do **not** commit; the controller reviews the diff,
> runs the suites and commits. Steps use checkbox (`- [ ]`) syntax.

**Goal:** On the PC narrate page every chapter of every game trims, extends,
splits and drops like the hook clips (same handles, keys, undo history), with the
opening's start and the ending's end of each game protected. The change is
saved in the same edits file as the hook, travels through the data repo, and
`story-join --apply-edits <stem>` re-renders only the touched rounds.

**Spec:** `docs/specs/spec-clip-edits-phase2.md` (D34–D43). Phase 1 plan
`docs/plans/2026-11-28-clip-edits-phase1.md` and its code are the pattern:
`story/hook_edits.py`, `story/apply_edits.py`, `narration/hook_service.py`,
`routers/narration.py`, `web/src/lib/hookTrack.ts`, `web/src/lib/history.ts`,
`web/src/hooks/useHookPicks.ts`, `web/src/components/narration/timeline/HookLane.tsx`.

**Owner rulings (2026-11-29):** D35 protected edges **as written** (outward only,
never dropped, protection moves to the outer piece after a split).

**Tech stack:** FastAPI + pydantic v2 (api, `uv`), FastMCP (mcp), React 19 +
TanStack Query 5 + vitest (web, `bun`).

## Controller rulings that differ from the spec

- **R1, apply mapping (replaces D37's request list).** `apply_requests` runs
  drops, adds, extends, trims in that order and `_settle` merges overlapping
  chapters, so a split written as "Trim the parent + AddChapter the right piece"
  merges back into the parent before the trim runs. Instead one new managed
  request kind per touched chapter: `Cut(at, windows, source="clip_edit")`,
  "the chapter containing `at` becomes exactly these windows" (empty list = drop),
  applied **last** in `apply_requests`. Pieces after the first get `play_id=None`,
  `split_from=<parent chapter id>` and the title `<parent title> · <n>`. No planner
  change is needed (the planner runs before requests), and D24 holds (one managed
  request per chapter, replaced on every apply).
- **R2, MCP.** Spec §4.6 says no new MCP tool; root `CLAUDE.md` says every editing
  op needs one and phase 1 added `hook_picks_*`. So: `chapter_edits_get(key)` and
  `chapter_edits_set(key, chapters)`, in `_PLUMBING_TOOLS`.
- **R3, digest compatibility.** `base_digest` covers chapters only for a v3 map;
  for a v2 map it stays the phase 1 hook-only digest, so an existing edits file
  is not marked stale by this release.

## Global constraints

- Branch `feat/clip-edits-phase2` (already checked out). Never commit to `master`.
  Never read `api/.env`. Opponents by champion only.
- Test commands (laptop; the NVIDIA encoder is missing here):
  - API: `cd api && FFMPEG_VIDEO_CODEC=libx264 uv run --no-sync pytest -q`, lint
    `uv run --no-sync ruff check . && uv run --no-sync ruff format --check .`
    (`--no-sync`: the API may be running and hold `dev.exe`). Known failure:
    `test_notify.py::test_live_env_webhook_is_blanked_by_test_isolation` (env).
  - MCP: `cd mcp && uv run pytest -q`
  - Web: `cd web && bun run test && ./node_modules/.bin/tsc -b`
- Constants: `CHAPTER_MIN_S = HOOK_MIN_S = 2.0`, `NEIGHBOUR_GAP_S = 0.5`,
  drag step 0.1 s (Shift 0.5 s), `SNAP_S = 0.4`.
- Offsets: net from the map's base window; `start_s > 0` = starts earlier,
  `end_s > 0` = ends later, negative = trim. Recording seconds everywhere in data;
  game clock (rec − `offset_s`) only for display and for request `at` values.
- Chapter id: `chapter_id_from(round, kind, play_id, rec_start_s)` (exists);
  a split's right piece in the edits file has an 8-hex id (`uuid4().hex[:8]` /
  `newPickId()`), after apply the re-joined map gives it a real chapter id.
- UI copy: "start"/"end", never "head"/"tail"; "empty space", never "gap"/"slot".
  Notes verbatim from the spec: "the opening keeps its start", "the ending keeps
  its end", "a hook clip uses this part", "a hook clip spans this point",
  "remove it from the hook first", "no more footage", "renders on apply",
  "re-join on master to edit chapters".
- Docs in the same change as the code (the controller commits per task).
- The golden table `api/tests/fixtures/chapter_edits_golden.json` is the single
  source of edge cases for both languages (spec §5); Python and vitest both load
  it and must produce identical outputs.

---

### Task 1: Join map v3 (api)

**Files:** `api/src/ai_video_editor/story/join_map.py`, `story/planner.py`
(`Chapter.split_from: str | None = None`), `story/join.py` (pass recording
durations), tests `api/tests/test_story_join_map.py`, `test_story_join.py`.

**Interfaces:**
- `JoinChapter` gains `id: str | None = None`, `rec_start_s: float | None = None`,
  `rec_end_s: float | None = None`, `video_end_s: float | None = None`,
  `split_from: str | None = None` (None on v2 maps).
- `JoinGame` gains `rec_duration_s: float | None = None` (length of the source
  recording; None when it cannot be found: the page then clamps only at neighbours).
- `build_join_map(..., rec_durations_s: list[float | None] | None = None)` fills
  them; `schema_version = 3` whenever `hook` is given (2 stays readable).
  `video_end_s` of a chapter = the next chapter's `video_start_s` minus its card,
  the last one = the game's `video_end_s`; i.e. where its footage ends in the mp4.
- `join_stories` finds each round's recording length from `plan.asset_id` (look
  at how `story/cli.py` / `join.py` locate the source file for an asset; reuse the
  existing ffprobe helper, e.g. `narration.strips.probe_duration`); any error → None.

- [ ] Red tests: v3 fields on every chapter (ids match `hook_edits.chapter_id_of`,
  rec windows = plan chapter windows, `video_end_s` monotonic and ≤ game end),
  `rec_duration_s` passthrough, v2 JSON still validates, `split_from` round-trips
  from `Chapter`.
- [ ] Implement; `test_story_join_map.py test_story_join.py test_story_hook_edits.py
  test_story_apply_edits.py` green; ruff clean.

### Task 2: Pure chapter rules (api) `story/chapter_edits.py` + golden table

**Files:** create `api/src/ai_video_editor/story/chapter_edits.py`,
`api/tests/test_story_chapter_edits.py`, `api/tests/fixtures/chapter_edits_golden.json`;
modify `story/hook_edits.py` (edits file v2, digest).

**Interfaces (`hook_edits.py`):**
- `class EditChapter(BaseModel): id: str; start_s: float = 0.0; end_s: float = 0.0;
  dropped: bool = False; split_from: str | None = None; rec_split_s: float | None = None`
  (validator: `dropped` with non-zero offsets → ValueError).
- `HookEdits.schema_version` default 2; gains `chapters: dict[str, list[EditChapter]] = {}`
  (round → list). A v1 file loads with `chapters == {}` (edge 17).
- `base_digest(hook, jm: JoinMap | None = None)`: v3 map → also over sorted
  `(chapter.id, rec_start_s, rec_end_s)` of every chapter; else unchanged (R3).
  Update every caller.

**Interfaces (`chapter_edits.py`, pure):**
- `class ChapterPiece(BaseModel)`: `id, round, game_index, parent_id: str` (own id
  for an unsplit chapter), `title, kind, base_rec_start_s, base_rec_end_s,
  rec_start_s, rec_end_s` (after offsets), `start_s, end_s, dropped, split_from,
  protect_start: bool, protect_end: bool, limit_lo_rec_s, limit_hi_rec_s,
  video_start_s: float | None, video_end_s: float | None` (rendered place, None for
  a new piece), `events`, `pending: bool, in_hook: bool, gained: list[tuple[float, float]]`
  (recording ranges outside the rendered window = not in the mp4).
- `def pieces(jm, edits) -> dict[str, list[ChapterPiece]]` (per round, chronological
  by `rec_start_s`; applies splits recursively, drops, offsets; protection: the
  first non-split-off piece of the game's first chapter has `protect_start`, the
  last piece of the last chapter `protect_end`; after a split it moves to the
  outer piece).
- `def limits(...)`: previous kept piece end + 0.5 .. next kept piece start − 0.5,
  clamped to `[0, rec_duration_s]` (dropped pieces free their footage: edge 5).
- `def clamp_chapter(jm, edits, round, piece_id, start_s, end_s, keep) -> tuple[float, float, list[str]]`
  (notes): protected edge inward → refused for that edge (value kept at ≥ 0 for
  `start_s` / `end_s`), outward allowed; neighbours; footage ("no more footage");
  min 2.0 s; hook-pick containment (a pick of this chapter must stay inside →
  clamp, "a hook clip uses this part").
- `def split_chapter(jm, edits, round, piece_id, rec_t) -> HookEdits`
  (ValueError "too close to the edge to split" if a piece < 2.0 s; "a hook clip
  spans this point" if a pick of that chapter straddles `rec_t`; the right piece
  inherits `protect_end`).
- `def drop_chapter(jm, edits, round, piece_id) -> HookEdits` (refuse protected:
  "the opening keeps its start"/"the ending keeps its end"; refuse when the hook
  uses it: "remove it from the hook first").
- `def restore_chapter(...)`, `def validate_chapters(jm, chapters) -> dict[...]`
  (unknown round/id → ValueError naming it; duplicate ids; clamps everything).
- `class ChaptersView(BaseModel)`: `games: list[{round, label, offset_s,
  rec_duration_s, pieces: list[ChapterPiece], length_s}]`, `editable: bool`
  (False for a v2 map, `note="re-join on master to edit chapters"`), `dirty`,
  `stale_edits`, `base_digest`, `edits_digest`, `change_count: int`.
- `def chapters_view(jm, video_stem, edits) -> ChaptersView`.

**Golden table** (`chapter_edits_golden.json`): a small v3 map (2 games, game 1 =
opening 50–200, p01 240–260 (kills 250), p02 300–330 (in the hook), the end
400–420; game 2 similar, `rec_duration_s` 430) and one case per spec §5 edge
(1–10, 13, 14, 16, 17): `{name, op: "clamp"|"split"|"drop"|"restore"|"view",
args, expect: {chapters | error | notes | view-subset}}`.

- [ ] Red: `test_story_chapter_edits.py` parametrised over the golden table + unit
  tests for the edits-file v1→v2 load and the digest (R3).
- [ ] Implement; also `test_story_hook_edits.py`, `test_narration_hook_router.py`,
  `test_story_apply_edits.py` stay green.

### Task 3: Web pure mirror `web/src/lib/chapterEdits.ts` (parallel with 4)

**Files:** create `web/src/lib/chapterEdits.ts`, `web/src/lib/__tests__/chapterEdits.test.ts`;
modify `web/src/types/narration.ts` (mirror `EditChapter`, `ChapterPiece`,
`ChaptersView`; `HookEdits`-shaped types if present).

- Exports mirroring Task 2: `pieces`, `limits`, `clampChapter`, `splitChapter`,
  `dropChapter`, `restoreChapter`, plus track helpers for the lane: `bodyLayout(view,
  chapters) -> {games: {round, vs, ve, pieces: {piece, vs, ve, hatched: {vs, ve}[]}[]}[]; totalS}`
  (ripple, D20: each game's length = Σ kept piece lengths + cards as rendered;
  games after it shift), `seekBody(t, layout) -> {videoS: number | null; hold: boolean}`
  (inside trimmed-away footage never happens; inside a hatched gained range →
  `hold: true`, the last rendered frame of that piece), `chapterChanges(view)`
  (sentences: "starts 2 s earlier · ends 3.5 s sooner", "dropped", "split at 4:12").
- The vitest reads the golden table from `../../../../api/tests/fixtures/chapter_edits_golden.json`
  with `node:fs` (check `vitest.config.ts`; widen `server.fs.allow` only if needed)
  and asserts the same outputs as Python.
- [ ] Red → implement → `bun run test` and `tsc -b` clean.

### Task 4: API + MCP (parallel with 3)

**Files:** `narration/hook_service.py` (or a new `narration/chapter_service.py`),
`routers/narration.py`, `mcp/src/ai_video_editor_mcp/server.py`, `registry.py` (+
`uv run --no-sync python -m ai_video_editor.registry --write`), tests
`api/tests/test_narration_chapters_router.py` (new), `mcp/tests/test_server.py`.

- `GET /api/v1/narration/{kind}/{key}/chapters` → `ChaptersView` (404 as `/hook`
  when the map is missing; a v2 map → 200 with `editable: false` and the note).
- `PUT …/chapters` body `{"chapters": {round: [EditChapter…]}}` → `ChaptersView`;
  422 on ValueError (message names the id), 409 when the edits file's digest ≠ the
  map's (same as `/hook`); keeps the file's `hook` part; writes `schema_version 2`.
  `PUT /hook` must keep the file's `chapters` part.
- `GET …/storyboard` gains `chapters: ChaptersView`; the storyboard JSON write on
  the web side sends `chapters` through `PUT /chapters`.
- MCP `chapter_edits_get(key)`, `chapter_edits_set(key, chapters: dict)` (joined
  only; docstring explains offsets, `dropped`, splits, protection, and that the PC
  applies with `story-join --apply-edits`).
- [ ] Red router tests: get view, put offsets (clamped values returned), put an
  unknown id → 422 naming it, protected drop → 422 with the note, stale → 409,
  `PUT /hook` keeps chapters and vice versa, v2 map → `editable: false`.
- [ ] Implement; API + MCP suites green; registry test green.

### Task 5: Page, CHAPTERS lane (after 3 and 4)

**Files:** create `web/src/hooks/useChapterEdits.ts`,
`web/src/components/narration/timeline/ChaptersLane.tsx`; modify `Timeline.tsx`,
`MarkersLane.tsx` (becomes the CHAPTERS lane when `chapters.editable`, else stays
markers + the note), `NarrationPage.tsx`, `StoryboardPanel.tsx`,
`HookChangesBadge.tsx`, `useHookPicks.ts` (shared history), `api/narration.ts`,
`useMixPreview`/`usePlayhead` as needed for the seek map.

- One history for hook and chapters (D32): the history state becomes
  `{picks, chapters}`; every undo/redo PUTs whichever part changed. Keys as the
  hook lane (`Ctrl+S` split at the playhead for the selected chapter, `Delete`,
  `Esc`, `Ctrl+Z`, `Ctrl+Shift+Z`, `Ctrl+Y`; `preventDefault`; never while typing
  or recording). Selecting a chapter clears hook/take selection.
- Blocks with edge handles (lock icon + note on a protected inward drag), kill /
  death ticks inside, orange outline when pending, dropped blocks hidden from the
  lane (listed struck-through with "restore" in the storyboard), hatched gained
  ranges labelled "renders on apply".
- Ripple: the ruler and everything after an edited chapter shift by the net
  change; the player seeks through `seekBody`; in a hatched range the video holds
  the last frame muted; recording over a hatched range is refused with the note.
- Badge: "N hook changes, M chapter changes · apply on this PC ▾" with
  `story-pull <stem>`-free commands: `uv run story-join --apply-edits <stem>` then
  `uv run story-push <stem>`.
- [ ] vitest for `useChapterEdits` history merging (pure parts) + `tsc -b`; then a
  manual smoke on `http://localhost:5173/narrate/joined/joined_2026-11-26_xayah-kaisa-yunara`
  after the laptop re-join with this branch (controller does it).

### Task 6: Apply (after 2; parallel with 5)

**Files:** `story/requests.py` (`Cut`), `story/apply_edits.py`, tests
`test_story_requests.py`, `test_story_apply_edits.py`.

- `class Cut(_Timed): kind: Literal["cut"]; windows: list[tuple[Clock, Clock]] = []`
  in `OwnerRequest`; `apply_requests` applies cuts last (after effects): the
  chapter containing `at` (game clock) is replaced by one chapter per window
  (first keeps everything incl. `play_id`; later ones `play_id=None`,
  `split_from=chapter_id(round?, parent)` — pass the parent's id string in the
  request as `split_from`, `title=f"{title} · {n}"`), each via `_trimmed` for the
  part inside the old window and `_refill` (kill/death times from the timeline) for
  footage outside it; windows clamped to `[0, game_end + tail]`; empty list = drop;
  pieces overlapping other chapters → warning and clamp to 0.5 s short.
- `apply_edits`: accept maps v2 (hook only, unchanged behaviour) and v3. For each
  round with chapter edits: drop every `clip_edit` `Cut` in that round, compute
  the wanted windows per original chapter from `chapter_edits.pieces`, write one
  `Cut` per chapter whose windows differ from its current plan window; touched
  rounds re-render once (`_render_plan`); hook picks resolve after the re-render
  (split → the piece containing the pick's `rec_start_s`); a pick whose chapter was
  dropped is refused before any render ("remove it from the hook first").
  Idempotent (edge 12): a second apply of the folded file writes nothing, renders
  nothing. Refuse an edits file naming a round the map lacks.
- [ ] Red tests: Cut splits keep two chapters that touch, Cut drop, Cut extend
  refills kills, idempotent second apply, protected/hook refusals, v2 map + v2
  edits file with no chapters behaves as phase 1.

### Task 7: Take anchors (after 5 and 6)

**Files:** `narration/models.py` (`Take.anchor: TakeAnchor | None`,
`TakeAnchor{chapter_id, offset_s}`), `narration/service.py` (backfill on load for
v3 maps; `relock` places by anchor; `over_removed` in the view), web `TakeBlock`
(red when over_removed), types.

- [ ] Red tests: backfill from the v3 map, relock by anchor after a chapter before
  it got longer, dropped chapter → over_removed, hook-region takes keep phase 1
  behaviour, uniform shift fallback when no anchors.

### Task 8: Rebase on 409 (after 7)

- `POST …/edits/rebase` → keeps hook picks and chapter edits whose ids (or
  `split_from`) resolve in the current map, returns `{view, dropped: [ids]}` and
  writes the file with the new digest. Web: the 409 error line gets a "rebase"
  button that lists what was left out.

### Task 9: Docs, vault, verify (controller)

- `api/docs/narration.md` (Chapter edits), `web/docs/features/timeline.md`,
  `web/docs/features/narration.md`, `knowledge/series/Story-join.md`, spec status
  line; run all three suites; push; ask the owner to merge.

## Order

1 → 2 → (3 ∥ 4) → (5 ∥ 6) → 7 → 8 → 9.
