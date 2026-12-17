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
- **Voice above game, always (owner 2026-12-02):** "the audio is really bad on the finalized video… make the takes audio louder and the gameplay audio like 25% softer". The first joined export had voice 0.45 / game 0.7, which put the voice *under* the game (takes record at about −22 LUFS, the game track at about −21). Default for a narrated export: voice gain 0.9, game gain 0.525 (the old 0.7 × 0.75), duck ratio 11, which lands the voice about 7 dB above the game and the whole at about −23 LUFS with no clipping. Measure before trusting the knobs: `ffmpeg -i narrated.mp4 -af ebur128 -f null -` on a talk stretch and on a game-only stretch.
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
- **Credentials belong to the announcer, never to the owner's own takes (owner
  2026-12-02):** "i was gonna say that when i was playing but seems like a bad
  idea and would rather have the intro do that for me". One credential, the one
  every League viewer reads in a second ("five-time Challenger"; not OQ / ACL,
  which need explaining), placed right after the name and *before* the current
  rank so the gap between title and rank is the joke. Current line for the
  Xayah/Kai'sa/Yunara video: "This is Noodlz. Five-time Challenger. Currently:
  Master tier, 1200 LP. Challenger is 1950. The season is ending, and Noodlz is
  playing Valorant and bowling. Can he reach Grandmaster before the season ends,
  or will he crumble?" (replaces the v7 line, which had no credential).

## After the narrated export (owner 2026-12-02, first narrated story)
- **Captions only on the funny lines**, TikTok style: one word at a time, **white** Impact with a black outline, **at the bottom, just above the ability bar** (owner: "right above my abilities/summoner spells"). A quote gets its attribution revealed after the last word (Sun Tzu: "— SUN TZU", gong, then "(probably)"). Labels like "LESSON #1" stay gold at the top.
- **He picks the effects:** propose a timestamped list from the transcript; he approves each item. Don't add effects he didn't pick.
- **Misspoke? Don't re-record:** a "*E 🤓" style correction on the caption line at the word.
- **Buying an item:** don't zoom into the shop (owner: "zooming in on the cull isn't good"). Show only the item icon, top centre, with its name, and a ka-ching.
- **Zoom on an outplay:** hold about 5 s, not 3 ("ended too early").
- **"I'd normally play that better" moments:** the side-eye dog sticker fades in and out over the gameplay (`sticker` op with `image: stickers/side_eye_dog.png`; the 😒 emoji was the stand-in until 2026-12-03). Rule: [[Side-eye dog]].
- **His own deaths:** grey picture + red WASTED + the wasted sound, once or twice a video. Rule: [[Wasted]].
- **End card:** an LP thermometer, not a line of text: start, now (+gain), Grandmaster and Challenger, with how far away each is.
- **Slow-mo can't go in after export:** voice and ka-chings are baked in. Use a zoom, or add the slow-mo on the PC before exporting.
- **No "sorry for the mic" line.** **His voice must be clearly louder than the game** (owner: "my voice should def be louder than the main audio"). Fix it at the source on the PC: Windows mic input level, take gain / `narration_gain` up, `game_gain` down, duck ratio up, then export. After export only an EQ and compressor can help (speech band +5 dB at 2.8 kHz, low cut at 120 Hz, -14 LUFS).
- **The narration transcript travels (owner 2026-12-03):** the export transcribes the takes itself (faster-whisper, word times) and the transcript, the voice and game stems and the SFX cue sheet go with the stage to Supabase, the data repo and the bots' Drive digest; the in-game mic transcript still never leaves the PC. Rule: [[Every stage travels]]. First transcript of the re-recorded Xayah/Kai'sa takes (2026-12-03): explain register throughout, one running gag ("League is a very mental game", twice), captions proposed on seven lines, four side-eye moments; he picks.
- **Polish is a tool (2026-12-03):** `story-polish <stem> --ops ops.json`, route `POST /story/{stem}/polish`, MCP `story_polish(stem, ops)`; ops are typed (caption_words, label, zoom_hold, item_pop, sticker, attribution, sfx_at, end_card_lp), the owner ticks each one first, and the audio is the export's own track plus the cues and a limiter (no loudnorm, no EQ: the balance is fixed at the source). `game_level` and `duck` wait for the re-mix from the voice/game stems (the export writes the stems since 2026-12-03; the re-mix is not built). PIL PNG states in a qtrle layer at a constant 30 fps, text overlaid above the zoom clips (drawtext segfaults on the laptop; one mixed video+audio graph froze the intro). Archive with `finished-publish <stem> --polished`. Engineering: `api/docs/narration.md`, Polish.
