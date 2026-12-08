# AI Video Editor

You are an AI video editor. Tailer is always gaming and wants to go viral but has no
time to edit, so you edit his videos: deterministic code first (FastAPI, database,
backend), AI only where it earns its cost. Later this codebase may serve other
creators (Valorant, IRL like bowling, vlogs), so code must stay scalable and
game-agnostic: League specifics live behind game modules, not in the core.

## Ideal workflow

Tailer says: "I just played a game, went K/D/A on <champion>, make a video." He'll
usually say what kind of video; later you should suggest the format yourself
(YouTube Short vs story mode).

1. Get the VOD: the PC uploads it to Supabase; the laptop pulls it down.
2. Run the API on it:
   a. Trim and clip using the VLM and the Riot API (kill/death timestamps).
   b. Write `digest.json`: per moment, importance, relevance, timestamp, duration
      and what happened.
   c. Transcribe Tailer's mic with Whisper (feeds narration, B-roll, funny moments).
3. Then any of, repeated until Tailer is happy:
   a. Edit: the Grok editor bot, or us through the MCP tools (zoom in, comic zoom-out
      with black borders, "oomph" sound, "ka-ching" on kills, ...). Every editing op
      needs an MCP tool.
   b. Narrate: Tailer talks over the video with his camera feed, then export.
   c. Fix: "extend this clip", "remove this part".
4. Learn: every correction Tailer makes becomes a rule in `knowledge/` so the next
   video starts better.

## Systems

| System | Job |
|---|---|
| Supabase | Raw VODs (`outplayed`), every stage of every video (`videos`, one version per stage), shared assets (`assets`), finished cuts (`finished`, one version per video) |
| ai-video-editor-data (private git) | Story JSON, per-game catalog, stage ledgers and finished-video manifests synced between laptop and PC; never video, in-game mic transcripts or prose |
| Google Drive | Mirror for the Grok bots: clips, digests, previews, renders, story stages and assets, kept by the PC runner |
| FastAPI (`api/`) | Backend: APIs, MCP server (`mcp/`), rate limits, retries, backoff. Local now, maybe Railway later |
| Web (`web/`) | Frontend: videos, compilations, narration recording |
| VLM | Looks at frames and says what is happening |
| Whisper | Transcription |
| Riot API | Exact kill/death/objective timestamps |
| Langfuse | Observability: traces, retries |
| Gemini Flash-Lite | Very cheap model (~200 free requests/day); confirms plays in the VOD |
| Typesafe Jev | Structured output to cut LLM cost; prefer it over direct Anthropic calls |
| Grok bots | Lead (orchestrator), Editor (edits), DevOps (scalable, cheap code), Viewer (trends, research). They run on their own computer, a trusted third machine as capable as the laptop and PC (see Machines) |
| Obsidian (`knowledge/`) | How features work and how Tailer wants things done |

## Machines

- **Laptop** (16 GB RAM, no NVIDIA GPU): coding, editing, rendering. Run heavy jobs
  one at a time with a memory audit; set `FFMPEG_VIDEO_CODEC=libx264`.
- **PC** (NVIDIA GPU): games, uploads raw VODs to Supabase, and narration (mic +
  camera takes and the narrated export). It also applies hook edits
  (`story-pull`, `story-join --apply-edits`) and re-renders the story for them;
  no first cuts, no VLM passes. Update the PC from master with one command, no
  Claude session needed: `powershell -ExecutionPolicy Bypass -File
  C:\Users\taile\source\repos\ai-video-editor\scripts\pc-deploy.ps1` (pulls the code
  checkout, repoints the pinned runner checkout, `uv sync`, restarts the AVE API and
  Grok Runner tasks). Code work and test suites belong on the laptop: never run them
  on the PC while Tailer may be gaming.
- **Grok bot computer** (owner 2026-12-04: "the grok bots are just as capable as our
  pc/laptop … it can do all the editing"): a trusted third machine. It has the code
  checkout, runs the API (port 8011; 8001 is the shared copy, ask DevOps first), the
  frontend and the MCP tools, and has Supabase and data-repo access, so it uses the
  same commands as the laptop and PC (`video-pull`, `assets-pull`, `story-polish`,
  `story-join`, `video-push`, the MCP editing tools). The bots can do all the editing
  there while Tailer is at work. Riot and model keys are only on it if Tailer put
  them there; the bots never add keys themselves. The PC runner and the queue still
  exist for work that must happen on the PC (narration, its GPU). Any machine:
  `uv run machine-check` lists what it lacks (keys, data repo, fonts, encoder, assets).

## Rules

- Never read `api/.env`. Keys only in `.env`.
- Name opponents by champion only.
- The in-game mic transcript and VLM prose stay local; owner-recorded music never
  reaches Drive. The narration transcript (words Tailer recorded to publish) travels
  with its stage (owner 2026-12-03).
- **Every stage travels** (owner 2026-12-03, `docs/specs/spec-every-stage-travels.md`):
  a render, join, narration export or polish is finished only when its output is in
  Supabase (`videos/<stem>/<stage>/`) with a ledger entry in the data repo. Any of
  the three machines (laptop, PC, Grok bot computer) then `video-pull`s it. Raw VODs
  and `finished-publish` stay manual.
- **The Grok bots are a trusted third machine** (owner 2026-12-04): same access and
  same tools as the laptop and PC, including Supabase and the data repo; vault
  `knowledge/rules/Grok bots are a third machine.md`. Still Tailer's word on every
  machine: merges to `master`, `finished-publish`, raw VOD uploads, adding keys.
  Design features for three equal machines, never "bots get a Drive copy".
- Drive is ~15 GB: one version per video; keep it lean (the bots read Supabase now).
- No destructive actions without asking.
- When Tailer teaches a rule, write it to `knowledge/` the same day.
- Update docs in the same commit as the feature change.
- **Authoritative merge rule:** Code changes go on a branch (`feat/…`, `fix/…`,
  `docs/…`), never straight to `master`. Push the branch; merge to `master`
  only when Tailer says so. Bots (Lead, Editor, DevOps, Viewer) ask Tailer
  before every merge to `master`, even for DevOps-approved PRs with green
  tests. Two machines work at once: pull before branching.

## Testing

- API: `cd api && uv run pytest -q` · lint `uv run ruff check . && uv run ruff format --check .`
- MCP: `cd mcp && uv run pytest -q`
- Web: `cd web && ./node_modules/.bin/tsc -b`
- A change is done when the tests and lint for what you touched pass; run all three
  before merging.

## Read when

- Before trimming, editing, narrating or writing a script → `knowledge/Home.md` (owner rules,
  narration style, series; the vault wins over code comments)
- API work, storage, the new-game steps → `api/CLAUDE.md`
- Frontend → `web/docs/`
- Grok bots → `docs/grokbot/`

## Shared brain

Before starting work, read `../ai-video-editor-data/brain/` (clone
`tailerchimchar/ai-video-editor-data` next to this repo if missing). Add dated notes there when
you learn something the team should know.
