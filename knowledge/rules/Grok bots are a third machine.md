---
tags: [rule, process]
status: active
taught: 2026-12-04
---
# Grok bots are a third machine

The Grok bots' computer is a **trusted third machine**, as capable as the laptop
and the PC. It has the code checkout, runs the API (port 8011), the frontend and
the MCP tools, and has Supabase and data-repo access. The bots can do all the
editing there, so work continues while the owner is at work.

**What the owner said (2026-12-04):** "keep it as a trusted third machine", "the
grok bots are just as capable as our pc/laptop … it can do all the editing", and
"i've been saying fix the rules".

**Why:** the bots already ran the repo and the API on their own computer (the
Zeri test cut 2026-11-21, a 19/11/8 Kalista cut 2026-12-04). The old rule
("bots never get Supabase access; Drive only; the PC runner is the only bridge")
described a design that was no longer true and kept planning work around it.

**How to apply:**
- Design every feature for three equal machines: anything the laptop or PC can
  pull, render or publish, the bot computer can too (`video-pull`, `assets-pull`,
  `story-polish`, `story-join`, `video-push`, MCP tools). No "bot copy on Drive".
- The bots should edit through the pipeline (API, MCP, `story-polish`) rather than
  one-off ffmpeg scripts, so the sounds, offsets and effects match.
- Still the owner's word on every machine: merging to `master`, `finished-publish`,
  raw VOD uploads, adding keys (the bots never add Riot or model keys themselves).
- Before editing, the bot runs `machine-check` and fixes what it lists; it reads
  the same docs, vault and skills a Claude session reads (`docs/grokbot/editor.md`,
  "Work the way the Claude sessions work"). Linux fonts: Noto Color Emoji, Anton for
  the Impact look, DejaVu as a stand-in.
- Unchanged: never read `.env`; opponents by champion; the in-game mic transcript
  stays with its machine.

Supersedes D3 of `docs/specs/spec-every-stage-travels.md` (now D11). See
[[Every stage travels]].
