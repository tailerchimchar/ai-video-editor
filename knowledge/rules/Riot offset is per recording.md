---
tags: [rule, pipeline]
status: active
---
# Riot offset is per recording
The offset that turns Riot game-clock times into recording seconds belongs to
one recording. The three games of the first solo-queue video have three
different ones (recording seconds = game clock + offset):

| Game | Offset |
|---|---|
| [[Xayah 5-0-2 (2026-11-26)]] | -10.9 s |
| [[Kai'sa 7-1-3 (2026-11-26)]] | 39.2 s |
| [[Yunara 6-0-5 (2026-11-25)]] | 8.2 s |

## What went wrong (2026-11-29)
The PC still had `RIOT_OFFSET_OVERRIDE_SECONDS=-17` in its `.env` from the
Jhin VOD. That setting is global, so the PC fetched all three recordings with
-17 and rendered them with it: every kill was 6 to 56 seconds away from its
ka-ching, the chapters started in the wrong place, and the hook clips showed
walking instead of kills. The owner caught it on the narrate page ("the kills
aren't synced up with the sound anymore").

## The rule
- An offset is measured once per recording with `riot-hud-sync` ([[Kill and
  death sounds on the HUD change]]) and stored with that recording
  (`riot/<asset>/meta.json`). It travels with `story-push` /
  `story-pull` as `assets/<stem>/offset.json`, so both machines render the
  same seconds.
- `RIOT_OFFSET_OVERRIDE_SECONDS` is a tool for one recording: set it, fetch
  that recording, unset it. It is never left set on the PC.
- Before trusting a render, check one kill against its ka-ching; the vault's
  game note carries the offset in its front matter (`offset_s`).
