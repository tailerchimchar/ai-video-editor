---
tags: [rule, process]
taught: 2026-11-28
status: active
---
# Ask before every merge to master
Root `CLAUDE.md` is the authoritative merge rule. Code goes on a `feat/`,
`fix/` or `docs/` branch. Bots (Lead, Editor, DevOps, Viewer) ask Tailer
before every merge to `master`, even when DevOps approved the PR and tests
are green. The Nov 22 auto-merge rule (Lead merges DevOps-approved green
PRs, tell him afterwards) is retired.

> Owner: merge to master only when Tailer says so; bots ask first.
