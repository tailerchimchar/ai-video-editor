# Valorant pipeline

Code in `src/ai_video_editor/valorant/`. Every flag defaults off; with the flags
off nothing changes.

| Flag | Turns on |
|---|---|
| `VALORANT_CALIBRATED_PROFILE_ENABLED` | The measured regions of `profiles/valorant.toml` (see `valorant-calibration.md`) |
| `VALORANT_STORYBOARD_ENABLED` | `valorant-understand`; a cloud pull keeps the label's events in `WORKSPACE/events/` |
| `VALORANT_OVERLAYS_ENABLED` | Score strip and callouts in `POST /edit/short_overlays` |
| `VALORANT_COMMS_SAFE_AUDIO_ENABLED` | Game + mic only in `POST /edit/short_overlays` on Valorant |
| `VALORANT_JEV_ENABLED` | Jev questions per shortlisted round |
| `VALORANT_CLIP_TRIMS_ENABLED` | VLM trims and the shipped cut examples |
| `VALORANT_RANKER_NOTE_ENABLED` | Valorant note in the Claude ranker prompt |
| `VALORANT_WEIGHTED_RANKER_ENABLED` | Weighted ranking instead of the strict order (see below) |
| `VALORANT_MONTAGE_CRITIC_ENABLED` | `watch_montage` critique after the render |

## Storyboard and ranker

`uv run valorant-understand --asset <id> [--events <meta.json>] [--rounds notes.json] [--first-side attack]`

Events come from `--events`, `<video>.meta.json`, a `meta.json` beside the video
that names it, `WORKSPACE/events/<id>.json`, or the local Outplayed log. The result
is frozen to `WORKSPACE/plays/<id>.json` under `rounds` and is internal only. Only
numbers and fixed vocabularies are stored, never a name or tag.

### OCR

With `VALORANT_CALIBRATED_PROFILE_ENABLED` and the `tesseract` binary, and no notes,
`valorant/ocr.py` reads the round score and the owner's K/D/A off the source frames
(the `ocr_*` regions), before any crop. Each score the HUD holds is one round, and
the step to the next score gives the result. `final_score` is the closing score.
K/D/A is only visible while Tab is held: `kda_before` and `kda_after` are reads that
no recorder event separates from the start and end of the round. Low-confidence
reads stay empty and are never filled in; the events can veto a read but never
supply one. Side and buy are not read. The pass decodes the recording once at 1 fps.
The readings are kept in `WORKSPACE/plays/<id>.ocr.json` and reused on a rebuild
until the file (size, mtime), the regions or `OCR_VERSION` change.

### Notes and inferred rounds

Outplayed logs no round bounds, score, side, buy or knife kills. Without OCR or notes
the rounds are inferred from event gaps, their numbers are approximate, and score,
side and buy stay empty. Notes override OCR and make them exact:

```json
{"first_side": "attack", "rounds": [
  {"number": 28, "start_s": 2985, "end_s": 3062, "score": {"ally": 14, "enemy": 13},
   "buy": "full", "result": "won", "clutch_size": null, "knife_kills_s": [3055.6]}
]}
```

With notes, score carries forward, side follows `first_side`, and rounds 1 and 13
are pistol rounds. A clutch's `data` counter (1-5) is read as the X in 1vX unless a
note says otherwise. Spike events fire for the whole team, so a defuse or detonation
counts only while the owner is alive.

Ranking, strictly in order: clutch size, multi-kill count, defuse or spike, knife or
ace, match point then pistol, earlier first.

With `VALORANT_WEIGHTED_RANKER_ENABLED=true` (off by default), `valorant/weighted.py`
adds impressiveness and relevance, subtracts a penalty for missing or conflicting OCR
and event data, and adds Jev hype and funny. Weights are in `VALORANT_RANK_WEIGHTS`, a
JSON object of numbers from 0 to 100, for example `VALORANT_RANK_WEIGHTS='{"knife": 2.0}'`.
Invalid weights stop startup when the flag is on; when it is off they produce a warning
and the defaults are used. Earlier rounds win ties.

