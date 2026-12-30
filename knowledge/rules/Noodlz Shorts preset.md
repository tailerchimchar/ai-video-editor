---
tags: [rule, shorts, preset]
status: active
taught: 2026-12-17
---
# Noodlz Shorts preset

Owner rules from the Yunara story arc Short, Dec 16-17. Retro: [[Yunara story arc Short - workflow retro (Dec 16-17)]].

## Picture and cuts
- **No random punch-in zooms** (they give him a headache).
- **Enough lead-in before fights** (2-3s earlier) so big plays like a flash have context.
- **Never insert freeze frames** (a 0.45s freeze read as a stutter).
- Shorts use a Doublelift-style top-center KDA bar; when two KDAs show, the original comes out. No setup text captions (look distracting and AI-made).
- Cut sound bites that land on nothing ("whoops"). Let the visual land before a reaction line ("I'm chunked": show the HP drop first).
- A clip never ends before the kill/death lands; [[Kills you assist keep their payoff]] applies to Shorts too.
- Keep all of his kills if he asks for them; ask before cutting any.

## Length
- He picked the ~90-110s version over the sub-60s one. Final was 1:49.
- Caveat: a Short over 1 minute with a Content ID claim (e.g. Nintendo's Coconut Mall) can be blocked worldwide. He accepted that risk; flag it before ship.

## Audio mix
- Music (Coconut Mall) loud, as ambiance. Game audio soft, as a background bed. His mic, his clicks and the edit's sound effects are the main attraction, but clicks must stay audible.
- Music ducks under his voice and meme sounds.
- v8/v10 balance: after v7 overdid it, music down ~5% and game/clicks up ~20%. Use this as the starting point.

## Sound effects
- First death: Roblox oof. Later death (right before the side-eye dog): FAAAH.
- **Ka-ching, fewer and tighter** (owner 2026-12-19, after the Yunara TikTok: "the coin sound needs to be sped up by 30% (it's so loud and annoying), we need to time it better to our kills, and ya we did do it a little bit too much"):
  - **30% faster:** `atempo=1.3` (pitch kept). The bell then peaks ~0.38 s into the file instead of 0.50 s.
  - **Quieter:** about 6 dB under the Yunara v11 level.
  - **The bell lands on the kill:** start the sound so its peak hits the frame the HUD kill counter ticks (start ≈ kill − 0.38 s). Starting the file *on* the kill made the bell land half a second late.
  - **At most 3 per Short:** the first kill, the biggest play's last kill, and the finisher. A double/triple kill gets **one** ka-ching, on its last kill. Never two within ~3 s. (Replaces the old "first 5 kills" rule: 5 in 26 s was too many.)
  - For the sync itself see [[Kill and death sounds on the HUD change]].
- Reaction flash: Anime Wow (Viewer's pick from MyInstants trending).
- Vine boom with the side-eye dog. **No vine boom on the Nexus explosion.**
- **One sound per beat, never stacked.**
- Verify kill ownership in the kill feed before adding a ka-ching or calling something his kill.
- Copyrighted game music and real meme sounds are allowed until monetization; log them as uncleared.
- **TikTok is stricter than YouTube** (2026-12-18, Yunara Short): TikTok Studio's music check flagged Coconut Mall for the whole video. "Replace music" drops the *entire* original audio (his mic too), and so does the web editor's "Remove music" in practice: it set the original track to -∞ dB (2026-12-19). The owner posted as-is and accepted the risk of a later mute. Next time, keep a **no-music render (mic + game + SFX stems)** with every TikTok version, so a cleared track can be swapped in without losing his voice. **What worked (2026-12-19):** upload the no-music render, then add a TikTok library sound at about -14 dB with a 3 s fade-in. TikTok allows only one library sound per video (more only from the Unlimited library, which has no game music), so a 1:00 library clip can't loop under a 1:49 Short.
- Project files for the Yunara v11/v12 TikTok cut (source file, cut list, SFX times, build scripts, music-free WAV): [[Yunara story arc Short - v11 project files]].
- TikTok caption: the hook line plus 3 hashtags (`#leagueoflegends #<champion> #adc`). Hashtags are OK on TikTok only; YouTube copy stays hashtag-free.

## Voice and language
- **Don't censor his own swearing** (no bleep, no mute).
- Teammate voice lines stay muted unless he asks to keep one.
- His live in-game mic is fine; no separate voiceover to start.

## Title banner
- The top title banner shows for the **first ~4s only** (owner said 3-5s), then it's gone. (2026-12-18, v12 of the Yunara Short.)

## Captions
- **Fewer is better: caption only the one key line of the Short.** On the Yunara Short he kept just "all good, all good, he flashed" and dropped every other caption ("fuck", "I'm chunked", "you can press / your end here"). Ask which line before rendering. (2026-12-18)
- Render captions and the title as separate toggles so a later "remove it" doesn't mean patching burned-in text; keep the clean (no-text) render with every version.
- TikTok-style captions **must use the repo's caption code** (ASS "pop" style, PRs #53/#55/#54; flags `CAPTION_ASS_ENABLED`, `TEXT_CARDS_ENABLED`), word-timed to the faster-whisper transcription. Don't place them by hand.
- Font: point the caption code at Anton if it falls back to a plain font.
- Captions only on his own words, never teammates'.
- If the transcription disagrees with the wording he remembers, confirm with him.

## Side-eye dog
- File: `assets/stickers/side_eye_dog.png` (PR #56). See [[Side-eye dog]].
- ~55% opacity (40% was too faint), ~1.4s, with a vine boom, right after the caption it reacts to.

## Copy
- No spoilers (scores, LP, surrender), no hashtags, no quoting other players.
