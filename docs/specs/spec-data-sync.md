# Spec: story data sync between the laptop and the PC (clip edits phase 1b)

Status: Built 2026-11-28 on feat/data-sync. Builds on `spec-clip-edits.md` phase 1
(`feat/clip-edits`). Baseline commit: 9a68373.

## Problem

The hook editor runs on the PC, but applying an edit (`story-join --apply-edits`)
re-renders the touched game's story from the raw recording, and the inputs for
that live only on the laptop. Today the owner moves files by hand both ways.
Everything the PC lacks is small JSON; the PC already has the raw recordings,
the Riot data and the better GPU.

## Goals

- One command on the laptop publishes a game's story data; one command on the
  PC fetches it. After that the whole loop (watch, edit the hook, apply,
  re-join, narrate, export) runs on the PC.
- Nothing private leaves either machine: the allowlist is the only thing that
  travels, and tests pin it.
- Deterministic: the same JSON renders the same cuts and the same length on
  either machine, so the narration pin (`pinned_intro_s`, 0.01 s tolerance in
  `narration/service.py`) holds across a PC re-render.

## Non-goals

- Syncing renders or any video. Each machine renders its own.
- Automatic sync, watchers, or an API route. Commands only, run by the owner or
  by Claude in a session.
- Bot access. ~~The Grok bots never see the data repo.~~ Superseded 2026-12-04: the Grok bot computer is a trusted third machine with its own checkout (spec-every-stage-travels D11).
- Chapters, Jev re-rating, the rule proposer (phases 2 and 3 of clip edits).

## Where the data lives: a private git repo

`ai-video-editor-data`, private, owned by the owner, cloned on both machines
beside the code checkout (default `../ai-video-editor-data` relative to the repo
root, overridable with `DATA_DIR` in `.env`). Why git and not Supabase or the
queue repo: both machines already have git and GitHub access; every chapter
window gets history and a diff; the queue repo is read by the bots;
`ai-video-editor` is public. Per game the data is well under 1 MB.

Layout, keyed by names that are identical on both machines (asset ids are
random per machine, so they never appear in the repo):

```
rounds/<round>/story.json            # the chapter plan (asset_id rewritten, see below)
rounds/<round>/requests.json         # extends, cuts, clip_edit sources
assets/<recording-stem>/plays.json   # the frozen plays file
assets/<recording-stem>/early_confirm.json  # early-game vision cache, when present (on disk: riot/<asset>/)
assets/<recording-stem>/offset.json  # {offset_s, offset_source}: the recording's game-clock offset (on disk: riot/<asset>/meta.json)
assets/<recording-stem>/mic.json     # {stream_index, method, activity}: no speech in it
joined/<stem>.join.json              # join map v2
joined/<stem>.chapters.txt
joined/<stem>.edits.json             # the PC's pending hook edits, when present
# added 2026-12-02 by spec-finished-archive.md (catalog + archive):
rounds/<round>/digest.json           # panel digest, refused when a speech key is found
assets/<recording-stem>/match.json   # Riot summary: champion, K/D/A, result, length; no identities
assets/<recording-stem>/highlights.json  # highlight clips cut from the recording
pool/<YYYY-MM>.json                  # month pool index, asset ids -> recording stems
joined/<stem>.session.json           # narration session (takes stay local); pull writes it only when absent or with --session
finished/<stem>.json                 # finished-video manifest, written by finished-publish
```

`<round>` is the story round name (for example `2026-11-26_0033_xayah_…`),
`<recording-stem>` is the recording's filename without extension
(`League of Legends_11-26-2026_0-50-1-483`), which Outplayed writes identically
on the PC and which the laptop keeps when it pulls the VOD from Supabase.

## The allowlist, and what never travels

