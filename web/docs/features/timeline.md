# Narration timeline (`components/narration/timeline/`)

The zoomable timeline under the video on `/narrate/:kind/:key`
([`narration.md`](./narration.md)). Spec:
[`spec-narration-v2.md`](../../../docs/specs/spec-narration-v2.md) §4.3.

```
ruler      0:00 ........ 2:00 ........ 4:00 ........      [−] [+] [fit]
frames     [▒▒▒][▒▒▒][▒▒▒][▒▒▒][▒▒▒][▒▒▒][▒▒▒][▒▒▒]
markers    |Xayah 5/0/2 · The opening   |subscribe   |Yunara …     (top row)
           |X1 The opening starts …  |X1 we…  |K1 …              (cues)
takes      ▐▔▔waveform▔▔▌  ▐▔▔▌   ▐▔▔▔▔▔▔▔▔▌   (grey = muted)
game       ▁▂▃▅▆▅▃▂▁▂▃▅ with dips under the takes, [25%] regions
                     ▲ playhead
```

## Lanes

| Lane    | Shows                                                                                                                                                                                                                                | Click / drag                                        |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------- |
| ruler   | a labelled tick every 1–300 s (≥ 80 px apart), minor ticks between                                                                                                                                                                   | click or drag = seek / scrub                        |
| frames  | one video frame per `every_s`; zoomed out only every n-th frame, zoomed in a frame repeats across its span                                                                                                                           | click = seek                                        |
| video (chapters) | joined videos with a v3 map: the frames lane and the chapters lane are ONE lane (owner 2026-11-30: frames alone could not be clicked to split) — the frames sit under the chapter blocks. A finished intro (`story-join --intro`, `HookView.intro`; with an older API: no picks, no edits, intro > 0, `lib/hookTrack.ts` `fixedIntroOf`) is a locked `intro` block at 0:00: no hook lane and nothing slides (before, the page read the intro as a deleted hook and slid every lane 17.9 s left of the playhead) |  |
| sfx | under the video lane: one tick per sound effect, labelled when there is room — green ka-ching on owner kills, red death sting on owner deaths, grey whoosh on each swipe. Baked mode (`SessionView.sfx_mode`): where the render put them (chapter events, `story/render.py`; `story/join.py`), read only, follows the chapter edits. Narration mode (`story-join --sfx narration`): the session's cues (`session.sfx`, mp4 seconds like the takes), selected = thick tick with a white outline, muted = faded, red = its footage was removed by the re-join (`sfx_over_removed`). New effects (a gong) = one entry in `lib/sfxCues.ts` `SFX` and one in the API library | baked: click = seek; narration: click a tick = select, drag it = move (saved on release), click elsewhere = deselect + seek |
| chapters | joined videos with a v3 map, in place of the markers lane: one block per chapter piece as it will render (see [CHAPTERS lane](#chapters-lane-joined-videos-with-a-v3-map)); under the blocks one row of game starts, inserts and cues | click a block = select + seek; drag an edge = trim / extend |
| markers | top row: game starts (accent, plus a hairline through every lane, tagged `game N` at the bottom), chapters, inserts (dashed); bottom row: cues. Markers at the same second merge into one label; a label is cut where the next one starts, full text in the tooltip | click a marker = seek to it; click elsewhere = seek |
| takes   | one block per take at its effective start (`start_s + offset_s`): waveform, blue border, green border = has camera, grey = muted, white outline = selected                                                                           | see below                                           |
| game    | the video's own audio as the mix will play it: faint = original, solid = after game level, regions and the duck dip; blue band = a take is speaking; amber = level regions                                                           | see below                                           |

## Zoom and pan

- **wheel** pans (vertical or horizontal wheel), **ctrl/⌘ + wheel** zooms
  around the cursor; the page does not scroll while the pointer is over the
  lanes.
- **−** / **+** zoom around the playhead (or the middle when it is out of
  view); **fit** shows the whole video and follows the panel width.
- While the video plays and you are zoomed in, the view pages forward once
  the playhead passes 90% of the width (fit mode stays fit).
- Zoom range: whole video … 400 px per second.

## Takes

- **click** = select only (no seek, no play); **play from here** in the take
  panel seeks to its start and plays it with the video.
- **drag the body** = nudge: the label shows the change (`+0.4 s`); one
  `PATCH .../takes/{id}` with `offset_s` on release. Limited to ±3 s and to
  not starting before 0:00.
- **drag an edge of the selected take** = trim: the label shows the new
  length; one `PATCH` with `start_s, media_in_s, duration_s` on release.
  Dragging back out restores trimmed audio, up to the end of the decoded
  recording. Minimum 0.3 s.
- While dragging, the block is a local draft; nothing is sent until release.
  The edit then shows at once (optimistic) and rolls back if the API refuses.
- Gain, mute, split at the playhead, nudge reset and delete live in the
  **take** panel on the right (`TakeInspector`).
- A take in `SessionView.over_removed` (its anchor resolves nowhere after a
  re-join: chapter dropped or that footage trimmed away) is drawn red, with
  "this take is over footage the re-join removed: move, re-record or delete
  it" in its tooltip and in the take panel (`lib/takeEdits.ts`
  `OVER_REMOVED_NOTE`, `overRemovedIds`).
- While recording the lanes ignore the pointer.

## Hook lane (joined videos with a v2 map)

`HookLane.tsx` draws the hook as a track: clips at their `at_s`, empty space
between them; while a clip is dragged `HookLane` draws its ghost at the drop
position (snapped). `HookPreviewLine.tsx` is the line under the timeline: the
intro and video length as they will be, and where the playhead plays from.
Rules (maths in `lib/hookTrack.ts`): an edge drag trims or extends (extend eats
empty space, then pushes later clips; edge handles sit inside the clip); a body
drag moves, snapping to neighbours and dropping before/after a clip by half;
Delete / Backspace deletes and leaves space; S (or Ctrl+S) splits at the playhead
(pieces at least 2 s); Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y undo and redo (the page's
one history, shared with the chapters). One selection across lanes. Shortcuts
are ignored while typing or recording (`lib/editKeys.ts`).
Markers and frames shift by `(track_end - n * 0.5) - rendered_intro`. Usage:
[`narration.md`](./narration.md).

## CHAPTERS lane (joined videos with a v3 map)

`ChaptersLane.tsx` replaces the markers lane when `GET .../chapters` answers
`editable: true` (spec `spec-clip-edits-phase2.md` §4.4, §4.5). Rules are the
pure mirror `lib/chapterEdits.ts`; the lane only draws and calls back.

```
chapters  [The opening ······|/////|][p01 ▌▌|][p02 ▌][The end (lock)]
          game 2 · cue · cue                       (row under the blocks)
```

- **Blocks**: one per kept piece (`bodyLayout`), title, kill (green) and death
  (red) ticks, the net offsets bottom right, orange outline = not rendered yet
  (`pending`), white outline = selected. Dropped pieces are not drawn (the
  storyboard lists them struck through with **restore**). Hatched ranges are
  footage the mp4 does not have yet, labelled "renders on apply".
- **Drag an edge** = trim / extend: 0.1 s steps, Shift 0.5 s; window
  listeners, a local draft (the lane ripples live) and one `PUT .../chapters`
  on release. Each step runs `clampChapter`: neighbours (0.5 s), the
  recording ("no more footage"), 2 s minimum, hook clips ("a hook clip uses
  this part"). The opening's start and the ending's end only move outward:
  an inward drag shows a lock on that edge and the note "the opening keeps its
  start" / "the ending keeps its end".
- **Keys** (selected chapter, never while typing or recording): Delete /
  Backspace drops it (refusals such as "remove it from the hook first" show in
  the error line), Escape deselects, S (or Ctrl+S) splits at the playhead (always
  `preventDefault`; a playhead outside the chapter gives "the playhead is
  outside this chapter" and changes nothing). Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y
  undo / redo across hook and chapter changes alike (`lib/editHistory.ts`:
  one history of `{picks, chapters}`, each step saves only the part it
  changes).
- Selecting a chapter clears the hook / take / region selection and vice
  versa.
- **Ripple (D20)**: with pending edits the ruler ends at the new length
  (the header shows "→ m:ss after apply"), game markers, cues and frames
  follow their footage (`markerLaneS`, `bodyTimeOf`; footage trimmed away is
  not drawn) and every lane click seeks through the edits. Takes and game
  audio stay in mp4 seconds (anchors come with the re-join). A faint second
  playhead over the lane shows where the video is on the edited body.
- **Preview** (`hooks/useBodyPreview.ts`, decisions in `lib/bodyPreview.ts`):
  the lane is a list of segments; while playing, trimmed-away footage is
  skipped by a seek and a hatched range is a hold: the video pauses (silent)
  on the piece's nearest rendered frame for the range's length, then plays
  on. A click in a hatched range holds there. Recording that would start in
  a hold is refused, and a take running into one stops there, with the note
  "renders on apply: no recording over footage the video does not have yet".
- **Read only (v2 map)**: the markers lane stays as it was and the header says
  "chapters: re-join on master to edit chapters".
- **Stale (409)**: the error line under the timeline offers **rebase** and
  **discard**. Rebase (`hooks/useEditsRebase.ts`, `POST .../edits/rebase`)
  keeps the hook clips and chapter changes whose chapters still resolve,
  refreshes the hook and chapters views from the answer, records one history
  step and shows "rebased: N kept, M left out" with the left-out list behind a
  toggle.

## Game-audio regions

- **drag on empty lane** = new region at 50%; it stops at its neighbours so
  regions never overlap.
- **drag a region edge** = resize (between its neighbours and the video,
  minimum 0.2 s).
- **click a region** = select it and step its level 100% → 50% → 25% → 10% →
  0% → 100% (other levels step to the next one below; 10% is "game barely
  there while I talk", owner 2026-11-30).
- **Delete / Backspace** removes the selected region, **S** (or **Ctrl+S**) splits it at
  the playhead into two of the same level (so one half can change; refused
  within 0.2 s of an edge), **Escape** deselects (not while typing in a field
  or recording). Selecting a take, hook clip or chapter drops the region
  selection, so one key acts on one thing.
- Every change sends the whole list (`PUT .../game-regions`), optimistic, and
  is one step of the page's undo history (**Ctrl+Z** / **Ctrl+Shift+Z** /
  **Ctrl+Y**, shared with the hook and chapters). A relock that moves the
  regions replaces the history's current list rather than adding a step.
- Regions are clamped to the video's end, both as drawn and when saved;
  any left shorter than 0.2 s are dropped (`lib/regions.ts`). A positive
  shift-relock or a shorter re-render can otherwise leave them past the end.
- The selection lives in the page (`selectedRegionId`), like the takes and
  chapters, so the region panel (`RegionInspector`: level slider, mute /
  unmute with the level kept, split, delete) and the lane agree. A muted
  region draws "muted" and faded; the preview and the export play it silent.

## SFX cues (narration mode)

- The page owns the cues (`session.sfx`); the lane only draws and reports
  pointer work (`onSelect`, `onMove`). Keys are the page's `useSfxKeys`:
  **Delete / Backspace** removes the selected cue, **Ctrl+C** keeps its kind
  and volume, **Ctrl+V** pastes one at the playhead (and selects it; works
  with nothing selected), **Escape** deselects. No S: a cue has no length.
- Every change sends the whole list (`PUT .../sfx`), optimistic, and is one
  step of the page's undo history (a fourth part next to picks, chapters
  and regions). A relock replaces the history's current list.
- A moved or pasted cue loses its anchor; the API re-anchors it where it
  now sits, so the next re-join carries it with its footage.

## Rendering

Only `Timeline` (and the playhead) re-renders every frame while the video
plays: it reads the playhead itself (`usePlayhead`), the page does not. The
viewport is memoised and every lane is `React.memo`, so the canvases redraw
only when the viewport or their data changes (a page flip while following
the playhead is one redraw). The take panel reads the playhead on its own
for "split at playhead".

## Data sources

| Data           | From                                                                                                                                                                                                                        |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| frames         | `GET .../frames` → `{sprite_url, every_s, tile_w, tile_h, cols, count}`; the API renders the JPEG sprite once per video (first load takes a few seconds: "rendering frames…")                                               |
| game peaks     | `GET .../peaks` → `{rate_hz, peaks}` once per video; drawn normalised to the loudest moment                                                                                                                                 |
| markers        | `SessionView.markers`: the target's chapters / game starts / inserts plus `<narration>/cues.json`                                                                                                                           |
| (re-render)    | a successful relock invalidates the `frames` and `peaks` queries, so a re-rendered video redraws both                                                                                                                       |
| take waveforms | each take's `.webm` fetched and decoded in the browser (`useTakeBuffers`) with the page's `AudioContext`, which the browser only allows after the first click or key press; reduced to a 200 Hz envelope once per recording |

## Code map

| File                 | Job                                                                                                 |
| -------------------- | --------------------------------------------------------------------------------------------------- |
| `Timeline.tsx`       | viewport state (fit / zoom / scroll), wheel, toolbar, follow-the-playhead, label gutter, lane stack |
| `Ruler.tsx`          | ticks + labels, scrub                                                                               |
| `FrameStripLane.tsx` | sprite tiles in view                                                                                |
| `MarkersLane.tsx`    | two marker rows, merged labels (`MarkerRow`, `groups` reused by the CHAPTERS lane)                  |
| `ChaptersLane.tsx`   | chapter pieces, edge drags with lock, ticks, hatched ranges, drop / split keys, sub-marker row      |
| `TakesLane.tsx`      | take blocks, waveform envelopes per recording                                                       |
| `TakeBlock.tsx`      | one take: canvas waveform (visible part only), nudge / trim drag, red when `over_removed`           |
| `GameAudioLane.tsx`  | canvas peaks as mixed, regions and their drags, Delete key (selection from the page)                |
| `SfxLane.tsx`        | sfx ticks: read only in baked mode; select and drag in narration mode                               |
| `HookLane.tsx`       | hook clips on the track, edge / body drags, split, delete                                           |
| `HookPreviewLine.tsx` | intro / video-length / playhead line under the timeline (the drop ghost lives in `HookLane`)      |
| `Playhead.tsx`       | the playhead line                                                                                   |
| `lane.ts`            | lane heights, pointer x, canvas sizing / mirror bars                                                |

Pure maths lives in `src/lib/` (`timeline.ts`, `takeEdits.ts`, `waveform.ts`,
`mixSchedule.ts`, `hookTrack.ts`, `chapterEdits.ts`, `bodyPreview.ts`,
`editHistory.ts`, `editKeys.ts`, all unit-tested); the lanes only draw a `Viewport` and call
back.
