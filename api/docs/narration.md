# Narration API

Voice (and optional camera) over a finished video, edited as takes on a
timeline, exported to `narrated.mp4`. Code: `src/ai_video_editor/narration/`
(pure take math in `edits.py`, ffmpeg argv in `mix.py`, use-cases in
`service.py`), routes in `routers/narration.py`. Web page and usage:
`web/docs/features/narration.md`. Design: `docs/specs/spec-narration-v2.md`.
All times are video seconds. `{kind}/{key}` names the video (`story/<round>`,
`joined/<stem>`).

## Data model (`narration/models.py`)

- **Take**: `id`, `start_s`, `duration_s`, `media` (file in `takes/`),
  `has_camera`, `created_at`; v2: `media_in_s` (where in the recording it
  plays from), `offset_s` (nudge, -3..3), `gain` (0..4], `muted`. Effective
  start = `start_s + offset_s`. Minimum length 0.3 s. `anchor` (joined
  videos with a v3 map, else null): see Take anchors.
- **AudioMix**: `narration_gain` (1.0), `duck_threshold` (0.02), `duck_ratio`
  (8, 1..20), `duck_attack_ms` (20), `duck_release_ms` (400), `game_gain`
  (1.0, 0..2).
- **GameAudioRegion**: `id`, `start_s`, `end_s`, `level` 0..2.
- **CameraRegion**: `id`, `start_s`, `end_s`, `box` (CameraBox).
- **CameraBox**: `enabled`, `width_frac` (0.08..0.5), `x`, `y` (frame
  fractions, top-left; None = game profile default), `rounded`.
