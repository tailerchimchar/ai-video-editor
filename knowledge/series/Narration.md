---
tags: [format]
---
# Narration
The owner records voice, and optionally camera, over a finished story in the
web page (`/narrate/story/<round>`). Edits come first, then narration
([[Story format]]).

## Voice and style (owner 2026-11-26)
- **Narration:** explain what is going on and why (Mehalic Pops / Isab style coaching: waves, trades, recall timing, cooldowns), but keep it funny and self-aware (Pianta style). Original lines, never their bits.
- **Editing (target):** Jawgemo / Zekken style: fast cuts, punch-in zooms, meme SFX, text pops, freeze-frames. Most of these are not in the arsenal yet. Built: the comic zoom-out (owner 2026-11-27, Isab style, for something funny or strange): the picture shrinks inside black borders, a `zoom_out` story effect.
- **Script:** bullet points per beat, not a teleprompter. First one: [[How to destroy lane in 5 minutes - script v1]].

## Register per part, not a persona (owner 2026-11-29)
The owner listed five creators he likes (Isab and Mehalic for jokes, Zekken and
Jawgemo for laughing, BTMC for heartfelt, MrBeast for hype, Caedrel for
explaining) and asked which persona to pick. Decision: none. Each of them is one
register done consistently; five in one voice sounds like nobody. The register
changes with the part of the video, the voice stays his own.

| Part | Register | How |
|---|---|---|
| Hook | hype | short present-tense sentences, the stat and one credential line; the only MrBeast-shaped part, ~15 s |
| Opening and lane | explain | what he is doing and why: waves, trades, recall timing, cooldowns (Caedrel / Mehalic); where the viewer decides he is worth watching |
| Fights | react | laugh, swear, be surprised at his own play; record while watching the take back, never from a script (Zekken / Jawgemo are reacting, not performing) |
| The end | heartfelt | one line, only if the game earned it, once (BTMC) |

- **The glue is his natural talking voice.** Reference: the mic track Outplayed
  recorded during the game. Listen to a minute of it before recording; the
  narration is that person explaining the game to a friend afterwards, with a
  bit more energy. Jokes come from that, not from an impression.
- **Try registers inside one video, not across five videos.** The page records in
  pieces for this: record one chapter three ways (explain only, joke heavy,
  hype), listen back, keep the one that sounds like talking, not performing.
- **The first video:** judged on whether the first 15 s are watchable and whether
  he sounds like a real person after that, not on the persona. The persona shows
  up over ten videos from what he keeps doing without trying.
- Sessions that write scripts, pick hook lines or suggest edits follow this table:
  hype words only in the hook, coaching language in lane, no jokes written for
  fights (they come from the reaction take), one closing line at most.

## How the owner records (2026-11-27)
- **In pieces, not one take.** Seek to a spot, record, stop; many short takes, each pinned to the second it started at.
- **Record over a mistake.** A new take replaces what it covers; older takes under it are trimmed, split or dropped, nothing else moves.
- **Fix on the timeline:** trim the edges, split, nudge (±3 s) against the picture, mute, gain per take.
- **Game audio:** draw a region on the game lane to make that stretch softer or louder (100 / 50 / 25 / 10 / 0 %; 10 % is for talking over the game, owner 2026-11-30). Split a region at the playhead (S or Ctrl+S) when one stretch needs two levels; Ctrl+Z undoes region changes like every other edit (owner 2026-11-29: "i can't split the audio… i can't undo these orange little things"). One duck knob sets how far the game dips under the voice.
- **What you hear in the page is what exports**, but the export is the reference: check `narrated.mp4` before trusting a mix.
- **Camera box:** shown only when switched on; drag to move, corner to resize.
- **Headphones always**, or the game bleeds into the mic.
- **Hook (owner 2026-11-27):** a montage of the best plays played through; the voice carries the 10/0 stat and one credential sentence over it; opening line only, no op.gg card. Built as `--hook-mode play` in [[Story-join]].
- **Editing the hook on the page (owner 2026-11-28):** trim, extend, move, split, delete hook clips on the timeline; see [[Story-join]].
- **Timeline like a normal editor (owner 2026-11-30):** frames and chapters are one video lane; **S** splits whatever is selected (chapter, hook clip, audio region, and since 2026-12-01 a take too: "i can't split my takes row"); a row under the video shows every sound effect (ka-ching, death, whoosh) so he can see where they land. Future effects (gong, skadoosh) go on that row too.
- **Mute a stretch of game audio (owner 2026-12-01):** "when i highlight a portion of the audio, give me an option to mute that audio like how i can mute the takes". A selected region has a panel: level slider, **mute** / **unmute** (the level is kept), split, delete. Clicking the region still steps the levels.
- **The SFX row is editable (owner 2026-12-01):** "highlight the sfx and delete / copy and paste… delete redundant… soften it". Join the video with `--sfx narration` (or `story-join --apply-edits <stem> --sfx narration` to switch one over: every round re-renders without the sounds, ~1 min each on the PC): the page owns the sounds. The lane fills itself with one cue per sound the render would have added, exactly where it would have landed; then select, drag, Delete, Ctrl+C / Ctrl+V, volume, mute, play, "add at playhead", "reset to the render's". The narration export mixes the cues after the region levels and before the duck (a muted region keeps its ka-ching; sounds duck under the voice as before). A deleted cue stays deleted after a re-join; a chapter extended later still gets its new ka-ching. Videos joined without the flag keep the sounds baked in and the row read-only. Owner's volumes: ka-ching 0.8, death 0.9, whoosh 1.0 (judge by ear on the first narrated export; the library's `default_volume` is the knob).

## Announcer hook (owner 2026-11-29)
- References the owner likes: Zekken's cold open (a cut-out sticker of his head on
  blue graph paper with a red arrow, a stock "sad man" photo, a real photo, then his
  own mic line with captions, a meme freeze, the logo sting) and Pianta's One Life
  Hero (a series premise in 12 s that ends on "will he... or will...?", then a
  champion-grid visual of the stakes).
- Ours: **10–20 s, a deep trailer-announcer voice** (the owner: "like the EA Sports
  'it's in the game' guy"; a generic deep announcer, never a clone of a real
  person), third person ("Noodlz is..."), a challenge with numbers and a
  "will he... or will he crumble?" ending. Zekken-style funny visuals on top: his
  own photos as stickers, not other people's memes.
- First script: the climb to Grandmaster (Master 1200 LP, Challenger at 1950 LP,
  distracted by Valorant and bowling).
- Not built yet: the announcer voice track, image / sticker overlays, graph-paper
  card, LP bar. The hook montage and title already exist ([[Story-join]]).
