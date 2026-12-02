# Spec: narrate page — take split key, region mute, editable SFX lane

Status: built 2026-12-01 on `feat/narrate-sfx-lane` (plan
`docs/superpowers/plans/2026-12-01-narrate-sfx-lane.md`); approved by the owner
2026-12-01 ("approved, go build it here") · extends
`spec-narration-v2.md` (§4.3 timeline, §4.8 / D10 "SFX applied in the
narration export") and `spec-clip-edits-phase2.md` (§4.8 take anchors).

## 1. Intent

The owner narrates a joined story video on the PC. Three things stop the
timeline from feeling like a normal editor (owner, 2026-12-01):

1. A take cannot be split with the S key like a chapter, hook clip or
   audio region can; the inspector button is grey whenever the playhead is
   not inside the take.
2. Muting a stretch of game audio takes four clicks (100 → 50 → 25 → 10 →
   0 %): there is no mute button like the takes have.
3. The SFX row only shows where the render put its sounds. The owner wants
   to select a sound, delete it when it is redundant, copy and paste it, and
   soften it.

Why: redundant ka-chings and death stings get in the way of the voice, and
the owner wants to fix that on the page while narrating, not by asking the
laptop for a re-render per tweak.

## 2. Goals

- S / Ctrl+S splits the selected take at the playhead, like every other lane.
- A selected game-audio region gets a panel with a level slider, a
  mute/unmute toggle, split and delete.
- The SFX row becomes a lane the narration session owns: cues can be
  selected, deleted, copied, pasted at the playhead, dragged, muted and
  given a volume; the page previews them; the export mixes them in.
- A video that is never narrated keeps its baked sounds exactly as today.

## 3. Non-goals and anti-goals

- No effects lane (zoom, zoom_out, focus) and no length-changing edits here;
  those stay as spec-narration-v2 §4.8 phase 3.
- No new sound kinds beyond ka-ching (kill), death and whoosh. Adding one is
  one library entry, not a UI change.
- No SFX edits in the story edits file and no per-tweak re-render (approach 1,
  rejected: four minutes per change and nothing to hear until it is done).
- Anti-goal: the first export after this change must not play different
  sounds, or the same sound twice, when the owner changed nothing. Same
  files at the same moments, same default volumes (kill 0.8, death 0.9,
  whoosh 1.0), same ducking. Loudness may differ a little: the baked sounds
  went through the story's loudnorm, the lane's are added raw at export. The
  hand check (§7) judges it by ear; a clearly wrong level is fixed by the
  library's per-kind `default_volume`, a data change.
- Anti-goal: an export with no takes. The export keeps needing at least one
  take (today's rule); the lane is for narrated videos.
- Anti-goal: a `Delete` key that removes a take. Take media is gone for good
  (not in the undo history), so delete stays a button.

## 4. Constraints

- Code on a branch, docs in the same commit, merge only on the owner's word.
- The PC is for gaming: the build and the test suites default to the laptop.
- SFX files are local only (`WORKSPACE/sfx/`, from the Supabase workspace
  bucket); they never enter the data repo. The narration session stays local
  too (it is not synced today and that does not change).
- The MCP server is HTTP-only; every mutating endpoint gets a tool there.
- Old `session.json` files and old join maps must load unchanged (every new
  field has a default).

## 5. Approaches considered

1. **SFX edits in the edits file, applied by `story-join --apply-edits`.**
   Delete/soften turns a cue orange; the PC re-renders (~4 min). Nothing to
   preview; a volume change needs a render to hear. Rejected.
2. **The narration session owns the SFX (chosen).** One re-join with the
   sounds left out, then the page seeds the lane from the join map and the
   session owns the cues; the export mixes them in like the takes. Instant
   preview, instant edits, undo like every other lane. More work: render,
   join, apply-edits, session model, mix, preview, lane, inspector, MCP.
3. Hybrid (baked sounds plus overrides in the session): impossible, a baked
   sound cannot be removed or softened at export. Dropped.

The owner picked 2 on 2026-12-01 ("um sure #2").

## 6. Design

### 6.1 Take split key (web only)

- `TakeInspector` (mounted only while a take is selected) listens for the
  editing keys through `editKeyOf`: `split` → `onSplit(playheadS)` when
  `canSplit`, `escape` → `onDeselect()` (new prop). `delete` is ignored
  (anti-goal). Never while recording or typing (`editKeyOf` already does).
- The button keeps its disabled state and tooltip; the tooltip names the
  margin: "move the playhead inside the take (0.3 s from either end)".
- Vault rule to update: S splits whatever is selected, takes included.

### 6.2 Region panel and mute (web + API, additive)

- `GameAudioRegion` gains `muted: bool = False` (API model, web type).
  Effective level = `0 if muted else level`, applied in `mix._audio_graph`
  (`volume=0` for that span), `mixSchedule.regionLevelAt`, and the lane's
  drawn "heard" bars. The toggle keeps `level`, like a take's mute keeps its
  gain.
- Region selection moves up to the page (`selectedRegionId`,
  `onSelectRegion(id | null)`): the lane no longer owns it. Everything that
  reads "one selection on the timeline" keeps working through the same
  props.
- New `RegionInspector` panel (same place as the take panel, shown when a
  region is selected): header "game audio 0:14 → 0:20 · 6.0 s", level slider
  0–200 % (step 5, debounced save like the take gain), buttons mute/unmute,
  split at playhead (same rule as the S key: `splitRegion` returns null →
  button disabled), delete. The click-to-cycle levels on the lane stay.
- Region changes keep going through `changeRegions` so they stay one undo
  step each.

### 6.3 SFX lane

#### 6.3.1 Who owns the sounds: a join option

- `JoinOptions.sfx: Literal["baked", "narration"] = "baked"` (join map v3,
  additive; old maps read as "baked").
- `story-join --sfx narration` sets it; `--apply-edits` reads it from the map
  like the other options and passes it on:
  - `render_round(..., sfx=False)` → `render_story(..., sfx=False)` skips
    `_with_sfx` (the plain `chapter_NN.mp4` is used).
  - `join_stories(..., whoosh=False)` passes `whoosh=None` to `render_joined`.
- The page learns the mode from the session view (`SessionView.sfx_mode`,
  read off the join map by the joined target; `"baked"` for every other
  target). In baked mode the lane stays as today (read only, cues from the
  chapter events) and the SFX panel shows "re-join with `--sfx narration` to
  edit the sounds".
- A story knows how it was rendered: `StoryPlan.sfx_baked: bool = True`
  (additive; a `story.json` without it means baked), written by
  `render_story` from its `sfx` argument. `--apply-edits` (and a plain
  `story-join --sfx narration`) re-renders every round whose `sfx_baked`
  disagrees with the map option, on top of the rounds it re-renders today,
  so no baked sound survives into a narration-mode join and nothing is
  doubled. Switching `joined_2026-11-26` over is therefore one apply-edits
  that re-renders all three rounds (the last one took ~4 min for the same).
  A cheaper "strip" (re-concat the plain `parts/chapter_NN.mp4`) is not
  required; if the builder adds it, it must fall back to the re-render when a
  plain part is missing.
- The default stays `baked`: videos that are never narrated are untouched.
  The laptop passes `--sfx narration` when it joins a video that will be
  narrated.

#### 6.3.2 Session model (API `narration/models.py`, additive)

```python
class SfxCue(BaseModel):
    id: str                      # KEY_PATTERN, like a take
    kind: str                    # "kill" | "death" | "whoosh" (library kinds)
    at_s: float                  # video second where the sound's hit lands
    volume: float = 1.0          # 0..2 linear, like apply_sfx
    muted: bool = False
    anchor: TakeAnchor | None    # kill/death: the chapter + offset (re-join relock)
    at_game: str | None = None   # whoosh: the round it opens, or "outro"

class NarrationSession:  + sfx: list[SfxCue] = []
                         + sfx_seen: list[str] = []   # seeded event keys (6.3.3)
class StoryPlan:         + sfx_baked: bool = True     # how story.mp4 was rendered
```

`at_s` is where the *hit* lands (the bell of the ka-ching, the whoosh's
peak), not where the file starts; the file's `hit_s` is subtracted at mix
time, exactly as `_with_sfx` and the join do today.

#### 6.3.3 Seeding

When the session is loaded for a joined video whose map says `narration`,
`sfx_service.seed(jm, plans)` fills the lane with every event the lane has
not seen yet. The map's `kill_times_s` are rounded to 0.1 s and carry no
effects, so the seeder reads each game's `story.json` (`JoinGame.story_json`,
the `StoryPlan`) and places each sound exactly where `_with_sfx` did: the
chapter's unrounded `kill_times_s` / `death_times_s` through
`effect_time_map` (slow-mo chapters), onto the chapter's piece in the map.
The pure core takes the map and the plans; the service does the reading.

- one `kill` cue per chapter kill, one `death` per chapter death:
  `at_s = piece.video_start_s + (tmap(rec_s) - piece.rec_start_s)`, dropped
  when outside the piece's footage; default volumes kill 0.8, death 0.9;
  anchor = `anchors.anchor_at(jm, at_s)`. Hook pieces are seeded the same
  way from `JoinHookPick.events` (a play-mode hook keeps its ka-chings),
  with `hook=True` anchors.
- Every seeded event has a key `"<round>:<kind>:<rec_s to the ms>"` (hook
  events use their pick's round); the session keeps `sfx_seen: list[str]`.
  Seeding adds a cue only for keys not in `sfx_seen`, then records them. So
  a cue the owner deleted stays deleted, and a re-join that reveals new
  kills (an extended chapter, an added game) adds just those (§6.3.4 runs
  the seeder after the relock).
- one `whoosh` per swipe: every piece start after the first (each hook pick's
  piece, each game's `video_start_s`, the outro insert's `at_s`), with
  `at_s = piece_start + SWIPE_S / 2`, volume 1.0, `at_game` = the round (or
  "outro"; hook-piece whooshes anchor like kills instead). Only when
  `WORKSPACE/sfx/whoosh.wav` exists, as the join does.
- `DELETE /sfx` is "reset the sounds to the render's": clears the cues and
  `sfx_seen`, so the next load seeds everything again.

#### 6.3.4 Relock after a re-join

`service.relock` treats cues like takes: a cue with an `anchor` goes to
`anchors.resolve(anchor, jm)` (or keeps its second and is listed in a new
`SessionView.sfx_over_removed`), a whoosh with `at_game` goes to that game's
(or the outro's) new piece start + `SWIPE_S / 2`, anything else shifts by
`shift_s`. `shift_session` moves cues like regions. After the relock the seeder runs
(§6.3.3) so events new to this join get their cue.

#### 6.3.5 SFX library endpoint (read only)

`GET /api/v1/narration/sfx-library` →
`list[SfxSound{kind, label, url, hit_s, duration_s, default_volume}]` from
`sfx_library` (kaching, death, whoosh when present). `url` is the
`/workspace/sfx/<file>` static path so the page can decode the file once.
The ka-ching and death files are synthesised on first call when absent, as
the render does.

#### 6.3.6 Session endpoints and MCP

| Method | Path | Body | Returns |
|---|---|---|---|
| PUT | `/{kind}/{key}/sfx` | `list[SfxCue]` | `SessionView`; cues sorted by `at_s`; new/moved cues get an anchor (`_reanchor` logic), 422 on an unknown kind or a bad volume |
| DELETE | `/{kind}/{key}/sfx` | — | `SessionView`; clears cues and `sfx_seen` (next load re-seeds) |
| GET | `/sfx-library` | — | the library (6.3.5) |

MCP (HTTP-only, `mcp/`): `narration_set_sfx`, `narration_reset_sfx`,
`narration_sfx_library`; `story_join` gains `sfx: "baked" | "narration"`.

#### 6.3.7 Export mix (`narration/mix.py`)

Each unmuted cue is one more `-i <file>` after the takes:
`[n:a]adelay=D|D,volume=V,aformat=channel_layouts=stereo[sN]` with
`D = max(0, round((at_s - hit_s) * 1000))`. They join the game bus after the
region levels and before the duck:
`[0:a]volume=game_gain<levels>[game0]; [game0][s1]…amix=inputs=N:normalize=0:duration=first[game]`,
then the existing sidechain. So a muted region does not kill a ka-ching, and
the sounds duck under the voice exactly as the baked ones did. Without cues
the graph is byte-for-byte today's. `export_cmd` takes `sfx: Sequence[SfxInput]`
(path, at_s, hit_s, volume); `export.py` resolves kinds through the library.

#### 6.3.8 Preview (web)

- `useSfxBuffers(library, ctx)`: decode each sound once (kind → AudioBuffer),
  the `useTakeBuffers` pattern.
- `useMixPreview` schedules every unmuted cue not yet finished at the
  playhead as a buffer source with `gain = volume`, started at
  `ctx.currentTime + (at_s - hit_s - now) / rate` (or with an offset when
  already inside the file), connected to `duckGain` (after the region gain,
  before the duck), so what is heard matches 6.3.7. `mixSchedule.scheduleSfxFrom`
  is the pure planner, tested like `scheduleFrom`.
- Cue changes while playing reschedule (same effect as take edits).

#### 6.3.9 Lane and panel (web)

- `SfxLane` in narration mode draws the session cues (tick + label, colour
  per kind as today, muted cues dimmed) in video seconds (no `shiftS`, the
  cues already live in the current video). Click a tick = select (one
  selection on the timeline: it deselects takes, regions, hook clips,
  chapters, and they deselect it). Drag a tick = move (free along the video,
  clamped to `[0, duration]`), committed on release. Click the empty lane =
  seek.
- Keys while a cue is selected (same `editKeyOf` table plus two entries):
  `delete` removes it, `escape` deselects, Ctrl+C copies `{kind, volume}` to
  a page-level clipboard, Ctrl+V pastes a new cue at the playhead (also with
  nothing selected, when the clipboard holds one). No `split` for a cue.
- `SfxInspector` (same slot as the take and region panels): kind badge and
  time, volume slider 0–200 % shown in dB like the take gain, mute/unmute,
  "play" (the sound alone, through the preview graph), delete. Above the
  panel, visible in narration mode whether or not a cue is selected: "add at
  playhead: ka-ching · death · whoosh" (one button per library kind) so a
  sound can be added where none was. Baked mode shows the note from 6.3.1.
- Undo: the cues are a fourth part of the page's one history
  (`EditHistory` gains a fourth type parameter, `"sfx"` part); every save is
  one step; Ctrl+Z / Ctrl+Y walk it like regions.
- Each change saves through `PUT /sfx` (debounced for the slider, immediate
  for the rest), and the view's session is the truth after the reply.

### 6.4 Files (one job per file; the builder may split further)

API: `narration/models.py` (+SfxCue, region.muted, session fields),
`narration/sfx_service.py` (seed, library, relock helpers),
`narration/service.py` (set_sfx, reset_sfx, relock), `narration/mix.py`
(+sfx inputs), `narration/export.py`, `routers/narration.py` (3 routes),
`story/join_map.py` (option), `story/join.py` (`--sfx`, `whoosh=False`),
`story/render.py` (`sfx=False`), `story/cli.py` (`render_round(sfx=)`),
`story/apply_edits.py` (threads the option). MCP: three tools + `story_join`.
Web: `types/narration.ts`, `api/narration.ts`, `lib/sfxCues.ts` (seeding
stays for baked mode), `lib/sfxEdits.ts` (pure: move/clamp/paste/clipboard),
`lib/mixSchedule.ts`, `hooks/useSfxBuffers.ts`, `hooks/useMixPreview.ts`,
`hooks/useEditHistory.ts`, `timeline/SfxLane.tsx`, `timeline/GameAudioLane.tsx`
(selection lifted, muted), `TakeInspector.tsx`, new `RegionInspector.tsx`,
`SfxInspector.tsx`, `pages/NarrationPage.tsx`, `lib/editKeys.ts` (+copy, paste).

### 6.5 Docs in the same commits

`web/docs/features/narration.md`, `web/docs/features/timeline.md`,
`api/docs/codebase-tour.md`, `docs/specs/spec-narration-v2.md` (D10: built
for SFX, link here), `knowledge/series/Narration.md` (S splits takes too;
the SFX lane rules; mute a region) and `knowledge/Story-join.md` (`--sfx
narration`), this spec's status line.

## 7. Testing

- API: `test_narration_mix.py` (+cues: input order, delay = at − hit, volume,
  muted skipped, graph unchanged without cues, region muted → volume 0),
  `test_narration_sfx_service.py` (seed from a v3 map fixture incl. offsets
  and whoosh placement, re-seed rules, relock through anchors and `at_game`),
  router tests for the three routes, `test_story_join.py` /
  `test_story_render_sfx.py` / `test_story_apply_edits.py` for the option
  (`sfx=False` skips `_with_sfx`; `whoosh=None`; apply-edits threads it),
  join-map round-trip with the new option; apply-edits re-renders a round
  whose `sfx_baked` disagrees with the map.
- Web: `sfxEdits.test.ts`, `mixSchedule.test.ts` (+scheduleSfxFrom),
  `editKeys.test.ts` (+copy/paste), `regions.test.ts` (muted level),
  `editHistory.test.ts` (fourth part). `tsc -b` clean.
- Hand check on the PC after deploy: re-join `joined_2026-11-26` with
  `--sfx narration`, confirm the lane seeds every ka-ching where it was, mute
  one, delete one, paste one, export, and listen to `narrated.mp4`.

## 8. Left to the builder

- Exact lane drawing of a selected/dragged cue; the clipboard's in-memory
  shape; debounce delays (follow the take gain's 300 ms).
- Whether to add the optional "strip" path (6.3.1), with its fallback.
- Where `sfx_mode` is computed for non-joined targets (always "baked").
- Test fixture shape for the v3 map used by the seeding tests (reuse
  `tests/fixtures/chapter_edits_golden.json` if it fits).

## Decisions log

| # | Decision | Why | Who | When |
|---|---|---|---|---|
| S1 | S / Ctrl+S splits a selected take; Delete does not remove one | takes are not undoable | Claude (call) | 2026-12-01 |
| S2 | Region mute is a `muted` flag, not level 0 | keeps the level like a take's gain | Claude (call) | 2026-12-01 |
| S3 | Sounds move to the narration session via a join option, seeded from the map | instant edits + preview; untouched videos unchanged | owner picked approach 2 | 2026-12-01 |
| S4 | SFX join the game bus after region levels, before the duck | a muted region keeps its ka-ching; ducking as before | Claude (call) | 2026-12-01 |
| S5 | Whooshes anchor to the game they open | they must follow a re-join like kills do | Claude (call) | 2026-12-01 |
| S6 | "Add at playhead" buttons per kind | copy/paste alone cannot add a kind the video never had | Claude (call) | 2026-12-01 |
| S7 | `StoryPlan.sfx_baked` drives a forced re-render of mismatched rounds | apply-edits only re-renders touched rounds; otherwise baked sounds double | Claude (call, builder check) | 2026-12-01 |
| S8 | Seed from the story plans, not the map's rounded times; hook pieces too | 0.1 s rounding and slow-mo chapters would misplace cues; play-mode hooks keep their sounds | Claude (call, builder check) | 2026-12-01 |
| S9 | `sfx_seen` keys: seed only unseen events, also after a relock | deletions stay deleted, new kills still get a cue | Claude (call, builder check) | 2026-12-01 |
| S10 | Export still needs a take; level judged by ear on the hand check | SFX-only exports are not the use; loudnorm makes byte-equal impossible | Claude (call, builder check) | 2026-12-01 |
