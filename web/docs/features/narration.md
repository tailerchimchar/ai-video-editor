# Narration recorder (`/narrate/:kind/:key`)

Talk (and optionally show your camera) over a finished video in as many
takes as you like, edit them on a timeline, then export `narrated.mp4` with
your voice mixed in and the game audio ducked under it.
Specs: [`spec-narration.md`](../../../docs/specs/spec-narration.md) (v1),
[`spec-narration-v2.md`](../../../docs/specs/spec-narration-v2.md) (takes in
pieces, timeline, mix).

Kinds:

- `story`, key = the round folder, e.g.
  `/narrate/story/2026-11-23_2056_zeri_8-7-12`.
- `joined`, key = the story-join file name without `.mp4`, e.g.
  `/narrate/joined/joined_2026-11-26_xayah-kaisa-yunara`. Takes live in
  `WORKSPACE/story/_joined/<key>/narration/`.

## How to use

1. Open the page; allow the microphone (and camera, if you turn it on).
2. **Wear headphones.** The video's sound plays while you record; speakers
   would bleed into the mic and end up in the take twice.
3. **Record in pieces.** Seek to where you want to start and press **Record**.
   The video plays and the mic records. **Stop** pauses and saves the take,
   pinned to the second it started at. Pausing or seeking the video also ends
   the take (a seek ends it at the pre-seek time so it stays aligned).
4. **Record over a mistake.** Recording over existing takes replaces what the
   new take covers: older takes under it are trimmed, split around it, or
   removed. Nothing outside the new take changes.
5. **Edit on the timeline** under the video (details in
   [`timeline.md`](./timeline.md)):
   - click a take = select it (nothing seeks or plays; the **take** panel's
     **play from here** seeks to its start and plays it with the video);
   - drag a take = nudge it (±3 s, for lip-sync / timing), the label shows
     the change;
   - drag the edges of the selected take = trim it (dragging back out
     restores trimmed audio, up to the end of the recording);
   - the **take** panel on the right: gain, **mute** (a muted take is grey
     and left out of the export), **split at playhead** (playhead inside the
     take, 0.3 s from either end; **S** or **Ctrl+S** does the same, **Escape**
     deselects; Delete stays a button because a removed take cannot be
     undone), the nudge with **reset**, **delete**.
