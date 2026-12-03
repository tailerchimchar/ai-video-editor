# Spec: every stage travels (video sync for two machines and the bots)

Status: Approved by the owner 2026-12-03 ("sure yes do it"). **2026-12-04: D3 is
superseded by D11** (the Grok bot computer is a trusted third machine with
Supabase, the data repo, the API and the MCP tools), so Phase 3 below is being
re-scoped: the Drive mirror is likely unneeded; open questions sent to the bots. Phase 2
(`story-polish`: ops, renderer, route, MCP tool, `finished-publish --polished`)
built on `feat/story-polish` 2026-12-03 (PC night window); Phase 1 (T1–T4:
`video-push` / `video-pull` + ledger, `assets-push` / `assets-pull`,
`narration-transcribe` + stems, auto-publish from story-join, the export and
story-polish) built on `feat/stage-sync` 2026-12-03 (laptop); Phase 3 not
built. Phase 1 deviations: the SFX cue sheet is `narration/stems/cues.json`
(`narration/cues.json` already holds the owner's cue markers); `story.json`,
`join.json` and `chapters.txt` stay in the data repo only (asset ids are
swapped per machine there); item icons are not in `assets` (Data Dragon
refills the cache on a miss); `story-render` does not auto-publish yet (its
rounds go up with the next `story-join` or `video-push`). Build on
the laptop (plan via `superpowers:writing-plans`, then SDD); the PC only
redeploys. Builds on `spec-data-sync.md` (private data repo, `story-push` /
`story-pull`), `spec-finished-archive.md` (`finished` bucket, manifests) and
`docs/grokbot/` (Editor bot, runner, Drive layout). Supersedes the
"take audio never leaves the PC" and "no automatic uploads" non-goals of
those two specs; see D1, D3, D4.

## Problem

Only the two ends of the pipeline move between machines today: the raw VOD
(Supabase `outplayed`, pullable) and the final narrated export (Supabase
`finished`, written by a PC-only CLI, **with no download command anywhere**).
Everything in between lives on one disk:

| Artifact | Stuck where | Needed by |
|---|---|---|
| Round renders, hook clips, joined mp4 | laptop or PC `story/` | the other machine, bots |
| Narration takes, session, `narrated.mp4` | PC | laptop, bots |
| Narration transcript | PC, made by hand, no code produces it | laptop, bots (captions) |
| SFX, outro music, subscribe overlay, gong, item icons | per machine, half of it a stale one-off snapshot in the `workspace` bucket | both machines, runner |
| Polish (captions, zoom, icon pop, side-eye, end card) | `scripts/polish_narrated_xky.py`, hardcoded paths | everyone |

On 2026-12-02 the owner lost a working day because the new narrated export
existed only on the PC. The Editor bot cannot touch a story at all: its plan
targets a `compilation_id`, its ops are zoom / focus / caption, and it never
sees narration, transcripts, audio or SFX.

Owner's ask (2026-12-03): "anything you make needs to be distributed either
on drive or supabase… i want grokbot to be able to edit and grab from
supabase/drive and all code and same with laptop", and the Editor bot
"needs all of that stuff" (transcripts, audio, sound effects).

## The shape

One rule: **a stage is finished when its output has left the machine.** Every
producer publishes its own output when it completes. No human step, no "it's
on the PC".

| Kind | Store | Why |
|---|---|---|
| Blobs at every stage (renders, takes, stems, exports, assets) | Supabase Storage, bucket `videos` (+ `assets`), Pro plan, 100 GB included | Written once per version, read by whichever machine needs it; object storage is for this |
| Pointers and small state (stage ledger, sessions, cues, transcript) | The private data repo | Diffs and history; both machines already sync it |
| What the bots work from | Google Drive, mirrored by the PC runner | Bots have Drive and nothing else (D3) |

Supabase is the source of truth for bytes, the data repo for "what exists and
where", Drive is a mirror the runner keeps for the bots. Each store keeps
**one version per stage per video** (D6).

## Stages and what travels

Key prefix in bucket `videos`: `<stem>/<stage>/…`, where `<stem>` is the
joined stem (`joined_2026-11-26_xayah-kaisa-yunara`) or a round name for a
single-round story. The data repo gets `videos/<stem>.json`, the **stage
ledger**: per stage `{key, bytes, sha256, built_at, machine, drive_id}`.

| Stage | Files | Producer (auto-publishes) | Drive mirror for the bots |
|---|---|---|---|
| `rounds/<round>` | `story.mp4`, `story.json` | `story-render`, `story-join --apply-edits` (any re-render) | no |
| `joined` | `joined.mp4`, `hook_N.mp4`, `outro.mp4`, `chapters.txt`, `join.json` | `story-join` | `renders/story/<stem>/joined.mp4` |
| `narration` | `session.json`, `takes/<id>.webm`, `transcript.json`, `cues.json`, `stems/voice.m4a`, `stems/game.m4a`, `narrated.mp4` | narration export (`narration_export`) | `renders/story/<stem>/narrated.mp4`, `stems/`, and the story digest (below) |
| `polished` | `polished.mp4`, `ops.json` | `story-polish` | `renders/story/<stem>/polished.mp4` |
| `finished` | unchanged: `finished` bucket, `finished-publish` | owner's word | as today (`--drive`) |

Bucket `assets` (prefix per kind, `manifest.json` with sha256 per file):
`sfx/*.wav|json` (ka-ching, death, whoosh, gong; CC0), `music/outro.*`
(royalty-free), `overlays/subscribe_alpha.mov`, `icons/<item>.png`.
Mirrored to Drive `assets/` for the bots. Fonts stay machine-local (both
machines are Windows; Impact and Segoe are not ours to redistribute).

**Never travels (allowlist by named file, pinned by tests):** the in-game
Outplayed mic transcript (`transcripts` table rows, `speaker='owner'`),
`music/owner_recs/`, VLM prose, Riot `match.json` with other players'
identities, `.env`, raw VOD outside `outplayed`.

### Transcript: two kinds, two rules (D1)

- **Narration transcript** (`narration/transcript.json`): the words the owner
  recorded to publish. Produced by code at export time
  (`narration-transcribe <stem>`: faster-whisper on the takes, word
  timestamps, VAD, GPU when present, same shape the polish reads:
  records `{take, s, e, text, words:[{w, s, e}]}` in timeline seconds).
  Travels: Supabase, data repo, Drive digest.
- **In-game mic transcript**: the owner talking to friends mid-game. Stays in
  the local DB as before. Lead/DevOps rule "transcripts never leave the PC"
  now reads "the in-game mic transcript".
- Guard: the Drive digest is refused if any participant name from
  `match.json` appears in the narration transcript (same exit code 2 as the
  round digest). The owner names opponents by champion; this catches a slip.

### Audio as stems (D2)

The export writes, next to `narrated.mp4`, the two inputs of the final mix:
`stems/voice.m4a` (takes mixed with per-take gain and `narration_gain`) and
`stems/game.m4a` (game track with gain and region levels applied, SFX cues
**not** baked in) plus `cues.json` (every SFX cue: file, at_s, volume,
muted). A bot or the laptop can then ask for "duck more here", "game 10 %
from 10:20 to 10:40", "ka-ching at 6:00.2" and the PC re-mixes from stems
with `narration/mix.py` instead of filtering a finished file.

## The polish becomes a tool (D5)

`story-polish <stem> --ops ops.json [--out polished.mp4]`, API route
`POST /api/v1/story/{stem}/polish` (job), MCP `story_polish`. Typed ops,
each with `at_s` / `until_s`, rendered by the same code on both machines and
in the runner (PIL PNG states in a qtrle layer, one overlay, CFR 30: the way
`polish_narrated_xky.py` already works, since drawtext segfaults on the
laptop):

| Op | Fields | Vault rule |
|---|---|---|
| `caption_words` | `from_s, until_s, fixes{}` | white Impact, bottom, one word at a time, funny lines only |
| `label` | `text, at_s, until_s, color=gold` | gold, top |
| `zoom_hold` | `at_s, until_s (5 s), crop` | outplays, hold 5 s |
| `item_pop` | `item, at_s` + ka-ching | icon only, top centre, never the shop |
| `sticker` | `image|emoji, at_s, until_s, alpha` | side-eye for "I'd normally play that better" |
| `attribution` | `text, at_s, until_s` (+ `gong`) | quotes: reveal after the last word |
| `sfx_at` | `name, at_s, volume` | from the `assets/sfx` library |
| `game_level` / `duck` | `from_s, until_s, level` / `ratio` | re-mix from stems |
| `end_card_lp` | `start, now, gm, chall, at_s` | LP thermometer, not text |

Audio pass: stems re-mix + cues + `alimiter`. **No `loudnorm`, no `afftdn`**
on a narrated export (owner 2026-12-02: the balance is fixed at the source).

## The bots edit stories (D3, D7)

- The runner mirrors stages marked above to Drive and writes
  `digests/<stem>.story.json`: chapters, SFX cues, stems and video Drive ids,
  the narration transcript words, game regions. Name-free guard as above.
- `edit_plan` gains `target: {kind: "story", stem, stage_version}` and the op
  list from the table. Compilation plans are unchanged.
- The runner executes a story plan with `story-polish` on the PC (GPU, when
  the owner is not gaming: the existing idle window), publishes stage
  `polished`, mirrors it, sends `render.done`. Approval flow unchanged: the
  Editor proposes, the owner approves in the queue, `finished-publish` is
  still his word.
- Bots stay off Supabase and the data repo. Queue items still refuse paths
  and links. The runner, which already holds the keys, is the only bridge.

## Commands

| Command | Does |
|---|---|
| `video-push <stem> [--stage S] [--dry-run]` | upload a stage's files to `videos/<stem>/<stage>/`, replace in place, write the ledger, `story-push` it |
| `video-pull <stem> [--stage S]` | `story-pull`, then download what the ledger lists and the local disk lacks (sha256 check); lands at the same workspace paths |
| `assets-push` / `assets-pull` | the `assets` bucket by manifest; pull is idempotent and runs before any render that needs an asset |
| `narration-transcribe <stem>` | takes → `transcript.json`; called by the export |
| `story-polish <stem> --ops` | above |
| `grokbot-mirror <stem> [--stage S]` | runner: Supabase/local → Drive, one version per stage, prunes the stage's previous Drive file (D6), writes the story digest |

Auto-publish: `story-join`, the narration export and `story-polish` call
`video-push` for their stage when they finish (`VIDEO_AUTO_PUBLISH=1`
default; `--no-publish` to skip). The runner mirrors on every
`stage.published` event. `finished-publish` stays manual.

## Non-goals

- Raw VODs: still hand-picked into `outplayed`, never bulk.
- Bots on Supabase, signed URLs, Railway: no. Revisit only if Drive fills
  after one-version pruning (then Google One 100 GB before any redesign).
- YouTube upload, titles, thumbnails.
- Moving the DB (`transcripts`, assets) between machines.
- Compilation / shorts tools: untouched.

## Docs to update in the same commits

Root `CLAUDE.md` (Rules, Systems table), `api/CLAUDE.md` (Storage table and
rules, New game flow), `docs/grokbot/editor.md` (story target, what it may
read), `lead.md:58` and `devops.md:46` (transcript rule), `queue-format.md`
(story plan), `setup.md` (mirror, assets), `api/docs/narration.md` (stems,
transcript), `knowledge/series/Narration.md` and `Story-join.md` (what
travels), `knowledge/rules/Every stage travels.md` (owner rule, written
2026-12-03).

## Testing

- Allowlist tests: a workspace fixture with every forbidden file present;
  `video-push --dry-run` lists none of them.
- Ledger round trip on a temp bucket (moto or the existing FakeS3): push,
  delete local, pull, sha256 equal.
- Transcribe: a 3 s fixture take with a known word; timeline offset =
  `start_s + (w - media_in_s)`.
- Stems: mixing `voice + game` through `mix.py` equals `narrated.mp4` audio
  within 0.5 LU.
- Polish ops: each op renders one state PNG the test inspects (position,
  colour), and a 5 s end-to-end render on the fixture.
- Digest guard: a participant name in the transcript → exit 2.
- Runner: a story `edit_plan` reaches `story-polish` with the same ops;
  compilation plans unchanged.

## First use

This video, `joined_2026-11-26_xayah-kaisa-yunara`: PC `video-push --stage
narration` (takes, session, transcript already there, stems from a re-export),
laptop `video-pull`, laptop or PC `story-polish` from the owner's approved op
list, `finished-publish` on his word. Then the runner mirrors it and the
Editor bot gets its first story digest.

## Decisions Log

| ID | Topic | Decision | Rationale | Source | Date |
|---|---|---|---|---|---|
| D1 | Transcripts | Split: the narration transcript travels (Supabase, data repo, Drive digest); the in-game mic transcript stays local | The narration is words recorded to publish; the mic is private chatter. Bots cannot caption without words and times | Owner, "editor bot needs all of that stuff" | 2026-12-03 |
| D2 | Audio | Export writes voice and game stems plus the cue sheet; re-mix from stems, never filter the finished file | Lets bots and the laptop change duck, levels and SFX without re-recording or degrading the mix | Owner, same | 2026-12-03 |
| D3 | Bot access | Bots stay Drive-only; the PC runner mirrors from Supabase/local and is the only bridge | S3 keys open every bucket including full VODs; Drive already works for the bots | Owner approved the recommendation | 2026-12-03 |
| D4 | Trigger | Every stage producer publishes its output automatically; `finished-publish` and raw VOD uploads stay manual | "anything you make needs to be distributed"; the old "only when asked" rule cost a day | Owner | 2026-12-03 |
| D5 | Polish | A typed-ops tool (CLI, route, MCP) replaces the one-off script; same code everywhere | The vault already called it an open gap; bots need the same ops the sessions use | Owner approved | 2026-12-03 |
| D6 | Versions | One version per stage per video in Supabase and Drive; the mirror prunes the stage's previous Drive file itself | Drive is 15 GB; the owner's standing rule is one version per video | Owner rule, extended | 2026-12-03 |
| D7 | Story plans | `edit_plan` gets a story target with the polish ops; approval and queue rules unchanged | Smallest change that lets the Editor edit a story | Spec | 2026-12-03 |
| D8 | Source of truth | Supabase for bytes, data repo for the ledger, Drive a mirror | Same shape as `spec-finished-archive.md`, now for every stage | Spec | 2026-12-03 |
| D9 | Assets | A versioned `assets` bucket with a manifest; owner-recorded music excluded; fonts machine-local | Same bytes on both machines and in the runner; licences respected | Spec | 2026-12-03 |
| D11 | Bot access (supersedes D3) | The Grok bot computer is a trusted third machine: Supabase keys, data repo, code checkout, API, MCP, frontend; it edits with the same commands as the laptop and PC | It already runs the repo and the API; a Drive-only bridge duplicates what Phase 1 gives any machine | Owner: "keep it as a trusted third machine", "grok bots are just as capable as our pc/laptop" | 2026-12-04 |
| D10 | Build machine | Laptop builds, PC redeploys | Standing rule; the PC lagged a game tonight under three parallel ffmpeg passes | Owner | 2026-12-03 |

## Dependency Graph & Implementation Order

```
Phase 1  T1 videos bucket + stage ledger + video-push/pull (allowlist tests)
         T2 assets bucket + assets-push/pull
         T3 narration-transcribe + stems in the export; export auto-publishes
         T4 story-join auto-publishes; docs
Phase 2  T5 story-polish ops + renderer (from the one-off script) + route + MCP
Phase 3  T6 grokbot-mirror + story digest + guard
         T7 edit_plan story target + runner execution + docs/grokbot
```

T1 → T3, T4; T2 independent; T5 after T3 (stems); T6, T7 after T5. Branches
`feat/stage-sync` (Phase 1), `feat/story-polish` (Phase 2),
`feat/grokbot-story` (Phase 3); each merges only on the owner's word.
