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

## Cue-sheet style (owner 2026-11-30, interview)
- **Funny = hype + dry self-roast.** Loud reactions on the plays ("OH he's dead"), deadpan about himself between them ("Master 1250. Grandmaster is a myth."). He said he isn't funny enough for crude jokes: so no crude bits, the humour is in the reactions and the self-roast.
- **Jokes may land on:** himself, his teammates, enemy champions (champion names only, never a player).
- **Format:** bullet prompts of a few words per beat, said in his own words; never full sentences to read.
- **Language:** light swearing ("damn", "what the hell"), nothing heavy.
- **Why a cue sheet:** his live commentary is quiet and post-commentary feels like work; prompts per chapter mean ~10 short takes, silence between them is fine (about 30% voice).
- **Update (owner 2026-12-01): written jokes are out.** Cue sheet v2 read "too AI... too little... no natural flow"; he'd rather "get in a groove". With friends he's the shotcaller: quiet, then one loud word, and they laugh and joke together. So he records watch-and-react or rambles the whole thing like a friend is on call, and we trim it down to the best parts. The cue sheet shrinks to a fact card (clocks, champions, what happened) so he's never stuck. No scripted lines, and never write him jokes.


- **In pieces, not one take.** Seek to a spot, record, stop; many short takes, each pinned to the second it started at.
- **Record over a mistake.** A new take replaces what it covers; older takes under it are trimmed, split or dropped, nothing else moves.
- **Fix on the timeline:** trim the edges, split, nudge (±3 s) against the picture, mute, gain per take.
- **Game audio:** draw a region on the game lane to make that stretch softer or louder (100 / 50 / 25 / 10 / 0 %; 10 % is for talking over the game, owner 2026-11-30). Split a region at the playhead (S or Ctrl+S) when one stretch needs two levels; Ctrl+Z undoes region changes like every other edit (owner 2026-11-29: "i can't split the audio… i can't undo these orange little things"). One duck knob sets how far the game dips under the voice.
- **What you hear in the page is what exports**, but the export is the reference: check `narrated.mp4` before trusting a mix.
- **Camera box:** shown only when switched on; drag to move, corner to resize.
- **Headphones always**, or the game bleeds into the mic.
- **Hook (owner 2026-11-27):** a montage of the best plays played through; the voice carries the 10/0 stat and one credential sentence over it; opening line only, no op.gg card. Built as `--hook-mode play` in [[Story-join]].
- **Editing the hook on the page (owner 2026-11-28):** trim, extend, move, split, delete hook clips on the timeline; see [[Story-join]].
- **Timeline like a normal editor (owner 2026-11-30):** frames and chapters are one video lane; **S** splits whatever is selected (chapter, hook clip, audio region); a row under the video shows every sound effect the render adds (ka-ching, death, whoosh) so he can see where they land. Future effects (gong, skadoosh) go on that row too.

## After the narrated export (owner 2026-12-02, first narrated story)
- **Captions only on the funny lines**, TikTok style: one word at a time, big white Impact with a black outline, upper middle. A quote gets its attribution revealed after the last word (the Sun Tzu bit: "— SUN TZU", gong, then "(probably)").
- **He picks the effects:** propose a timestamped list from the transcript and he approves each item. Don't add effects he didn't pick.
- **Misspoke? Don't re-record:** a "*E 🤓" style correction on screen at the word.
- **Items bought off-centre or too fast** get a 2 s freeze-zoom on the shop.
- **Slow-mo can't go in after export:** voice and ka-chings are baked in. Use a zoom, or add the slow-mo on the PC before exporting.
- **No "sorry for the mic" line.** Fix it in the polish instead: his export came out about -35 dB mean, so normalise it to -14 LUFS (high-pass, light denoise).
- **Open gap:** the polish (captions, freeze-zoom, zoom, SFX, loudnorm) was a scratch script, `polish.py`. It needs an MCP tool, and drawtext still segfaults on the laptop, so it uses PIL PNGs and a qtrle caption layer.
