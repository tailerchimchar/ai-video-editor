---
tags: [rule, process]
status: active
taught: 2026-12-03
video: "[[Xayah Kaisa Yunara - fact card]]"
---
# Every stage travels

A render, a join, a narration export or a polish is not finished until its
output has left the machine: into Supabase (`videos/<stem>/<stage>/`), with a
ledger line in the data repo, where all three machines (laptop, PC, Grok
bots) can pull it. Nothing waits for a human to copy a file.

**What the owner said (2026-12-03):** "anything you make needs to be
distributed either on drive or supabase. today i couldn't work bc the audio
file was only on pc. i want grokbot to be able to edit and grab from
supabase/drive and all code and same with laptop." And on what the Editor bot
needs: "transcripts and audio and like sound effects and stuff… editor bot
needs all of that stuff."

**What travels:** the narration transcript (his recorded words), the voice and
game stems with the SFX cue sheet, the SFX library and overlays, every video
stage. **What never travels:** the in-game mic transcript, his own recorded
music, VLM prose, other players' identities.

**How (built 2026-12-03, `feat/stage-sync`):** the narration export writes the
stems and the transcript and pushes stage `narration` itself; `story-join` pushes
its rounds and the joined video; `story-polish` pushes `polished`. The other
machine runs `video-pull <stem>` (story JSON first, then whatever it lacks, sha
checked; a file changed locally is kept unless `--replace`). Shared sounds and
the outro: `assets-push` / `assets-pull`. A push from a machine that never
pulled cannot delete the other machine's takes (`--prune` to mean it).
`--no-publish` (or `VIDEO_AUTO_PUBLISH=0`) skips the upload for one run.
Since 2026-12-04 the Grok bots' computer pulls the same way ([[Grok bots are a third machine]]); a Drive mirror for them is likely not needed.

**Still his word:** `finished-publish` (the posted version) and which raw VODs
go up. Spec: `docs/specs/spec-every-stage-travels.md`. Replaces the older
"upload to Drive only when asked" for stage outputs; see [[Narration]] for the
transcript split.
