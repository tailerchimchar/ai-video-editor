# Codebase Tour (plain language)

What every file does, the real data flow, and **which parts are solid
vs. known-shaky** — so you can fine-tune with eyes open. No jargon.

## The one-sentence model

Find cheap "maybe interesting" moments with zero AI → ask one small LLM
call to score/keep them → cut the kept ones into tidy folders. Source
videos are never modified; everything is read-only + outputs to a
separate workspace.

## Walkthrough (follow a request through it)

```
scan ─▶ assets table ─▶ candidates ─▶ rank (1 LLM call) ─▶ highlights folder
```

| File | Plain English | Trust |
|---|---|---|
| `main.py` | Boots the FastAPI app, wires routers. | solid |
| `config.py` | Every setting/knob (`.env`). One place. | solid |
| `database.py` | SQLite tables + raw SQL. Postgres-portable. | solid |
| `models.py` | Request/response shapes; `CandidateSource` list. | solid |
| `routers/assets.py` | `scan` walks the Outplayed folder → DB rows. | solid |
| `routers/clips.py` | Trim one clip (background job). | solid |
| `routers/projects.py` | Timeline + render a rough cut. | solid (Phase 1) |
| `routers/analyze.py` | The Phase-2 HTTP layer: candidates / rank / rankings / highlights / batch jobs. Polled via `/jobs/{id}`. | solid |
| `editing.py` | The single shared ffmpeg `trim_clip`. | solid |
| `candidates/probe.py` | ffprobe duration. | solid |
| `candidates/service.py` | **The orchestrator.** Decides which sources run for a video and assembles candidate rows. Start here to understand flow. | solid |
| `candidates/audio.py` | Decodes audio once → per-second loudness → loud-region candidates. | solid |
| `candidates/riot.py` | Riot ACCOUNT/MATCH-V5: who you are → match history → pick the match by filename time → your kills. Confidence-graded. | **data solid; match-pick is the historically fragile part** |
| `candidates/calibrate.py` | Tries to auto-find the recording↔game offset by aligning kills to loudness. | **shaky — can be confidently wrong; fallback only** |
| `candidates/ocr.py` | Reads the on-screen clock off a frame (tesseract) as a backup offset check. | **best-effort; fails on windowed captures** |
| `ranker.py` | The only paid step. One `messages.parse` scores the whole candidate batch (keep + funny/hype/story). Spend-capped. | solid |
| `highlights.py` | Cuts kept suggestions into `highlights/<game>/<date>_<champ|time>/` + `index.md/json`. Per-source clip-window strategies. | solid |
| `tracing.py` | Langfuse init. (Token usage not captured — see roadmap.) | partial |
| `mcp_server.py` | Thin MCP adapter over the HTTP API (no logic of its own). | solid |

## The offset problem (the thing that ate this week)

Riot tells us *when* a kill happened on the **game clock**. Your video
file starts at some unknown point (loading screen). The gap between them
is the "offset". Getting it wrong = clips full of walking, no kills.

- `calibrate.align_offset` tries to guess it from audio — **it lies
  confidently**, don't trust it.
- `ocr.verify_offset` tries to read the on-screen clock — **dies on
  windowed/overlay captures** (yours).
- **What actually works:** `RIOT_OFFSET_OVERRIDE_SECONDS` — one number
  you measure once from a wide calibration clip (`true offset =
  VOD_position_of_a_kill − its_Riot_game_clock`). `service.py` uses it
  verbatim and skips the guessers. `index.md` shows
  `offset_source: manual_override` so you know it's the trustworthy run.
  **It is one number for one recording.** It is global in `.env`, so it
  silently applies to every recording fetched after it is set: unset it
  once that recording is done. On 2026-11-29 the PC still had `-17` from
  the Jhin VOD and rendered three later rounds with it while the laptop had
  calibrated them at -10.9, 39.2 and 8.2; every kill, ka-ching and hook
  clip landed on the wrong seconds. The offset now travels with
  `story-push` / `story-pull` (`assets/<stem>/offset.json`, data-sync spec
  D18) and `story-render` reads it from the cached `riot/<asset>/meta.json`.
- The real long-term fix is **CV detection** (see roadmap): find kills
  from the pixels, and the offset question disappears.

## Sound effects: baked or the narration page's (2026-12-01)

Two owners, chosen per join (`JoinOptions.sfx`). Baked: `story/render.py`
`_with_sfx` mixes the ka-ching / death on each chapter part, `story/join.py`
adds the whoosh at every swipe. Narration: `render_story(sfx=False)` skips
the mix and writes `StoryPlan.sfx_baked=False`, the join passes no whoosh,
and `narration/sfx_service.py` seeds `SfxCue`s into the session (chapter
events through the story plans and `effect_time_map`, hook-pick events,
one whoosh per piece start + 0.25 s), keyed in `sfx_seen` so a deleted cue
never comes back and a new kill still gets one. `narration/mix.py` adds the
cues to the game bus after the region levels, before the sidechain duck.
`story/apply_edits.py` re-renders any round whose `sfx_baked` disagrees
with the map, so switching a video over is one `--apply-edits --sfx
narration`.

## Where to poke when fine-tuning

- Clip length / context: `HIGHLIGHT_PRE_SECONDS` / `_POST_SECONDS`.
- Which moments survive: `ranker.py` system prompt + `keep` logic.
- Offset for a recording: `RIOT_OFFSET_OVERRIDE_SECONDS` in `.env` while
  that recording is fetched, then unset; afterwards it lives in
  `riot/<asset>/meta.json` and travels with `story-push`.
- New candidate source: add `candidates/<x>.py` → register in
  `service.compute_candidates` → add to `CandidateSource`. Nothing else
  changes (open/closed).
- New clip-window behavior: add a `_window_*` in `highlights.py` +
  registry entry.

## Honest state

Phases 1–2 + highlights + MCP are solid and do real work. The Riot
*kill data* is accurate. The Riot *correlation/offset* is the fragile
corner — usable now via the manual override, properly fixed later by CV.
Everything else (scan, audio, ranking, highlights, batch) is dependable.
