# Spec: finished-video archive and the per-game catalog

Status: Built 2026-12-02 on `feat/finished-archive` (PC, owner asleep; plan
`docs/superpowers/plans/2026-12-02-finished-archive.md`). Builds on
`spec-data-sync.md` (the private data repo, `story-push` / `story-pull`) and
the Supabase storage module (`api/src/ai_video_editor/storage.py`).
Baseline commit: 29c92e4.

## Problem

A finished video today lives in three places with no record tying them
together: the narrated export on the PC's disk
(`story/_joined/<stem>/narration/narrated.mp4`), a copy on the bot Drive
(`renders/story-join/`, 15 GB, already 11 GB full, older cuts piling up), and
nothing else. When the owner wants a best-of montage in a few months, nobody
can answer "which games do we have, what happened in them, where is the raw
recording and where is the finished cut" without the laptop's workspace.

The owner's ask (2026-12-02): a spot for finished videos in the data repo and
in Supabase, and the per-game story and digest data in the data repo so a
montage can find clips later.

## What a data engineer would do (the shape)

One source of truth per kind of thing:

| Kind | Store | Why |
|---|---|---|
| Big immutable blobs (raw VODs, finished cuts) | Supabase Storage, 100 GB budget | Written once, rarely read; object storage is built for it |
| Small versioned metadata (manifests, catalog, plans) | The private data repo (git) | Diffs, history, grep-able from any machine |
| Sharing surface for the bots | Google Drive | Only while a bot needs the file; never the archive |

Drive is a cache, not an archive. The manifest in git says where the archive
copy is.

## Goals

- One command on the PC archives a finished video: the mp4 goes to Supabase
  once, and the data repo gets a manifest that names the games inside it,
  the raw recordings they came from, the Supabase key and (when known) the
  Drive copy and the YouTube link.
- The data repo carries enough per game that a future montage pass can list
  every game by champion, result and date, and every notable moment with a
  timestamp, without the laptop. The raw recording is then one
  `download_vod_from_cloud` away.
- The narration session JSON travels too, so a finished video can be
  re-exported on the PC after a plan change without re-narrating.
- Privacy by construction: the allowlist grows by named files only, tests pin
  it, and nothing with speech in it travels.

## Non-goals

- Searching or cutting the montage itself. This spec makes the material
  findable; the montage pipeline (month pool, `compile_*`) stays as is. A
  `finished-list` command that prints the catalog is the only reader built here.
- Uploading month-pool clips or any other video besides the finished cut
  (decision: index only; a montage re-cuts from the raw VOD).
- (Superseded 2026-12-03 by `spec-every-stage-travels.md`: takes, transcript and
  stems now travel with the `narration` stage.) Take audio leaving the PC. The
  session JSON names take files; the files
  stay local.