- **NarrationSession**: `target`, `game`, `video_fingerprint`, `takes`,
  `camera`, `mix`, `game_regions`, `camera_regions`, `pinned_intro_s` (the
  video's intro length when the first take was recorded or at the last relock).
- `SessionView` (every session route returns it): `session`, `video_url`,
  `game`, `stale`, `camera_px`, `default_camera_px`, `export_url`,
  `narration_url`, `suggested_shift_s`, `markers`, `over_removed` (take ids
  whose anchor no longer resolves in the current map). `video_url` ends in
  `?v=<size>-<mtime_ns>` (the current fingerprint), so a re-join that rewrites
  the mp4 under the same name changes the URL and the browser fetches the new
  render instead of its cached copy.

Stale = the video file's fingerprint (size + mtime_ns) differs from
`session.video_fingerprint`. `suggested_shift_s` = current `intro_s` minus
`pinned_intro_s` (None when equal or unknown).

## Routes (prefix `/narration/{kind}/{key}`)

Unknown kind or key: 404; bad characters in kind/key: 422 (all routes).

| Method, path | Body / query | Returns | Errors |
|---|---|---|---|
| GET `` | | SessionView (creates an empty session on first call) | |
| GET `/frames` | | FrameStrip (sprite JPEG, cached) | 500 |
| GET `/peaks` | | Peaks (game-audio loudness, cached) | 500 |
| GET `/markers` | | Marker list (target markers + `cues.json`), by time | |
| POST `/takes` | raw `video/webm` or `audio/webm`; query `start_s`, `duration_s`, `has_camera`, `replace` (default true) | Take | 415 type, 413 over 500 MB, 422 (`start_s` < 0, `duration_s` ≤ 0 or < 0.3 s) |
| PATCH `/takes/{id}` | TakeEdit (any of start_s, duration_s, media_in_s, offset_s, gain, muted) | SessionView | 404, 422 (too short, starts before 0) |
| POST `/takes/{id}/split?at_s=` | | SessionView | 404, 422 (within 0.3 s of an end) |
| DELETE `/takes/{id}` | | SessionView | 404 |
| PUT `/camera` | CameraBox | SessionView | |
| PUT `/mix` | AudioMix | SessionView | |
| PUT `/game-regions` | list of GameAudioRegion (replaces all) | SessionView | 422 overlap, or a region with `end_s <= start_s` |
| PUT `/camera-regions` | list of CameraRegion (replaces all) | SessionView | 422 overlap |
| POST `/relock` | `{shift_s}` (optional, default 0) | SessionView | |
| GET `/hook` | | HookView: the hook track (saved edits if any, else what is rendered); each pick carries `rendered_rec_start_s` / `rendered_rec_end_s` (what the mp4 shows, null for a new piece) | 404 no hook data (not a joined video, or a map older than v2), 422 unreadable edits file |
| PUT `/hook` | `{picks, mode?, title?}` (whole list) | HookView | 404, 409 stale (re-joined since: "discard or rebase"), 422 bad picks or an unreadable edits file |
| DELETE `/hook` | | HookView (hook back to rendered; chapter edits stay, the file goes when nothing is left; a stale or unreadable file is removed whole) | 404 |
| GET `/chapters` | | ChaptersView: per game the chapter pieces with the saved edits applied, limits, protection, `in_hook`, `gained`; `change_count` (a split counts once); a v2 map gives `editable: false` and `note` | 404 as `/hook`, 422 unreadable edits file |
| PUT `/chapters` | `{chapters: {round: [EditChapter...]}}` (whole part) | ChaptersView (values clamped); keeps the hook part | 404, 409 stale, 422 bad entry (the message names the id or the rule) or a v2 map (`note`) |
| DELETE `/chapters` | | ChaptersView (chapter edits discarded; hook edits stay) | 404, 409 stale |
| POST `/edits/rebase` | | `{hook: HookView, chapters: ChaptersView, kept, dropped: [{kind: "hook"\|"chapter", id, round, reason}]}`: the edits file carried over to the current join (see Chapter edits, Rebase) | 404 no hook data or "no edits file", 422 unreadable edits file |
| GET `/storyboard` | | games and chapters (`id`, kind, game-clock window, `video_start_s`, kill/death times, `in_hook`, `has_hook_window`, `hook_len_s`) plus the hook view and `chapters` (the ChaptersView) | 404, 422 unreadable edits file |
| POST `/export` | `{force}` (optional) | `{job_id}` (job type `narration_export`) | 422 no takes or all takes muted (muted takes are left out of the export), 409 stale unless forced |

Marker kinds: `chapter`, `game`, `cue`, `insert`.

## Files on disk (`<target.work_dir>/narration/`)

- `session.json`: the NarrationSession (written atomically).
- `takes/<id>.webm`: recordings. Split halves share one file; it is deleted
  when no take plays from it any more.
- `cache/frames-<fp>.jpg` + `.json`: frame-strip sprite and its grid;
  `cache/peaks-<fp>.json`: `{rate_hz, peaks}`. `<fp>` is the video fingerprint.
- `cues.json` (optional, hand-written): `[{"at_s": 12.5, "label": "..."}]`;
  shown as `cue` markers (label cut to 80 chars); a missing or invalid file
  is ignored.
- `narrated.mp4`: the export. Story: `story/<round>/narration/`; joined:
  `story/_joined/<key>/narration/`.

## Punch-in (record over)

A new take replaces what it covers (`replace=true`), compared on effective
time: older takes under it are trimmed at the head or tail (`start_s` and
`media_in_s` advance), dropped when fully covered, or split in two (the tail
gets a new id) when the new take sits inside one. Takes outside it are
untouched. `replace=false` just appends.

## Mix recipe (`mix.py`)

Input 0 is the video, take k is input k. Each take: `atrim=start=media_in_s:
duration=duration_s`, `volume=gain`, stereo, `adelay` to its effective start.
Takes are summed (`amix`, no normalising), times `narration_gain`, then split
into the voice and a sidechain key. Game audio: `volume=game_gain`, then per
region `volume=level` with `enable='between(t,start,end)'`. The game is
ducked by `sidechaincompress` (threshold, ratio, attack, release) keyed on
the voice (padded so the game is not cut when the voice ends), then summed
with the voice.

Camera: each camera take is cut at every camera-region edge inside it
(`camera_windows.py`); a piece uses its region's box, or the session camera
when none; pieces whose box is not `enabled` are skipped, pieces under 0.05 s
dropped. Each piece is overlaid only while it lasts, corners rounded if
`rounded`. Without camera windows the video stream is copied.

## Relock

`POST /relock` accepts the video as it is now: new fingerprint, new
`pinned_intro_s`. With `shift_s`, every take `start_s` and every region moves
by it first (clamped at 0; regions ending before 0 are dropped). The page
offers `suggested_shift_s` when a re-render lengthened the intro. On a joined
video with a v3 map, anchored takes ignore `shift_s` and go to their anchor
instead (Take anchors); regions and takes without an anchor still take the
uniform shift. Story rounds and v1/v2 maps: uniform shift only, as before.

## Take anchors (joined videos, v3 map)

Spec: `docs/specs/spec-clip-edits-phase2.md` §4.8. Code: `narration/anchors.py`
(pure), `service.py` (backfill, relock). Each take remembers the footage its
`start_s` sits on, so a re-join that moves, splits, trims or drops chapters
relocks every take onto its own footage.

- `TakeAnchor`: `{chapter_id, offset_s, hook, round, rec_s}`. A chapter
  anchor: `chapter_id` = the chapter's map id, `offset_s` = seconds after its
  `video_start_s`, `rec_s` = the recording second of that point
  (`rec_start_s + offset_s`). A hook anchor (`hook: true`): `chapter_id` =
  the hook pick id, `offset_s` into its piece, `rec_s` null. A take over a
  card, a swipe, the outro or past the end has no anchor (`null`).
- When: a new take (and a take moved, split or trimmed by a punch-in) is
  anchored on the current map. Loading a session backfills takes without an
  anchor from the current map, saved once, only when the session is not
  stale (an old video's takes would anchor to the wrong footage).
- Relock places each anchored take (other fields kept) at, first match wins:
  hook: the pick with that id at the same offset (inside its piece); chapter:
  the chapter with that id at `rec_s - rec_start_s` (the same footage even if
  its start moved) → the chapter of the same round whose recording window
  holds `rec_s` (a split piece, or a chapter whose id changed because its
  start was trimmed) → none. A placed take is re-anchored on the new map.
- `over_removed`: anchored takes that resolve nowhere (chapter dropped, or
  that footage trimmed away; also a hook pick removed). They keep their
  `start_s` and old anchor, so they stay flagged until moved (PATCH
  `start_s` re-anchors), re-recorded or deleted. The view computes it on
  every read, so before a relock it previews what the re-join removed.
- A dropped chapter whose footage a neighbour now covers (extended into it)
  resolves to the neighbour by `rec_s`: the footage is still in the video.

## Targets (`narration/targets.py`)

`NarrationTarget` protocol: `kind`, `video_path(key)`, `work_dir(key)`,
`game(key)`, `video_url(key)`, `list_keys()`, `intro_s(key)` (length before
the first game, None if unknown), `markers(key)` (landmarks for the
timeline). Mixin `TargetDefaults` supplies `intro_s` = None and `markers` =
[]; override what the target knows. Register with `register_target`
(duplicate kind raises). Shipped: `story` (round chapters as markers) and
`joined` (games, chapters, inserts and `intro_s` from `<key>.join.json`).
Stores implement `NarrationStore` (`store.py`); routes get the store and
exporter through FastAPI dependencies so tests can swap them.

## MCP tools (`mcp/`)

- `narration_session`: read the session (takes, mix, regions, markers, stale).
- `narration_status`: older alias of `narration_session`.
- `narration_edit_take`: trim / move / nudge / gain / mute one take.
- `narration_split_take`: cut a take in two.
- `narration_delete_take`: delete a take.
- `narration_remove_take`: older alias of `narration_delete_take`.
- `narration_set_mix`: voice gain, game gain, duck ratio.
- `narration_set_game_regions`: replace the game-audio regions.
- `narration_set_camera`: show/hide and place the camera box.
- `narration_set_camera_regions`: replace the camera regions.
- `narration_relock`: accept the video, optionally shifting takes.
- `narration_export`: mix to `narrated.mp4` (waits for the job).

- `hook_picks_get` / `hook_picks_set` / `hook_picks_reset`: read, replace, discard the hook track of a joined video.
- `chapter_edits_get` / `chapter_edits_set`: read and replace the body chapter edits of a joined video (`{}` discards them).
- `edits_rebase`: after a 409, carry the saved hook and chapter edits over to the current join; returns what was left out.
- `storyboard_get`: the video as games and chapters (chapter ids for picks).
- `story_join(apply_edits="<stem>", force_edits=)`: applies the saved hook edits (PC after `story-pull`, or laptop).

Recording is browser-only (microphone).

## Polish (`story/polish/`, `story-polish`)

Captions and effects on a narrated export, from a typed op list the owner
approved (vault: Narration.md "After the narrated export": he picks each
effect). One code path for the CLI, the route and the MCP tool:

- CLI `story-polish <stem> --ops ops.json [--out PATH] [--dry-run]`
  (`--dry-run` prints `N items, M states, K cues, zooms: …` and renders nothing).
- Route `POST /story/{stem}/polish` body `{"ops": [...]}` → job (`story_polish`),
  422 for a reserved or invalid op with the reason.
- MCP `story_polish(stem, ops)`: posts and waits for the job.

Ops (`polish/ops.py`, times in video seconds): `caption_words {from_s, until_s,
fixes}` (white Impact, one word at a time, just above the ability bar, from
`narration/transcript.json`), `label {text, at_s, until_s, color, size=70}` (gold tag at
the top; a long note at a smaller `size` wraps within 1700 px), `zoom_hold {at_s, until_s, crop}` (5 s punch-in), `item_pop {item,
at_s, until_s?, kaching}` (icon from the Data Dragon cache, top centre, never the
shop), `sticker {image?, emoji, at_s, until_s, size_px, alpha?, x?, y?}` (the side-eye dog
`stickers/side_eye_dog.png` or an emoji, fades in and out; `x`/`y` place it,
default centred), `wasted {at_s, until_s?, text, sound?, volume}` (GTA-style
death: the window goes grey, red WASTED 0.3 s in, the `wasted` library sound;
owner: once or twice a video, on his own deaths), `attribution {text, at_s, until_s, second_text?, second_at_s?,
gong}` (quote source after the last word), `sfx_at {name, at_s, volume}`
(`<workspace>/sfx/<name>.wav`, hit from the sidecar), `end_card_lp {start, now,
gm, chall, at_s, until_s?}` (LP thermometer). `game_level` and `duck` are
reserved until the re-mix from the stems is built (the stems exist since
Phase 1; the re-mix is not).

Render (`polish/render.py`): PIL draws every op as a timed image; the timeline
is cut into states (one PNG per distinct visible set), played through the
concat demuxer into a qtrle layer at 30 fps; zoom clips are cut from the
source and the text is overlaid last so captions survive a zoom; audio is the
export's own track plus the cues through `amix` and `alimiter` only (no
loudnorm, no EQ, owner 2026-12-02); final pass overlays the layer at CFR 30
with `settings.ffmpeg_video_codec`. Files: `narration/polished.mp4`,
`narration/ops.json` (the plan as rendered), `narration/polish_work/`.
Transcript shape: records `{take, s, e, text, words:[{w, s, e}]}`, timeline
seconds (`start_s + offset_s + (media_t - media_in_s)` of each take). Its producer
is `narration-transcribe <stem>` (below), run by the export itself.
`story-polish` pushes stage `polished` (`polished.mp4` + `ops.json`) when it
renders to the default path (`--no-publish` skips; `--out` never publishes).
Archive the result with `finished-publish <stem> --polished`.

## Stems, transcript and publishing (spec-every-stage-travels, Phase 1)

The API's exporter is `narration/publish.export_and_publish`:

1. `export_narration(..., stems=NARRATION_STEMS)` writes `narrated.mp4`, then
   `narration/stems/voice.m4a` (the takes with their gain and `narration_gain`,
   delayed to their seconds; `mix.voice_stem_cmd`), `stems/game.m4a` (the video's
   audio with `game_gain` and the region levels; no SFX, no duck;
   `mix.game_stem_cmd`) and `stems/cues.json` (`{mode, cues: [{id, kind, file,
   at_s, hit_s, volume, muted}]}`, every lane cue, muted ones too). A failed stem
   is logged and leaves `narrated.mp4` in place. The SFX sheet lives under
   `stems/` because `narration/cues.json` is the owner's cue markers.
2. `narration-transcribe <stem>` (`NARRATION_AUTO_TRANSCRIBE`): local
   faster-whisper on each unmuted take (word timestamps, VAD, a League vocabulary
   prompt, `WHISPER_DEVICE` = cuda on the PC), only the words inside the take's
   trimmed window, mapped onto the timeline. Writes `narration/transcript.json`.
   Never a cloud backend. Run it by hand after changing takes without exporting.
3. `video-push <stem> --stage narration` (`VIDEO_AUTO_PUBLISH`): session, cue
   markers, transcript, export, stems and the session's takes go to
   `videos/<stem>/narration/`, the ledger to the data repo.

Steps 2 and 3 never fail the export job; their outcome is in the API log. On
the other machine: `video-pull <stem>` (`--stage narration` for just this one).

## Applying hook edits on the PC

The laptop publishes with `uv run story-push <joined-stem>` (from `api/`); the PC
runs `uv run story-pull <joined-stem>`, edits the hook, then
`uv run story-join --apply-edits <joined-stem>`, then `uv run story-push <joined-stem>`
so the repo holds the applied state. Only story JSON travels through
the private `ai-video-editor-data` repo (see `story/data_sync.py`), never renders.
`--apply-edits` renders every round in the map whose `story/<round>/story.mp4` is
missing on this machine (`rendering <round> (no story.mp4 on this machine)`), so
the first apply renders every game once; later applies render only touched games.
A pull that changes a round's plan writes `story/<round>/story.stale`, which makes
the next apply re-render that round. `story-pull` refuses while unapplied local
edits differ from the repo's.
`--dry-run` on push and pull lists the files and touches nothing.

## Hook clip edits (joined videos)

Spec: `docs/specs/spec-clip-edits.md`. The owner edits the hook on the PC page;
the browser renders nothing (the PC applies the edits). Code: `story/hook_edits.py` (file + track maths),
`narration/hook_service.py` (use-cases), `story/apply_edits.py`.

A join made with an intro (`story-join --intro <mp4>`, map `options.intro`)
has no hook clips: its hook block is empty (play mode), the lane shows nothing
to edit, and `--apply-edits` re-joins with the same intro (any hook clip edits
are ignored and said so; chapter edits apply). The intro path is
WORKSPACE-relative when the file lives there; a machine without the file
refuses to apply.

- File: `WORKSPACE/story/<stem>.edits.json`, written atomically:
  `{schema_version, video, base_digest, hook: {mode, title, picks}}`. A pick is
  `{id, chapter_id, at_s, start_s, end_s}`: `at_s` = where it sits on the
  hook track (swipes not counted); `start_s` / `end_s` are offsets from the
  chapter's base window in recording seconds (`+start_s` = starts earlier,
  `+end_s` = ends later). The same chapter may appear twice (a split), each
  pick with its own `id`. `base_digest` hashes the map's hook ids and base
  windows.