6. **Shape the game audio** on the game lane: drag on empty space to draw a
   region (starts at 50%), click it to step 100% → 50% → 25% → 10% → 0%, drag its
   edges to resize, **S** (or **Ctrl+S**) splits the selected one at the playhead (each
   half keeps the level, then click one), **Delete** removes the selected
   one, **Ctrl+Z** undoes any of it (one history with the hook and chapters).
   The selected region's panel on the right has a **level** slider,
   **mute** / **unmute** (the level is kept, like a take's gain), **split at
   playhead** and **delete**. Regions never overlap (a new one stops at its
   neighbours).
6b. **Sound effects** on the sfx row. Baked mode (the default join): the row
   only shows where the render put the ka-ching, death and whoosh sounds.
   Narration mode (`story-join --sfx narration`, or `--apply-edits <stem>
   --sfx narration` to switch an existing video over; the PC re-renders the
   rounds without the sounds, ~1 min each): the page owns them. The lane
   seeds one cue per render event (exactly where the render had it, slow-mo
   included), then: click a tick = select, drag = move, **Delete** removes,
   **Ctrl+C** / **Ctrl+V** copies it to the playhead (paste works with
   nothing selected too), **Escape** deselects; the **sfx** panel sets the
   volume (in dB, kill seeds at 0.8, death 0.9, whoosh 1.0), **mute**,
   **play** (the sound alone) and **delete**; **add at playhead** places a
   new ka-ching / death / whoosh; **reset to the render's** forgets every
   change. A deleted cue stays deleted after a re-join; new kills from an
   extended chapter still get one. Cues follow their footage like takes
   (anchors); one whose chapter was dropped turns red. The export mixes the
   cues after the region levels and before the duck, so a muted region
   keeps its ka-ching and the sounds duck under the voice as before.
7. **Mix** panel: **voice** (your level), **game** (the game's level outside
   regions), **duck** (how hard the game drops while you talk; 1 = off). The
   game lane draws the result: quieter inside regions, a dip (blue band)
   under every unmuted take. Changes save 300 ms after you stop moving.
8. **Record camera** adds the webcam to the next takes. The camera box over
   the video shows the live preview: drag it to move, drag its top-left
   corner to resize (aspect kept). It saves itself. **Show camera in export**
   decides whether the box appears in `narrated.mp4`; **reset box** returns
   to the game's default spot (League: above the minimap).
9. **Export narrated.mp4** starts a job; a link appears when it finishes.

### Editing the hook (joined videos with a v2 map)

The **hook** lane is a track of clips. Nothing renders on the PC: edits save to
`WORKSPACE/story/<stem>.edits.json` and the laptop applies them.

- **Drag an edge** = trim or extend (extend eats empty space first, then pushes
  the later clips). **Drag the body** = move (snaps to neighbours; drops
  before/after a clip by half; leaves empty space behind).
- **Delete / Backspace** or **x** deletes the clip and leaves empty space.
  **S** (or **Ctrl+S**) splits at the playhead into two pieces of one chapter ("part 1" /
  "part 2", each at least 2 s). **Ctrl+Z** undoes, **Ctrl+Shift+Z** / **Ctrl+Y**
  redoes. Shortcuts never fire while typing in a field or recording a take.
- The **storyboard** panel lists every game's chapters (title, game clock);
  a play chapter outside the hook has **add to the hook** (it lands in the
  first empty space that fits, else at the end of the track).
- The **changes** badge ("N hook changes, M chapter changes · apply on this PC
  ▾") lists both kinds of changes, the commands that apply them on this PC
  (`uv run story-join --apply-edits <stem>` then `uv run story-push <stem>`,
  with **copy**), the edits file path, **close the empty spaces** and **discard
  all changes** (`DELETE .../hook` then `DELETE .../chapters`; one undo step).
- With nothing selected the **storyboard** panel also shows the whole video as
  JSON (open it with its header), read-only until **write**; apply takes
  `hook.picks` only.
- The clip inspector's **as rendered** line is what the mp4 shows: the map's
  base window with the offsets the last apply folded in (`rendered_rec_*`);
  a new piece says "not in the video yet".
- If the hook data cannot be read (a corrupt edits file), the error shows
  under the timeline with **discard**. When the video was re-joined since the
  changes were saved (409) the line says "the video was re-joined since these
  changes: discard or rebase" with **rebase** next to **discard**: rebase keeps
  every hook clip and chapter change whose chapter is still in the video
  (`POST .../edits/rebase`), saves them against the new join and says
  "rebased: N kept, M left out"; click it to see what was left out and why.
  The rebase is one undo step (hook and chapters together).
- Markers and the frame strip slide by `(track_end - n * 0.5) - rendered_intro`
  so an unchanged hook sits exactly on the rendered video. A joined video
  rendered before this feature shows markers only (no hook lane) until the
  laptop re-joins on this branch.

### Editing the chapters (joined videos with a v3 map)

The markers lane becomes the **CHAPTERS** lane: every chapter of every game
trims, extends, splits and drops like a hook clip, with the same keys and the
same undo history ([`timeline.md`](./timeline.md#chapters-lane-joined-videos-with-a-v3-map)).
The edits save in the same `<stem>.edits.json` (`PUT .../chapters`) and are
applied on this PC with `story-join --apply-edits <stem>`.

- **Drag an edge** = trim or extend (0.1 s, Shift 0.5 s). Per game the
  opening keeps its start and the ending keeps its end: they only move
  outward (a lock and the note on an inward drag) and cannot be dropped;
  after a split the outer piece keeps that.
- **Delete / Backspace** drops the selected chapter, **S** (or **Ctrl+S**) splits it at
  the playhead, **Escape** deselects; **Ctrl+Z** / **Ctrl+Shift+Z** /
  **Ctrl+Y** undo and redo hook, chapter and game-region changes in one history.
- The video ripples: a longer chapter pushes everything after it, a shorter
  or dropped one pulls it in, and the ruler shows the new length. Playing
  skips trimmed footage; footage an extend adds is not in the video yet: it
  is hatched ("renders on apply") and the player holds a frame, muted, for
  its length. No recording over it.
- The **storyboard** panel lists each game's chapter pieces with their window
  as edited and what changed ("starts 2 s earlier · ends 3.5 s sooner",
  "split at 4:12"); a dropped one is struck through with **restore**. Its JSON
  write also takes `chapters` (round → edits) and saves them with
  `PUT .../chapters`.
- A v2 map (joined before this feature) keeps the markers lane and says
  "re-join on master to edit chapters"; the hook lane works as before.

If the video was re-rendered after you recorded, the page shows **stale**.
When the API knows how much longer the video got before the games (a new
hook), **shift takes by Δ s and relock** moves every take and region by that
much and relocks. **relock takes** keeps them where they are, **delete all
takes** starts over. Export is refused until you pick one.

On a joined video whose chapters were edited and re-joined, each take
remembers the chapter it starts over and relocks onto the same footage. A
take whose footage the re-join removed (its chapter dropped or trimmed away)
is drawn **red** with "this take is over footage the re-join removed: move,
re-record or delete it" (its tooltip and the take panel) until you move it,
record over it or delete it.

## Editor suggestions (story videos only)

On a `story` video the sidebar shows **editor suggestions**. **Get editor
suggestions** starts the panel job (`POST /api/v1/story/{round}/suggestions`);
the panel polls until the set is `ready`, then lists 3-6 rows: effect kind,
game time, chapter, reason, play score, pop %. Ticking a row calls
`PUT .../suggestions/{id}`. **Apply & re-render** writes the ticked rows as
requests and starts the story render job; when it completes the session, the
videos list and the set refetch, so takes recorded before show the stale
banner. States: none / pending / ready / applied / failed.

There is no "jump there" button: suggestions carry game-clock seconds only, and
the API does not send where each chapter sits in the cut video, so a seek could
not be made reliable. Rows show the game time and chapter number instead.
Sending each chapter's video start from the API would allow the button later.

Files: `types/suggestions.ts`, `api/suggestions.ts` (key
`["suggestions", round]`), `hooks/useSuggestions.ts`,
`components/narration/SuggestionsPanel.tsx`. Backend:
`api/docs/story-suggestions.md`.

## Privacy

Takes (voice and camera) are uploaded only to the local API on this PC and
stored next to the video under `narration/takes/`. Nothing is sent to Drive,
Supabase or any other service.

## Preview

Playing the video plays the whole mix in the browser (Web Audio): the video's
own audio through the game gain and region levels, plus every unmuted take
scheduled at its place, plus (narration mode) every unmuted sfx cue after the
region gain and before the duck, with the game ducked while narration is loud. It
re-schedules on seek, rate change and edits, and the takes are silent while
recording. The browser duck is an approximation; the export is the reference.
`window.__mixPreview` exposes `{scheduled, duck}` for debugging.

## Code map (one job per file)

| File                                         | Job                                                                                      |
| -------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `src/types/narration.ts`                     | mirrors `narration/models.py` + `SessionView`                                            |
| `src/api/narration.ts`                       | the HTTP calls + take / `narrated.mp4` URL builders                                      |
| `src/lib/cameraBox.ts`                       | pure box geometry (fractions, move, aspect-kept resize)                                  |
| `src/lib/timeline.ts`                        | pure viewport maths: px ↔ s, zoom around a point, ticks                                  |
| `src/lib/takeEdits.ts`                       | pure trim / split / nudge / punch-in, mirroring the API                                  |
| `src/lib/waveform.ts`                        | pure peaks: envelope of a decoded take, peaks per pixel column                           |
| `src/lib/mixSchedule.ts`                     | pure: which takes play when, region level at a time                                      |
| `src/lib/regions.ts`                         | pure: clamp game-audio regions to the video's end; split one at the playhead; mute       |
| `src/lib/sfxEdits.ts`                        | pure: add / move / patch / remove / copy-paste sfx cues, clamped to the video            |
| `src/hooks/useSfxLibrary.ts`                 | the sounds the lane can place (`GET /narration/sfx-library`)                             |
| `src/hooks/useSfxBuffers.ts`                 | decode each library sound once for the preview                                           |
| `src/hooks/useSfxKeys.ts`                    | Delete / Ctrl+C / Ctrl+V / Escape for the selected cue; the page's clipboard             |
| `src/components/narration/SfxInspector.tsx`  | the selected cue (volume, mute, play, delete), the add-at-playhead row, the baked note   |
| `src/components/narration/RegionInspector.tsx` | the selected game-audio region: level, mute, split, delete                             |
| `src/lib/hookTrack.ts`                       | pure hook track maths: settle, trim, drop, split, layout, seek, changes                  |
| `src/lib/history.ts`                         | pure undo / redo history                                                                 |
| `src/lib/editHistory.ts`                     | pure: one history of `{picks, chapters}`, which part a step changed, `travel`            |
| `src/lib/editKeys.ts`                        | pure: the editing keys (undo, redo, split, delete, escape, copy, paste) and the typing guard |
| `src/lib/chapterEdits.ts`                    | pure chapter rules (mirror of `story/chapter_edits.py`), body layout, seek, changes text |
| `src/lib/bodyPreview.ts`                     | pure: the edited body as play / hold segments, seeks, what the player does next          |
| `src/hooks/useEditHistory.ts`                | the page's one undo history                                                              |
| `src/hooks/useUndoKeys.ts`                   | Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y for the page                                              |
| `src/hooks/useHookPicks.ts`                  | hook picks query + optimistic save into the shared history, discard                      |
| `src/hooks/useChapterEdits.ts`               | chapters query + rules-first optimistic save (trim, split, drop, restore), discard       |
| `src/hooks/useBodyPreview.ts`                | drives the `<video>` through the edited body: skips trims, holds over extends            |
| `src/hooks/useStoryboard.ts`                 | storyboard query                                                                         |
| `src/components/narration/HookInspector.tsx` | the selected hook clip: game clock, as rendered, offsets, reset, delete                  |
| `src/components/narration/StoryboardPanel.tsx` | chapter list with changes, restore, add to the hook; whole video as JSON (hook picks + chapters on write) |
| `src/components/narration/HookChangesBadge.tsx` | changes badge: hook and chapter changes, apply commands (copy), close spaces, discard all |
| `src/hooks/useMediaStream.ts`                | `getUserMedia` (mic + optional camera)                                                   |
| `src/hooks/useMediaDevices.ts`               | microphone / camera lists                                                                |
| `src/hooks/useMediaRecorder.ts`              | `MediaRecorder` start / stop → WebM `Blob`                                               |
| `src/hooks/useAudioLevel.ts`                 | mic level for the meter                                                                  |
| `src/hooks/useVideoClock.ts`                 | video time / duration / playing                                                          |
| `src/hooks/useVideoDuration.ts`              | video length only (the page does not re-render while playing)                            |
| `src/hooks/usePlayhead.ts`                   | rAF video time for the playhead                                                          |
| `src/hooks/useTakeCapture.ts`                | the record/stop sync rule with the video                                                 |
| `src/hooks/useAudioContext.ts`               | the page's `AudioContext`, made on the first gesture                                     |
| `src/hooks/useMixPreview.ts`                 | Web Audio preview: game audio + every take and sfx cue, ducking and regions; `playSound` |
| `src/hooks/useTakeBuffers.ts`                | fetch + decode each take's media once                                                    |
| `src/hooks/useFrameStrip.ts`, `usePeaks.ts`  | frame sprite + game peaks queries                                                        |
| `src/hooks/useDebouncedDraft.ts`             | slider value shown at once, saved after a pause                                          |
| `src/hooks/useNarrationSession.ts`           | TanStack query + mutations (take edits and regions optimistic)                           |
| `src/hooks/useJob.ts`                        | export job polling                                                                       |
| `src/components/narration/timeline/*`        | the timeline: `Timeline` + one file per lane ([`timeline.md`](./timeline.md))            |
| `src/components/narration/TakeInspector.tsx` | the selected take: gain, mute, split (button or S), nudge, delete                        |
| `src/components/narration/MixPanel.tsx`      | voice / game / duck sliders                                                              |
| `src/components/narration/*` (rest)          | RecordControls, CameraBoxEditor, CameraSettings, ExportPanel, SliderRow, LiveStreamVideo |
| `src/pages/NarrationPage.tsx`                | composes the above; kind/key from the route                                              |

Adding a game or a narratable kind needs no web change: the kind and key come
from the route, the video URL and camera box from the API.