Push copies exactly the files above and nothing else. The round directory also
holds `story.mp4`, `parts/` and `critique.md` (VLM prose): not copied. The panel
directory (`panel/<round>/`: `transcript.json`, `paraphrase-debug.json`,
`brief.md`, expert JSON that quotes the mic) is not copied at all: plays-mode
rendering does not read it (`render_round` with `plays=True` reads the Riot
timeline, the asset, the plays file, the mic stream index and the early cache).
`plays/<asset>.prose.json` (VLM prose) is not copied. `riot/` is not copied:
each machine fetches its own from the Riot API, and `match.json` names other
players. The one exception is the offset: `meta.json`'s `offset_s` and
`offset_source` travel as `offset.json` (D18), because the offset belongs to the
recording and a render on either machine must put Riot events on the same
seconds. The test suite asserts, on a fixture workspace that contains every one
of these excluded files, that push writes only the allowlisted paths.

## Asset id mapping

- `story-push <round>`: reads `story/<round>/story.json`, looks the asset up in
  the local `assets` table (`SELECT path FROM assets WHERE id = ?`), derives the
  recording stem from the path's basename, writes `story.json` with
  `"asset_id": "<recording-stem>"` to the repo, and copies `plays/<asset>.json`
  and `mic/<asset>.json` under `assets/<recording-stem>/`.