- Track rules: extend eats empty space first, then pushes later clips; trim
  and delete leave empty space; overlaps are pushed later. Empty space is an
  editor thing: the join (either machine) puts the clips back to back in `at_s` order.
- Errors: 404 no hook data (needs a v2 join map with a `hook` block), 409 when
  the map changed since the edits (`stale_edits`; discard with DELETE, rebase
  with POST `/edits/rebase`, or `--force-edits` is passed on apply), 422 for bad picks on PUT (unknown
  `chapter_id`, duplicate pick `id`) and for an unreadable edits file on PUT,
  GET `/hook` and GET `/storyboard`; offsets past the neighbouring chapters
  are clamped, not refused.
- `story-join --apply-edits <stem>` (MCP `story_join(apply_edits=)`).
  Refuses a changed map unless `--force-edits`, and refuses the join flags
  (`--out`, `--title`, `--hook*`, `--outro`, `--music*`, `--subscribe-after`;
  the HTTP route 422s on `rounds`/`hook`/`title`/... with `apply_edits`). One
  managed `extend` request (`source: "clip_edit"`) per chapter whose clip runs
  past its footage; each touched round re-renders once (with plays when its
  chapters carry `play_id`s). The re-join takes the picks, mode and title from
  the edits file and the options (title, subscribe, outro, music start) from
  the map. Offsets are re-based on the base window of the re-rendered chapter
  (an extend moves it), so the new map's base ± folded offsets is exactly what
  was rendered and a second apply with the same offsets adds no extend. It
  refuses (nothing re-joined) when the edits had picks and none resolved. The
  edits file is deleted after. The new map is v2: `hook` block (base windows
  in recording seconds, events, `at_s`, folded offsets) and `hook_rec_*` on
  every chapter with kills or deaths that is long enough for a hook, so
  chapters can be added to the hook later. Joins with a hook now write v3:
  each chapter also carries its `id` (as `chapter_id_of`), its recording
  window `rec_start_s` / `rec_end_s`, `video_end_s` (where its footage ends
  in the mp4, before the next chapter's card) and `split_from`, and each game
  `rec_duration_s` (the source recording's length, null when the VOD is not on
  the machine that joined). v2 maps still load (the new fields are null).
- A join map from before this feature has no hook block: the page shows
  markers only until the laptop re-joins on this branch.

## Chapter edits (joined videos)

Spec: `docs/specs/spec-clip-edits-phase2.md`. The body chapters of each game trim,
extend, split and drop like the hook clips. Code: `story/chapter_edits.py` (pure
rules, mirrored in `web/src/lib/chapterEdits.ts`, both tested against
`api/tests/fixtures/chapter_edits_golden.json`), `narration/chapter_service.py`
(use-cases).

- File: the same `<stem>.edits.json`, `schema_version` 2, gains
  `chapters: {round: [{id, start_s, end_s, dropped, split_from, rec_split_s}]}`.
  Offsets are net from the chapter's window in the map (`+start_s` = starts
  earlier, `+end_s` = ends later); a split's right piece has a new 8-hex `id`,
  `split_from` and `rec_split_s`. A version 1 file reads with no chapter edits.
  Every write keeps the other part (PUT `/hook` keeps `chapters`, PUT
  `/chapters` keeps `hook`); the file is removed only when the hook is the
  rendered one and there are no chapter edits.
