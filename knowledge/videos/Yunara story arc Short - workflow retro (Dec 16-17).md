---
tags: [retro, shorts, process]
date: 2026-12-17
status: active
---
# Yunara story arc Short - workflow retro (Dec 16-17)

One Yunara ADC game (12/3/12) cut as a "story arc" Short, v3 to v10, about
seven versions overnight. Final: v10, 1:49, waiting on the owner's "ship".
Rules learned: [[Noodlz Shorts preset]]. Playstyle: [[Noodlz playstyle (Yunara 12-3-12)]].

## What worked
- Nothing posted until the owner said ship; every version went to the review folder.
- Owner feedback was specific per timestamp, so fixes were small once we had it.
- The owner sent the side-eye dog image, and it was merged in PR #56 ([[Side-eye dog]]).
- The repo's caption code (PR #54, which contains #53 and #55) made the TikTok captions without merging anything.

## What slowed us down
- **Late assets:** the side-eye dog image was never committed (code only pointed at the PC workspace), and the wet-slap audio couldn't be downloaded from YouTube (yt-dlp got 429 / bot check / DRM).
- **One note per round:** notes arrived one or two at a time, each causing another render.
- **Unchecked facts:** a clip called his "Lucian kill" at ~44s was actually Lulu's kill (his assist); the transcription heard a different line from the one the caption used.
- **Self-made glitches:** a 0.45s freeze frame caused a stutter; random punch-in zooms gave him a headache.
- **Overshoot:** v7 pushed the mix too far (music +22 dB), so v8 had to walk it back.
- **Nobody watched:** every version was machine-checked only (frame-diffs, loudness, stills).
- **Cost:** weekly usage went from ~45% to ~88%.

## Optimizations for next time
1. Batch his notes into **one revision per round**; ask the open questions (caption wording, missing assets) in the same message.
2. **Before rendering:** check kill ownership in the kill feed, and check the caption text against the transcription.
3. **Get assets up front:** stickers, meme sounds, music. If a sound is only on YouTube, ask the owner for the file.
4. Render a **low-res preview** before the full render.
5. Keep a reusable **[[Noodlz Shorts preset]]** for mix levels and sound rules, so levels don't swing between versions.
6. **Have someone watch and listen** to the render before it goes to him.
7. Watch the weekly usage; plan big multi-version jobs around the Friday 9:37 AM CT reset.
