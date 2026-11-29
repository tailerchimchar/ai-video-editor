# Spec: chapter edits from the narration timeline (clip edits, phase 2)

Status: Specified 2026-11-28 on the PC while the owner was away; to be built on
the laptop (owner rule: code work and tests belong there). Decisions marked
**(R)** are rulings made without the owner; he confirms or overrules them in one
word each before Task 1 starts. Phase 1 is `spec-clip-edits.md` (D1–D33); the
numbering continues here.

Built 2026-11-29 on `feat/clip-edits-phase2` (plan
`docs/plans/2026-11-29-clip-edits-phase2.md`). The owner left D35 to us ("do
what enterprises do"): kept as written. Departures from this spec, all in the
plan's "Controller rulings": apply uses one managed `cut` request per chapter
instead of trim + add_chapter (R1), MCP tools `chapter_edits_get/set` and
`edits_rebase` were added (R2), and the digest covers chapters only for v3 maps
(R3).

## 1. Problem

Phase 1 let the owner split, trim, extend, move and delete the **hook** clips on
the narrate page. The body of the video, the chapters of each game, is still
read-only: the markers lane shows them, the storyboard offers only "add to the
hook". Owner, 2026-11-28, with a screenshot of the body chapters:

> how come i can't split like all of the other clips lol? … basically
> everything should be able to be split, uh trimmed, extended, etc. the
> beginning and end of the audio / video of the gameplay should NOT go. think
> of edge cases.

## 2. Goals

- Every chapter of every game can be **trimmed** (either edge in), **extended**
  (either edge out, into real footage), **split** at the playhead and
  **deleted**, with the same keys, handles, steps and undo history as hook clips.
- The opening and the ending of each game are protected (§4.4).
- The change travels the phase 1 way: an edits file on the PC, applied by
  `story-join --apply-edits` on the PC after `story-pull`, pushed with
  `story-push`; the round re-renders only where it changed.
- Takes survive a re-join by remapping per chapter (D6).

## 3. Non-goals

- Re-ordering chapters or games (D21: stories stay chronological).
- Adding a chapter from footage the plan never picked (`add_chapter` from the
  page) and inserting B-roll: phase 2b.
- Effects, mute ranges, Jev re-rating, rule proposals (phase 3).

## 4. Design

### 4.1 Join map v3 (laptop writes)

`schema_version: 3`. Each `games[].chapters[]` entry gains:

```jsonc
{ "id": "2026-11-26_0235_xayah_5-0-2:early@50.0",   // D14 ids: round:play_id, else round:kind@rec_start_s
  "rec_start_s": 2265.0, "rec_end_s": 2419.1,        // RECORDING seconds (D25); game clock = rec − offset_s
  "video_start_s": 48.0, "video_end_s": 202.1,
  "split_from": null }                               // id of the chapter this piece was cut from, else null
```

and each game gains `rec_duration_s` (the recording's length) so the page can
clamp an extend at the footage. A v2 map opens read-only for chapters with a
note "re-join on master to edit chapters"; the hook lane keeps working (D15).

### 4.2 Edits file v2 (PC writes): `WORKSPACE/story/<stem>.edits.json`

```jsonc
{ "schema_version": 2, "video": "…", "base_digest": "sha256:…",   // now over hook pick ids + base windows AND chapter ids + base windows (D26)
  "hook": { … as phase 1 … },
  "chapters": {
    "2026-11-26_0235_xayah_5-0-2": [
      { "id": "…:early@50.0",  "start_s": 2.0, "end_s": 0.0 },                       // opening starts 2 s earlier
      { "id": "…:p02",         "start_s": 0.0, "end_s": -3.5 },                      // fight ends 3.5 s sooner
      { "id": "…:p02",         "dropped": true },                                    // never together with offsets
      { "id": "7c1d9e20", "split_from": "…:p03", "rec_split_s": 2510.4,             // right piece of a split
        "start_s": 0.0, "end_s": 1.0 } ] } }
```

Rules, all mirrored in `story/chapter_edits.py` and `web/src/lib/chapterEdits.ts`
(pure, tested on both sides like phase 1's `hook_edits`):

- `start_s` / `end_s` are **net offsets from the base window** in the map (D10:
  idempotent; a re-join folds them in and resets them to 0). `+start_s` = starts
  earlier, `+end_s` = ends later; negative = trim.
- A chapter absent from the list is unchanged. Order is never stored: chapters
  are chronological by their resulting `rec_start_s`.
- A split is the left piece (keeps the id, `end_s` shrinks to the split point)
  plus a right piece with a new 8-hex `id`, `split_from` and `rec_split_s`.
  Splitting a piece again nests the same way. Each piece ≥ 2.0 s (`CHAPTER_MIN_S
  = HOOK_MIN_S`).
- `dropped: true` removes the chapter from the story. A dropped chapter's
  footage becomes a gap; the neighbours may extend into it.

### 4.3 Limits

| Rule | Value | Why |
|---|---|---|
| Minimum chapter length | 2.0 s | matches hooks (D19) |
| Extend stops at the neighbour | 0.5 s gap kept, never merge from a drag | D12 |
| Extend stops at the footage | `[0, rec_duration_s]` of that recording | nothing to render past it |
| Drag step | 0.1 s, Shift 0.5 s; offset fields stay | D19, D31 |
| Trim under a hook pick | clamped so the pick's window stays inside the chapter, note "a hook clip uses this part" | hooks are cut from story.mp4 (D3) |
| Split under a hook pick | refused when the pick's window straddles the split point: "a hook clip spans this point" | a pick belongs to one chapter (D13) |
| Drop a chapter the hook uses | refused: "remove it from the hook first" (the storyboard already shows "in the hook") | same |

### 4.4 Protected edges **(R)**

Owner: "the beginning and end of the audio / video of the gameplay should NOT
go." Ruling: per game, the **first chapter's start** and the **last chapter's
end** are anchors.

- They may move **outward** (earlier / later, clamped at the footage) but never
  inward: the handle shows a lock and the note says "the opening keeps its
  start" / "the ending keeps its end".
- Those two chapters cannot be dropped. After a split, the protection moves to
  the outer piece (left piece of the first chapter, right piece of the last); the
  inner piece is a normal chapter and can be dropped.
- The game's overall start and end on the ruler therefore never move except by
  an outward extend, and the swipe between games stays where the join puts it.

If the owner meant something narrower (only "no deleting the opening / the
end"), drop the inward-trim lock and keep the no-drop rule; the code path is the
same `protected` flag on a chapter edge.

### 4.5 Page (`web/`)

- The markers lane becomes the **CHAPTERS** lane: one block per chapter, same
  handles, selection, keys (`Ctrl+S` split at the playhead, `Delete`, `Esc`,
  `Ctrl+Z` / `Ctrl+Shift+Z` / `Ctrl+Y`) and the same single undo history as the
  hook lane (D32). Sub-markers (kills, "we hit level 2") stay as ticks inside
  the block. The hook lane stays above it.
- **Ripple (D20)** holds for the body: a longer chapter pushes everything after
  it, a shorter or dropped one pulls it in; the ruler shows the new length.
- **Preview**: footage the edit trims away is skipped by the seek map (D23).
  Footage an extend adds is **not in the mp4**: the lane draws that range hatched
  with "renders on apply" and the player holds the last frame, muted, for its
  length. Recording over a hatched range is refused with the same note.
- The storyboard list shows each chapter's window with its net change
  ("starts 2 s earlier · ends 3.5 s sooner"), a dropped chapter struck through
  with "restore", and the storyboard JSON (D30) accepts `chapters` on write.
- `HookChangesBadge` becomes the changes badge: "3 hook changes, 2 chapter
  changes · apply on this PC ▾" with the two commands.

### 4.6 API (`routers/narration_hook.py` grows; no new MCP tool, PC-only data)

- `GET /chapters` returns the chapter view (map chapters + current edits);
  `PUT /chapters` replaces the per-round lists (422 invalid, 409 re-joined since,
  same shape as `/hook`). The storyboard endpoint carries the same view.
- `GET /` (session) adds `takes[].anchor` and the `over_removed` flag (4.8).

### 4.7 Apply (`story/apply_edits.py`, runs on the PC after `story-pull`)

1. Refuse on `schema_version < 3` map or digest mismatch (`--force-edits` as
   phase 1), and on an edits file whose `chapters` name a round the map lacks.
2. Per round, drop every request with `source == "clip_edit"` and write the net
   set again (D24: replaced, never accumulated):
   - offsets → one `Extend(before_s, after_s)` and/or one `Trim(start, end)` per
     chapter, in game clock via the round's `offset_s`;
   - `dropped` → `Drop(at)`;
   - a split → the left piece's `Trim` plus one `AddChapter(at=rec_split_s,
     before_s=0, after_s=<piece length>, title=<parent title> + " · 2")` tagged
     `split_from`; the planner keeps `split_from` pieces as separate chapters
     even when they touch (today touching chapters would merge; overlaps still
     merge, D12).
3. Re-render each touched round once (existing `_render_plan`), re-join, write
   the v3 map with offsets folded in and a fresh edits file; `story-push`.
4. Hook picks whose chapter was split re-resolve to the piece that contains
   `rec_start_s` (D14 fallback on `rec_start_s`).

### 4.8 Takes (D6, promised for phase 2)

Every take stores an **anchor** `{chapter_id, offset_s}` from the chapter it
starts over (hook-region takes anchor to the hook pick id, phase 1 flag kept).
Anchors are backfilled from the current map the first time a session loads
under v3. After a re-join, relock places each take at `chapter.video_start_s +
offset_s` of its anchor; a take whose chapter was dropped, or whose offset now
falls in trimmed-away footage, is flagged `over_removed` and drawn red until
moved, re-recorded or deleted. The uniform `suggested_shift_s` stays as the
fallback for maps without anchors.

### 4.9 Rebase on 409 (promised for phase 2)

When the map's digest changed under a pending edits file (the laptop re-joined
for another reason), the page offers **rebase**: keep every edit whose chapter
id (or `split_from`) still resolves, list the ones that do not, and save the
result as a fresh file against the new digest. No silent merge.

### 4.10 Sync and machines

Nothing new: the edits file and `requests.json` already travel in the data repo
(`spec-data-sync.md`); renders stay per machine; the PC applies and re-renders
its own rounds (nvenc, about a minute per touched round).

## 5. Edge cases (each one is a test)

1. Trim the opening's start inward → refused, note; extend it earlier → allowed, clamped at 0.
2. Trim "The end" shorter from the left → allowed down to 2.0 s; from the right → refused.
3. Drop the last chapter → refused; split it, drop the left piece → allowed, right piece keeps the protection.
4. Extend a chapter into the next one → stops 0.5 s before it, never merges.
5. Drop a chapter, extend its neighbour into the freed footage → allowed up to the next kept chapter.
6. Split at the playhead when the playhead is outside the selected chapter → note, no change.
7. Split 1.5 s from an edge → refused (piece < 2.0 s).
8. Split under a hook pick that straddles the point → refused; split beside it → the pick follows the right piece.
9. Trim a chapter so a hook pick would hang outside → clamped at the pick's edge, note.
10. Drop a chapter the hook uses → refused until the pick is removed.
11. Undo across a mixed history (hook move, chapter trim, split) restores exact states; redo replays.
12. Apply twice with no change in between → identical plan, no render (idempotent offsets).
13. Two chapters from one play id after a split → ids stay unique and resolve after re-join.
14. v2 map → chapters read-only with the note; hook lane unaffected.
15. Take recorded over a chapter that is then dropped → `over_removed`; over a chapter that only moved → relocked to the same footage.
16. Extend past the recording's end (`rec_duration_s`) → clamped, note "no more footage".
17. Edits file written on master before this phase (`schema_version: 1`) → read as hook-only, chapters empty.
18. Rebase after an unrelated re-join → edits on surviving ids kept, others listed, digest refreshed.

## 6. Testing

Pure modules first (TDD): `chapter_edits.py` and `chapterEdits.ts` with the same
golden table (the edge cases above). Then `apply_edits` round-trip tests on a
fixture round (plan in, requests out, plan equal on the second apply), planner
"split pieces do not merge", router 422/409, relock anchors, and one page test
per key. Lint and the three suites per `CLAUDE.md` before merging.

## Decisions Log

| ID | Topic | Decision | Rationale | Source | Date |
|---|---|---|---|---|---|
| D34 | Scope | Body chapters get trim, extend, split, drop; no reorder, no add-from-footage | Owner: "everything should be able to be split, trimmed, extended"; D21 keeps stories chronological | Interview (owner message) | 2026-11-28 |
| D35 | Protected edges (R) | First chapter start and last chapter end per game move outward only and are never dropped; protection moves to the outer piece after a split | Owner: "the beginning and end … should NOT go" | Ruling, PC session | 2026-11-28 |
| D36 | Storage | Net offsets per chapter id in the edits file, `dropped`, split = left piece + new id with `split_from` | D10 idempotence; same file as hooks | Ruling, PC session | 2026-11-28 |
| D37 | Apply mapping | Managed `extend`/`trim`/`drop`/`add_chapter` requests replaced each apply; planner keeps `split_from` pieces apart | D24; request kinds already exist | Ruling, PC session | 2026-11-28 |
| D38 | Hook conflicts | Refuse drop and straddling split, clamp trims under a pick | D3, D13: hooks are cut from the chapter's footage in story.mp4 | Ruling, PC session | 2026-11-28 |
| D39 | Preview of gained footage | Hatched "renders on apply", last frame held, muted; no recording over it | Unlike hooks (D23) the footage is not in the mp4 | Ruling, PC session | 2026-11-28 |
| D40 | Takes | Anchor `{chapter_id, offset_s}` per take, relock by anchor, `over_removed` flag | D6 promised; uniform shift is wrong mid-video | Ruling, PC session | 2026-11-28 |
| D41 | Map version | v3 adds chapter ids, recording windows, `rec_duration_s`; v2 opens chapters read-only | D15 | Ruling, PC session | 2026-11-28 |
| D42 | Rebase | Keep edits whose ids resolve, list the rest, never merge silently | §8 of phase 1 | Ruling, PC session | 2026-11-28 |
| D43 | Where it runs | Built and tested on the laptop; the PC only pulls, applies, renders and pushes | Owner rule 2026-11-28: no code work on the PC | Owner | 2026-11-28 |

## Dependency Graph & Implementation Order

1. Map v3 (`story/join_map.py`, `join.py`): chapter ids, recording windows, `rec_duration_s`, `split_from`.
2. Pure rules: `story/chapter_edits.py` + `web/src/lib/chapterEdits.ts` with the golden table (§5).
3. Edits file v2 + `GET/PUT /chapters` + storyboard view and JSON write.
4. Page: CHAPTERS lane reusing the hook lane's handles, keys and history; ripple; hatched preview; badge.
5. Apply: request mapping, planner keeps split pieces, re-render touched rounds, fold offsets, v3 map out.
6. Takes anchors + relock + `over_removed`.
7. Rebase on 409.
8. Docs in the same commits: `api/docs/narration.md` (Chapter edits), `knowledge/series/Story-join.md`, `web/docs/`.

Steps 1–2 first and in that order; 3–4 and 5 can run in parallel after 2; 6–7 last.