Intended scales, with default weights:

| Term | Scale | Meaning |
|---|---|---|
| impressiveness | 0 to 5 | Kills count once: 0, 0.2 for one, 1.2 / 1.8 / 2.4 for two / three / four, 3.0 for an ace. Clutch (1.2, plus 0.6 per extra opponent), knife (1.5) and the stronger objective (defuse 1.0 or spike 0.4) are added. The raw sum is mapped by `5 * (1 - exp(-raw / 3.5))`, so it approaches 5. The shared intensity score is not added again; The removed `intensity` setting is ignored with a warning. |
| relevance | 0 to 5 | Match point 0.1, pistol 0.08, comeback up to 0.08, close late game 0.04, won round 0.02; capped at 5. A comeback counts while behind and for at most two rounds after recovering a deficit of three or more. |
| confidence | -1.5 to 0 | 1.5 times uncertainty, where uncertainty is 0 (well read) to 1 (missing or conflicting data). |
| jev_hype | 0 to 1.5 | Jev hype from 1 to 5, divided by 5, times 1.5. |
| jev_funny | 0 to 1 | Jev funny from 1 to 5, divided by 5. |

When only some shortlisted rounds have a Jev answer, the missing ones get the mean of
the answered shortlisted rounds. When none was judged, both Jev terms are 0.

## Overlays

On a Valorant asset `kda_bar=true` draws the score strip (round score and K/D/A)
where the League bar would be. On an OCR storyboard it shows only read values and
leaves an unread K/D/A out. An unknown score is cropped live from the HUD. While the
strip is on, the band holding the game's own scoreboard (down to the bottom of the
`scoreboard` region) is cropped off the footage.
`valorant_callouts=true` adds `1vX`, `MATCH POINT`, `ECO`, `ACE` banners and
`2K`-`4K` pops, at most 6 per Short (the League suggestion cap), using the shared
`line` card style. No zooms, no freeze frames, no other text. The HUD insets of the
Valorant layout are left out so the strip has the top to itself.

## Audio

Only the game and mic tracks are mixed, with the League story mix. The system track
is never used. Labelled streams win over the profile's track numbers; a layout that
can't be trusted renders silent. `comms_mutes` silences both tracks over the given
ranges.

## Overlay polish

| Setting | Default | Effect |
|---|---|---|
| VALORANT_LIVE_KDA_ENABLED | off | Between OCR reads the K/D/A ticks on kill, death and assist events. Each read re-syncs it and can correct an overcount down; reads are floored at 0 and a read below an earlier confident read is ignored. Blank until the first read. |
| SHORTS_CALLOUT_POLISH_ENABLED | off | One cap per Short (3 for a montage, 2 otherwise), ranked 1vX > 4K/3K > MATCH POINT > ACE > 2K > ECO and spread out. A callout that hits the title, a caption or another callout moves up to 1 s later or is dropped and logged. |
| SHORTS_TITLE_SECONDS | unset (whole clip) | How long the title stays up. The Shorts preset is 4. |
| SHORTS_TITLE_FONT_PATH | empty (caption font) | Font file for the title only. |
| VALORANT_SFX_ENABLED | off | plan_short(sfx=[(file, recording_second, gain_db)]) mixes SFX into the comms-safe audio, ducked under the mic. A missing file is skipped with a warning. |

For a Short made of several segments, call render.plan_segments(plan, segments, busy=...)
and pass one result to each apply_short_overlays call, which also takes title_seconds
and title_font. pipeline.render_montage(title=..., captions=...) does this itself and
keeps callouts clear of its title and captions.

An event logged up to 2 s after a read is treated as already counted only when the
counts say so: the read must be above the running count, and the next clear read
after the event was logged decides how many such events it held. With no later read to check against, only
events within 1 s are absorbed.