- Automatic uploads, routes, or MCP tools. Same rules as raw VODs and the data
  repo: commands only. (Superseded 2026-12-04: the Grok bot computer is a trusted third machine with Supabase and the data repo, spec-every-stage-travels D11; `finished-publish` is still the owner's word.)
- Deleting anything on Drive. The command reports older Drive copies of the
  same video; the owner says the word.

## Supabase: the `finished` bucket

A private bucket, `finished` (`STORAGE_FINISHED_BUCKET`), counted against the
same `STORAGE_MAX_TOTAL_GB` budget as `outplayed` (`managed_buckets()` gains
it). Keys, one folder per video:

```
finished/<stem>/<stem>.mp4                # the narrated export, as is
finished/<stem>/<stem>.meta.json          # the manifest below, verbatim
```

`<stem>` is the joined stem (`joined_2026-11-26_xayah-kaisa-yunara`) or, for a
single-game story, the round name. One version per video: a second publish of
the same stem replaces both objects after a confirmation line
("finished/<stem> exists (773 MB, 2026-12-02): replace? [y/N]"); `--replace`
skips the question for scripted use. The budget check runs before the upload
with the replaced bytes subtracted, exactly as `upload_vod` does.

## The data repo: manifest and catalog

Additions to the layout in `spec-data-sync.md`, all JSON, all under 1 MB per
game:

```
finished/<stem>.json                 # manifest (below)
joined/<stem>.session.json           # narration session: takes, regions, cues, mix
rounds/<round>/digest.json           # the panel digest (moments with timestamps)
assets/<recording-stem>/match.json   # Riot summary: champion, K/D/A, result, length
assets/<recording-stem>/highlights.json  # highlight clips cut from this recording
pool/<YYYY-MM>.json                  # month pool index, asset ids -> recording stems
```

### `finished/<stem>.json`

```json
{
  "stem": "joined_2026-11-26_xayah-kaisa-yunara",
  "kind": "joined",
  "title": null,
  "published_at": "2026-12-02T07:38:00Z",
  "duration_s": 743.91,
  "size_bytes": 773755257,
  "sha256": "…",
  "rounds": ["2026-11-26_0235_xayah_5-0-2", "2026-11-26_0033_kaisa_7-1-3", "2026-11-25_2359_yunara_6-0-5"],
  "recordings": ["League of Legends_11-26-2026_2-51-19-0", "…"],
  "supabase": {"bucket": "finished", "key": "joined_…/joined_….mp4"},
  "drive": {"file_id": "1O9iSkT16kvtJjcNdeY8ClnWnul5esHOg", "path": "renders/story-join/joined_….narrated.mp4"},
  "youtube_url": null,
  "narration": "joined/joined_….session.json",
  "sfx": "narration"
}
```

`title` and `youtube_url` are the owner's to fill in later (`finished-publish
--title … --youtube …` edits the manifest without re-uploading). `rounds` and
`recordings` come from the join map and the library, in map order.

### `joined/<stem>.session.json`

The narration session as saved by the API (`takes`, `camera`, `mix`,
`game_regions`, `camera_regions`, `pinned_intro_s`, `sfx`, `sfx_seen`,
`video_fingerprint`). Takes carry a media file name, not a path, and no
speech; the files stay under `story/_joined/<stem>/narration/` on the PC. A
pull writes it back only when this machine has no session for the stem, or
with `--session` (same guard as pending edits: never overwrite live narration
work silently).

### `rounds/<round>/digest.json`

Copied from `panel/<round>/digest.json`. It already goes to Drive for the bots,
so it is shareable by policy, and it holds no speech: `voice` is an energy
label, `commentary` carries energy and beat fields. A test pins that the pushed
digest has no key named `transcript`, `text`, `words`, `paraphrase` or
`quote` at any depth. Rounds that were cut before the panel existed have no
digest; push says so and goes on.

### `assets/<recording-stem>/match.json`

The same block `vod_label` already writes into the Supabase sidecar: champion,
kills, deaths, assists, win, game duration, game version, queue id, match id,
recorded_at (local, from the file name), recording length. Built from the local
Riot cache (`riot/<asset>/match.json` + `meta.json`); never the puuid or the
Riot ID, and never other players (the data-sync rule D8 keeps the full
`match.json` local). No Riot cache: the file is skipped with a notice.

### `assets/<recording-stem>/highlights.json`

One entry per highlight clip cut from the recording: `file` (name only),
`start_s`, `end_s`, `event` (kill, multi_kill_2, hype_callout, …), `source`
(`riot_api`, `overwolf_game_event`, …). Built from the library's clip rows for
the asset plus the files under `highlights/<game>/<session>/`. Empty list when
the recording was never cut.

### `pool/<YYYY-MM>.json`

`month_pool/<YYYY-MM>/index.json` with `asset_id` replaced by the recording
stem (rule D3: asset ids never enter the repo) and `file` kept as a name. The
clips stay on the laptop.

## Commands

```
story-push <round-or-stem> [--dry-run]       # grows: also the catalog files above
story-pull <round-or-stem> [--dry-run] [--session]
finished-publish <stem> [--dry-run] [--replace] [--drive] [--title …] [--youtube …]
finished-list [--champion X] [--since YYYY-MM-DD]
```

- `story-push` writes every catalog file it can build and lists the ones it
  skipped, with the reason (no digest, no Riot cache, no clips). The allowlist
  grows from 9 to 15 patterns; the fixture test that asserts "only the allowlist
  travels" gets every new excluded neighbour (panel transcript, expert JSON,
  `riot/match.json`, `plays/*.prose.json`, take media).
- `finished-publish <stem>`: finds the export
  (`story/_joined/<stem>/narration/narrated.mp4`, or `story/<round>/narration/narrated.mp4`),
  refuses when it is older than the session's last save ("narrated.mp4 is
  older than the session: export first"), hashes it, checks the budget,
  uploads mp4 and meta to `finished`, writes the manifest and the session
  JSON into the data repo through the same git wrapper as `story-push`
  (clean tree, fast-forward only, commit `publish <stem> from <hostname>`),
  and prints the Supabase key, the commit and the size. `--drive` also uploads
  the mp4 to Drive under `renders/story-join/<stem>.narrated.mp4` through
  `GuardedUploader` (the music guard still applies), records the file id in
  the manifest, and lists any other Drive files whose name starts with
  `<stem>` with their sizes, without deleting them. `--dry-run` prints the
  plan and touches nothing.
- `finished-list` reads `finished/*.json` and prints one line per video
  (date, stem, champions and K/D/A from the recordings' `match.json`, size,
  YouTube link or `unpublished`). It is the smoke test that the catalog is
  enough to find things.

All four are CLI scripts in `api/pyproject.toml`. No API route, no MCP tool
(rule D4 of data sync: the API is the bots' surface).

## Ownership and machines

- `finished-publish` runs on the PC: that is where the narrated export is.
- `story-push` with the catalog files runs on whichever machine cut the game
  (the laptop) and again on the PC after narration, which is when the session
  JSON exists; each push adds what its machine has.
- Nothing here runs while the owner is gaming; an upload of 0.8 GB took 9
  minutes on 2026-12-02 and is network-bound only.

## Docs

`api/CLAUDE.md` storage table gets the `finished` bucket and the catalog
rule; `docs/specs/spec-data-sync.md` layout block gets the new paths with a
pointer here; `ai-video-editor-data/README.md` lists the folders;
`knowledge/series/Story-join.md` gets the "after export: finished-publish"
step; the root `CLAUDE.md` Systems table: Supabase holds raw VODs and
finished cuts.

## Testing

- Unit: new allowlist patterns and the excluded-neighbours fixture; manifest
  builder from a join map + library rows; `match.json` carries no puuid, Riot
  ID or other players; digest key scan; pool index asset-id rewrite; session
  pull guard; `finished-publish` refuses a stale export; budget projection
  with the replaced bytes; `--dry-run` touches nothing (temp repo); Drive
  listing names older copies and deletes nothing.
- Smoke on the PC: `finished-publish joined_2026-11-26_xayah-kaisa-yunara
  --dry-run`, then for real; `finished-list` shows one line with Xayah, Kai'Sa
  and Yunara.

## First use

1. Create the `finished` bucket in the Supabase project (private), or let the
   command do it on first run (`create_bucket` with `public=false`).
2. PC: `finished-publish joined_2026-11-26_xayah-kaisa-yunara` (the Drive copy
   already exists: pass `--drive-id 1O9iSkT16kvtJjcNdeY8ClnWnul5esHOg` so the
   manifest records it without a second upload).
3. Laptop, once the Yunara 12/3/12 and Kalista 19/11/18 games are cut:
   `story-push` each round, and the catalog starts filling.

## Decisions Log

| ID | Topic | Decision | Rationale | Source | Date |
|---|---|---|---|---|---|
| F1 | Where finished videos live | Supabase, private `finished` bucket, one folder per stem, one version | Blobs belong in object storage; Drive is 15 GB and is the bots' surface; the owner asked "what would a data engineer do" and chose this | Interview | 2026-12-02 |
| F2 | Record of a finished video | `finished/<stem>.json` manifest in the data repo | Git gives history and grep; it is the catalog layer | Interview | 2026-12-02 |
| F3 | Re-export later | The narration session JSON travels (`joined/<stem>.session.json`); take audio stays on the PC | Owner chose "session JSON into the data repo"; mic audio is local-only by rule | Interview | 2026-12-02 |
| F4 | Per-game catalog | digest, month pool index, Riot summary, highlight clip list all travel | Owner ticked all four "hoping it makes montages easier"; each is small JSON and free to build | Interview | 2026-12-02 |
| F5 | Month pool clips | Index only, clips stay on the laptop | A montage re-cuts from the raw VOD in Supabase; keeps storage flat per game | Interview | 2026-12-02 |
| F6 | Riot summary | Same fields as the Supabase label (`vod_label`), no puuid, no Riot ID, no other players | Reuses code that already exists; D8 of data sync keeps the full match local | Design | 2026-12-02 |
| F7 | Drive | `--drive` uploads a copy and lists older copies; never deletes | One-version rule on Drive is enforced by the owner's word, not by code (no destructive actions without asking) | Design | 2026-12-02 |
| F8 | Surface | CLI only, PC runs publish | Same as data sync D4/D5; the export only exists on the PC | Design | 2026-12-02 |
| F9 | Stale export guard | Publish refuses when `narrated.mp4` is older than the session's last save | The archive must hold what the owner last heard, not an earlier export | Design | 2026-12-02 |
| F10 | Session pull guard | Pull writes the session only when none exists locally, or with `--session` | Never overwrite narration work in progress silently (same spirit as D14) | Design | 2026-12-02 |

## Dependency Graph & Implementation Order

```
T1 storage: finished bucket, key helpers, budget, upload_finished   <- unit tests without network
T2 data_sync: 6 new allowlist patterns + catalog builders            <- fixture workspace tests
T3 finished-publish / finished-list CLIs                             <- T1, T2
T4 docs (api/CLAUDE.md, spec-data-sync, data README, Story-join.md, root CLAUDE.md) <- T3
```

T1 and T2 in parallel, then T3, then T4. One branch `feat/finished-archive`
off `master`, built on the laptop.
