---
tags: [video, shorts, project]
date: 2026-12-19
status: active
---
# Yunara story arc Short - v11 project files

Where the Yunara "died at level 1" Short (v10, and the TikTok cuts v11 and v12) was built, so the laptop, the PC or the Grok bots can rebuild it or make a music-free TikTok version. Owner asked on 2026-12-19 whether this should live in the vault so the other machines can take what they need. Rules: [[Noodlz Shorts preset]]. Retro: [[Yunara story arc Short - workflow retro (Dec 16-17)]].

## Source
- Recording: `League of Legends_11-27-2026_17-6-30-0.mp4` (the Yunara 12/3/12 game). The folder named `League of Legends_11-26-2026_0-15-34-450` holds only analysis files for the Yunara 6/0/5 game, so all times below are recording seconds in the 11-27 file.
- Audio streams: mic (with his clicks) is `a:2`, game is `a:1`, never `a:0`.
- Music bed: Coconut Mall (uncleared, YouTube only until monetization).

## Speed
- Every segment plays at 1.0x. No speed-ups, slow motion or freeze frames, so audio lines up one-to-one with the source.
- Output: 1080x1920, 30 fps, 109.37 s.

## Cut list
| # | Source start | Source end | Starts in the cut | Notes |
|---|---|---|---|---|
| 1 | 31.5 | 54.1 | 0.00 | level-1 fight, first death |
| 2 | 152.5 | 162.5 | 22.60 | kill 1 |
| 3 | 191.0 | 196.0 | 32.60 | kill 2 |
| 4 | 326.5 | 339.5 | 37.60 | kill 3, extended so the assist shows |
| 5 | 952.0 | 959.7 | 50.60 | double kill |
| 6 | 984.5 | 992.05 | 58.30 | second death, caption, side-eye dog |
| 7 | 1044.0 | 1053.5 | 65.85 | reaction-time Flash |
| 8 | 1198.5 | 1205.0 | 75.35 | "chunked" |
| 9 | 1227.0 | 1237.4 | 81.85 | dragon double |
| 10 | 1418.3 | 1425.3 | 92.25 | double |
| 11 | 1492.5 | 1496.8 | 99.25 | dive |
| 12 | 1501.8 | 1503.6 | 103.55 | his call to end |
| 13 | 1540.4 | 1542.6 | 105.35 | scoreboard, full layout |
| 14 | 1542.6 | 1544.4 | 107.55 | Nexus |

## Added sound effects (time in the cut)
- Roblox oof 21.70 (first death)
- Ka-ching 31.10, 36.20, 42.45, 56.22, 57.18 (kills 1-5 only in this cut; the 2026-12-19 ka-ching rule in [[Noodlz Shorts preset]] now says max 3, faster and quieter)
- FAAAH 61.27 (second death)
- Vine boom 65.56 (side-eye dog). No vine boom on the Nexus.
- Anime Wow 70.18 (Flash)

Game track ducked in source windows 983.6-987.8, 1225.0-1242.6 and 1528.0-1545.0. Music ducks under his voice and meme sounds.

## Versions
- v10: the YouTube cut he called perfect, published as a Short.
- v11 TikTok: v10 with the side-eye dog at 75% opacity, the top-right scoreline off (top-center KDA bar only). Audio copied from v10.
- v12 TikTok: v11 with the dog ending at 65.85 so it no longer runs into the next clip. Audio identical to v10 and v11.
- Music-free audio for v11/v12 (mic, game and SFX only, same length, sample-aligned): [died-at-level-1-story-arc-v11-tiktok-nomusic.wav](https://drive.google.com/file/d/17Mz6JJhIlcdJxt_Hex4txChS74xQhnNv/view?usp=drivesdk) in the Drive folder "Shorts format test - REVIEW (not shipped)". Made from the pre-music v10 mix, then v11's master step (+2.50 dB, limiter at 0.72).

## Project files
The build scripts and ffmpeg graphs are saved next to this note in `knowledge/videos/yunara-v11-project/`:
- `build_v10.py`: the cut list (`SEGS`), SFX files and levels, music and mix settings.
- `common7.py`: shared helpers (segments, audio graph, SFX events).
- `build_v11_tiktok.py`, `build_v12_tiktok.py`: the TikTok overlay builds.
- `filter_v11_tiktok.txt`, `filter_v12_tiktok.txt`: the exact ffmpeg graphs.

They point at paths on the Grok bots' computer (`/workspace/shorts-1207/src/...`, `/workspace/next-video/sfx-cleared/...`, `/workspace/assets/stickers/side_eye_dog.png`), so change those paths before running elsewhere. The side-eye dog is in the repo since PR #56. Audio stems (`game.wav`, `mic.wav`, `music_ducked.wav`, `mix.wav`, `base_v10.mp4`) stay out of git.