SFX and the per-call title options (title_seconds, title_font) are deliberately not
reachable from the MCP or the API. They are Python-only arguments, so no tool or
request can hand the renderer a file path for them. MCP and API renders still follow
the SHORTS_TITLE_SECONDS and SHORTS_TITLE_FONT_PATH settings.

## Full pipeline

`uv run valorant-understand --asset <id> --pipeline [--top N] [--no-render]`

events → rounds → free ranker → Jev → clip-analyzer trims → render → montage critic.
Each AI step is skipped while its flag is off, and a failure keeps the earlier result.

- **Jev** (`valorant/questions.py`): clutch?, won?, hype 1-5, funny 1-5, teammate
  talking?, for the top 8 rounds. Scores reorder the shortlist. Only the owner's words
  are sent. Answers from the rules fallback are ignored.
- **Trims** (`play_confirm.confirm_valorant_play`): anchored on the Outplayed kill and
  clutch times, on the same backend and budget as the League confirmer. The seven
  reference cuts tagged `cut_example` in `valorant_examples.jsonl` are included.
- **Render**: hard cuts into `WORKSPACE/valorant/<id>.mp4`. Requires the comms-safe
  audio flag. Where Jev heard a teammate, mixed-track speech the owner mic doesn't
  cover is muted.
- **Critic**: writes `<id>.critique.md` beside the render.
- **Masking** (`valorant/mask.py`): the kill feed and the Tab scoreboard's name column
  (`tab_names`) are blacked out in every frame before it goes to the trim model or the
  critic. The measured regions are used even with the calibrated profile off. If
  masking fails, nothing is sent.
- **Cache and spend**: Jev verdicts and trims are frozen per round in
  `WORKSPACE/plays/<id>.valorant-ai.json` and reused on reruns, `--force` included;
  delete the file to ask again. Each key carries a fingerprint of the model, prompt,
  examples and flags, plus the transcript for Jev, so changing any of them asks again. Failures, "no fight" trims
  and rules fallbacks are not cached. Jev,
  trims and the critic all bill the `plays:<id>` ledger key (`play_jev`,
  `play_confirm`, `play_watch`). The per-part renders are kept beside the output.


## Parity pipeline (VALORANT_PARITY_ENABLED)

Off by default. With this flag on, \`--pipeline\` registers the recording, transcribes
the owner's mic track with local faster-whisper (skipped when owner rows exist) and
writes \`WORKSPACE/valorant/<id>-montage.mp4\`, \`<id>-story.mp4\` and \`<id>-funny.mp4\`,
all 1080x1920 at 30 fps and normalised to -14 LUFS. \`<id>-parity.json\` beside them
records the windows, titles, paraphrased captions, callouts and sounds.
\`--no-render\` writes only that plan. This flagged path does not call Jev, the clip
trimmer or the critic.

It requires both \`WORKSPACE_DIR\` and \`DATABASE_PATH\` to be set explicitly in the
environment. Without them it stops; it never falls back to a default database.
Registration only adds a missing asset and never changes an existing row.

- \`VALORANT_PARITY_KACHING_PATH\`: original ka-ching file, played at 1.3x on multi-kill
  or knife payoffs, at most three per Short.
- \`VALORANT_PARITY_WOW_PATH\`: Anime Wow file, played on clutch banners.
- \`VALORANT_PARITY_WHISPER_MODEL\`: local model; empty = \`WHISPER_MODEL\`. If it is not
  cached, another cached model is used.
- \`VALORANT_PARITY_MONTAGE_TITLE\`, \`VALORANT_PARITY_STORY_TITLE\`,
  \`VALORANT_PARITY_FUNNY_TITLE\`: optional templates with \`{kills}\` and \`{round}\`.
- \`SHORTS_TITLE_FONT_PATH\`: title font, normally Barlow Condensed ExtraBold. The title
  shows for 4 seconds.