- `story-pull <round>`: reads the repo's `story.json`, resolves the stem to a
  local asset (basename match on `assets.path`, both `/` and `\` separators;
  exactly one row required), writes `story/<round>/story.json` with the local
  id, copies `requests.json` and `early_confirm.json`, writes
  `plays/<local-id>.json` and `mic/<local-id>.json`, and `riot/<local-id>/early_confirm.json`;
  when this machine already has `riot/<local-id>/meta.json`, the repo's
  `offset.json` is written into it (`offset_s`, `offset_source`, and
  `offset_note: "synced from the data repo (story-pull)"`), so the next
  `story-render` here uses the same offset as the machine that pushed. Without
  a local Riot cache nothing is written: the fetch comes first, and the next
  pull patches it. No local asset: refuse with
  "recording <stem> is not in this machine's library: scan the Outplayed folder
  or pull the VOD from Supabase first". Two rows: refuse and list them.
- Joined files are copied as they are on push: the join map carries round names and
  chapter ids, never asset ids (pinned by a test over `JoinMap`). On pull the
  map's `video`, `games[].story_json` and `games[].digest_json` are rewritten to
  this machine's workspace paths, so the map points at files that exist here.

## Commands

Both are CLI scripts in `api/pyproject.toml`, no API route, no MCP tool (the MCP
server fronts the API, and the API is what the Grok editor bot talks to; the
data repo stays out of the bots' reach by having no route at all).

```
story-push <round-or-stem> [--dry-run]
story-pull <round-or-stem> [--dry-run]
```

- A joined stem (`joined_2026-11-26_xayah-kaisa-yunara`) means the joined files
  plus every round in the map's `games`.
- `--dry-run` prints the files that would move, with sizes, and touches nothing.
- Git behaviour, both commands: `DATA_DIR` must be a clean checkout on its
  default branch, else refuse. Pull: `git pull --ff-only`, then copy into the
  workspace, overwriting (the repo is the truth once you pull; `--dry-run`
  first if unsure). Push: `git pull --ff-only`, copy into the repo, `git add`
  only the allowlisted paths, commit `push <round> from <hostname>` (nothing
  to commit: say so, exit 0), `git push`. A non-fast-forward or a dirty tree
  is an error with the git message shown. Never `--force`, never a rebase.
- Pull never overwrites pending work: if `story/<stem>.edits.json` exists and
  differs from the repo's copy (or the repo has none), pull refuses with
  "pending hook edits on this machine for <stem>: apply or discard them first".
- Files whose content is already identical on the destination are skipped, so
  `--dry-run` shows only what will change. When pull changes a round's
  `story.json` or `requests.json`, it also writes `story/<round>/story.stale`
  (one UTC time line); the next `--apply-edits` re-renders that round and removes
  the marker. Renders are never deleted.
- Push removes `joined/<stem>.edits.json` from the repo when the local edits file
  is gone (applied), so a later pull does not bring it back; `--dry-run` shows
  `joined/<stem>.edits.json  removed`.
- Push refuses a round that was not cut from plays (no chapter has a `play_id`):
  "round <round> was not cut from plays: re-render with --plays before pushing".
- `--dry-run` runs `git fetch` and, when origin is ahead, first prints "origin is N
  commits ahead: the real run pulls them first; this listing is from the local
  checkout". It never pulls.
- Output: one line per file, then the commit hash (push) or the files written
  (pull). Exit 1 on any refusal with the reason on one line.

## Changes to apply-edits

`story-join --apply-edits` renders every round in the map whose
`story/<round>/story.mp4` is missing, after the extend step, for rounds it does
not re-render anyway, in map order; a `story.stale` marker from pull counts as
missing. It uses `plays=True` when the round's chapters carry play ids (same rule
as the re-render). So the first apply on the PC renders all three games once, and
later applies render only the touched game. `say()` reports "rendering <round>
(no story.mp4 on this machine)" or, for a marker, "rendering <round> (plan
changed since the last render on this machine)"; the marker is removed after
the render. Everything else in `apply_edits.py` is unchanged.

## Determinism check (one-time, manual)

After the first PC render, compare each round's `total_s` in the PC's
`story.json` with the laptop's (the pushed copy is in the repo history). They
must match to 0.01 s. Different encoders (`libx264` on the laptop, `h264_nvenc`
on the PC) change bytes, not cuts; a mismatch here is a bug to fix before the
PC loop is trusted.

The PC's `PLAY_CONFIRM_BACKEND` and model must equal the laptop's: the early-game
cache key carries the backend, so a different one misses the pushed cache and the
PC runs a vision pass.

## Docs

`api/docs/narration.md` and `knowledge/series/Story-join.md` get the PC loop;
`docs/handoff/laptop-2026-11-27.md` gets the push step replacing the by-hand
copy; root `CLAUDE.md` Machines table: the PC also applies hook edits and
re-renders the story for them (no first cuts, no VLM passes). The three-repo
layout (code public, queue for the bots, data private) goes in `api/CLAUDE.md`.

## Testing

- Unit: allowlist (fixture with every excluded file present), stem derivation
  from Windows and POSIX paths, pull with zero and two matching assets, join
  map carries no asset ids, dry-run touches nothing, git refusal on a dirty
  tree (temp repo), commit message, apply-edits renders missing rounds.
- Smoke on the PC (owner or Claude): `story-pull joined_2026-11-26_…`, then
  `story-join --apply-edits` on a test edit, then the narrate page.

## First use

1. Owner creates the private repo `ai-video-editor-data` on GitHub (or says
   the word and Claude runs `gh repo create --private`), clones it on both
   machines beside the code, sets `DATA_DIR` only if it is not beside the code.
   Commit a README and push it before the first `story-push` (a clone of an empty
   repo has no upstream: `git push -u origin main`).
2. Laptop, on `feat/data-sync`: `story-push joined_2026-11-26_xayah-kaisa-yunara`.
3. PC: `story-pull joined_2026-11-26_xayah-kaisa-yunara`, edit the hook on the
   narrate page, `story-join --apply-edits joined_2026-11-26_xayah-kaisa-yunara`.
   The first run renders three games (minutes on the GPU, not yet timed). Then the
   PC runs `story-push <stem>` so the repo holds the applied state (the edits file
   is removed from it).

## Decisions Log

| ID | Topic | Decision | Rationale | Source | Date |
|---|---|---|---|---|---|
| D1 | Where the data lives | Private git repo `ai-video-editor-data` beside the code | Both machines have git; history and diffs per chapter window; the code repo is public; the queue repo is read by the bots; Supabase stays raw VODs only | Interview | 2026-11-28 |
| D2 | What travels | JSON only, allowlist of 8 paths; no renders, no panel dir, no prose, no transcripts, no `riot/` | Plays-mode render needs none of the excluded files; privacy by construction | Interview | 2026-11-28 |
| D3 | Keys | Round name and recording filename stem; asset ids rewritten on push and pull | Asset ids are random per machine; the recording filename is identical on both | Interview | 2026-11-28 |
| D4 | Surface | CLI only (`story-push`, `story-pull`), no API route, no MCP tool | The API is the bots' surface; the data repo must stay out of their reach | Interview | 2026-11-28 |
| D5 | Trigger | Explicit commands, never automatic | Same rule as Drive and Supabase | Interview | 2026-11-28 |
| D6 | Conflicts | Fast-forward only; refuse on a dirty tree or a diverged branch | Two machines, one owner; a refusal is cheaper than a silent merge of chapter windows | Interview | 2026-11-28 |
| D7 | Missing renders | apply-edits renders any round with no `story.mp4` before applying | Lets the PC's first apply work without a separate render step | Interview | 2026-11-28 |
| D8 | `riot/` | Not synced; each machine fetches its own | Already present on the PC for all Nov 26 games; `match.json` names other players | Interview | 2026-11-28 |
| D9 | `mic/<asset>.json` | Synced | Holds the stream index only, no speech; without it the PC render would drop the mic-over-game audio mode | Interview | 2026-11-28 |
| D10 | PC role | The PC applies hook edits and re-renders for them; first cuts and VLM passes stay on the laptop | The laptop is where the VOD is analysed; the PC has the GPU for the edit loop | Interview | 2026-11-28 |
| D11 | Early cache and map paths | early_confirm.json keyed by asset under assets/<stem>/; pull rewrites the join map's video/story_json/digest_json to the local workspace | that is where cli.py reads the cache; the map must point at files that exist on this machine | Interview | 2026-11-28 |
| D12 | Pre-render placement | After the extend step, for rounds it does not re-render anyway, in map order; a `story.stale` marker counts as missing | The extend step may already render a round; no double render | Final review | 2026-11-28 |
| D13 | Stale renders | Pull writes `story/<round>/story.stale` when the plan changed; renders are never deleted | A later pull must not leave a render that no longer matches the plan, and deleting video is destructive | Final review | 2026-11-28 |
| D14 | Pending edits | Pull refuses over unapplied local edits; push removes an applied edits file from the repo | Neither machine silently reverts the other's edits | Final review | 2026-11-28 |
| D15 | Plays-only push | Push refuses a story with no `play_id` chapter | Only plays-cut stories re-render identically on the other machine | Final review | 2026-11-28 |
| D16 | Dry-run freshness | `--dry-run` fetches and prints a notice when origin is ahead | The listing must not look current when it is from a stale checkout | Final review | 2026-11-28 |
| D17 | VLM backend | The PC uses the same `PLAY_CONFIRM_BACKEND` and model as the laptop; documented, not enforced | The early cache key carries the backend | Final review | 2026-11-28 |
| D18 | Offset travels | `assets/<stem>/offset.json` (`offset_s`, `offset_source`) is pushed from `riot/<asset>/meta.json` and pulled into it; the rest of `meta.json` stays local | The PC rendered three rounds with its global `RIOT_OFFSET_OVERRIDE_SECONDS=-17` while the laptop had calibrated -10.9 / 39.2 / 8.2: kills, ka-chings and the hook all landed on the wrong seconds (owner 2026-11-29). The offset is a property of the recording | Drift Accepted | 2026-11-29 |

## Dependency Graph & Implementation Order

```
T1 data repo module (paths, allowlist, stem mapping, git ops)   <- tests on a temp repo + fixture workspace
T2 story-push / story-pull CLI                                  <- T1
T3 apply-edits renders missing rounds                           <- independent of T1/T2
T4 docs (narration.md, Story-join.md, handoff, CLAUDE.md files) <- T2, T3
```

T1 then T2 then T4; T3 in parallel with T1. One worktree, one branch
`feat/data-sync` off `feat/clip-edits`.