- Rules (clamped on PUT, not refused): per game the opening keeps its start and
  the ending keeps its end (outward only, never dropped; after a split the outer
  piece keeps it), edges stop 0.5 s before the next kept chapter and at
  `[0, rec_duration_s]`, every piece at least 2 s, a hook clip's window stays
  inside its chapter. Refused (422): unknown round or id, a protected drop, a
  drop or split the hook uses.
- Needs a v3 join map: for a v3 map `base_digest` also covers every chapter's
  id and recording window (a v2 map keeps the hook-only digest, so old edits
  files are not stale). On a v2 map the view is read only: "re-join on master
  to edit chapters".
- Applied with `story-join --apply-edits <stem>` (`story/apply_edits.py`), on the
  PC after `story-pull`:
  - Refused before any render: chapter edits on a v2 map ("re-join on master to
    edit chapters"), a round the map lacks, a dropped chapter a hook pick uses
    ("remove it from the hook first"; PUT `/hook` refuses such a pick too: "that
    chapter is dropped: restore it first"). Digest mismatch: as for the hook.
  - Each changed chapter becomes ONE managed request in its round's
    `requests.json`: `{"kind": "cut", "at": <game clock inside the chapter>,
    "windows": [[start, end], ...], "split_from": <chapter id>, "source":
    "clip_edit"}`, "the chapter at `at` becomes exactly these windows" (the kept
    pieces, chronological; all dropped = `[]` = the chapter goes). Cuts run last
    in `apply_requests`, after effects; touching pieces stay separate chapters,
    footage outside the old chapter gets its kills and deaths from the timeline,
    a window that runs into another chapter stops 0.5 s short (with a warning).
  - Managed per planner chapter: a chapter an earlier apply already cut (the
    map shows its pieces) gets that Cut's windows rewritten, never a second
    Cut; a chapter that matches the map gets nothing. So applying unchanged
    (re-folded) edits writes nothing and renders nothing. A hook clip that runs
    past a cut piece widens that window instead of adding an `Extend`.
  - Every touched round re-renders once, then the join writes a v3 map with the
    offsets folded in and the edits file is deleted. Split pieces after the
    first have no play id, so their ids are `<round>:<kind>@<start>` (unique by
    start) and they carry `split_from`; a hook pick of a split chapter follows
    the piece that holds its start.
  - Touching pieces split one chapter's kills and deaths: an event exactly on
    the split point belongs to the later piece only (each piece owns
    `[start, end)`, the last one `[start, end]`).
- Rebase (spec §4.9, `story/rebase_edits.py`): POST `/edits/rebase` (MCP
  `edits_rebase`) answers the 409 after a re-join for another reason. It keeps
  every hook pick whose `chapter_id` still has a base window and every chapter
  entry whose id is still a map chapter, or whose `split_from` chain reaches one
  with `rec_split_s` inside it; a piece cut from a left-out piece goes too. What
  is kept is clamped by the save rules one entry at a time, so an entry today's
  rules refuse (a drop the hook now uses, a split too close to an edge) is left
  out alone with the rule as its reason. The file is written against the
  current `base_digest` (removed when nothing differs from the render). No
  silent merge: `dropped` lists each left-out edit with its reason, `kept`
  counts the picks and chapter entries carried over. A v2 map keeps the hook
  and leaves out every chapter entry ("re-join on master to edit chapters").
