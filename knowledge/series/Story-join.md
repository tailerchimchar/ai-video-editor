---
tags: [series, format]
---
# Story-join
Several games of one series in one video (2-3 per video).

**Tool:** `story-join`.

## First video: "How to destroy lane in 5 minutes" (owner 2026-11-26)
A [[Solo queue]] story-join focused on the laning phase: how the owner wins lane in the first ~5 minutes, played through several games' scenarios. Order (owner): Xayah 5/0/2 → [[Kai'sa 7-1-3 (2026-11-26)]] → [[Yunara 6-0-5 (2026-11-25)]]. First cut: 12:46 (v1). Cut v2 (2026-11-26): 12:57, swipes instead of cards, Kai'sa's real first back (2:24 Cull), Yunara's Cho'Gath kill kept, Xayah trimmed before Outplayed's "Alt Tabbed" screen; `story/joined_2026-11-26_xayah-kaisa-yunara.mp4` (+ `.join.json` map, `.chapters.txt` YouTube chapters), on Drive under `renders/story-join/`.
- **Subscribe overlay:** once, 2 s into the game after game 1 (owner: midpoint for 2 games, 1/3 for 3), bottom centre just above the ability bar (owner 2026-11-26; was top-left). The cursor clicks the greyed thumb (it lights up and bounces), then Subscribe.
- **Between games:** a right-to-left swipe (0.5 s) with an original whoosh; no "Game n" title cards (owner 2026-11-26).
- **Hook (owner 2026-11-27):** the video opens cold on its best plays, cut just before the outcome: the frame freezes, blurs, and a teaser pops ("2v3?"). The opening line ("Want to know the trick to laning?") pops over the first clip. First pick: Yunara's 2v3, then Kai'sa's 4v4. `story-join --hook GAME:CHAPTER[:TEXT] --hook-title "..."`. Owner 2026-11-27 later decided the opening should instead be a montage of the best plays played through their outcomes (`--hook-mode play`: no freeze, opening line only, no op.gg card); `tease` stays the default. The hook is the intro; there is no separate intro.
  - **Picks for this video** (game:chapter, checked against the join map): Yunara 2v3 = `3:2`, Kai'sa 4v4 top = `2:2`, Xayah 2v2 = `1:2`, Yunara 3v2 objective fight at Horde (the dive setup, 8:01) = `3:5`. Command: `story-join <xayah round> <kaisa round> <yunara round> --hook 3:2 --hook 2:2 --hook 1:2 --hook 3:5 --hook-mode play --hook-title "Want to know the trick to laning?" --outro`.
- **Outro (owner 2026-11-27):** 8 s end card: the last frame blurred, "thanks for watching", the like & subscribe animation large and centred, over music from `WORKSPACE/music/outro.*` (royalty-free; since [[Every stage travels]] it ships in the `assets` bucket and the bots' Drive `assets/`; only the owner's own recordings stay off Drive). `--outro`.
- **Outro music (2026-11-27):** TheFatRat "Monody (feat. Laura Brehm)", from TheFatRat's official free downloads. Its policy allows monetized videos if the description credits the full title + "TheFatRat" spelled exactly + a link to the original video on TheFatRat's YouTube channel. The first drop is at 0:53.8 in the track; `--music-start 53.2` lands it 0.6 s into the outro, as the subscribe button appears. The music is levelled to -16 LUFS like the stories. Details in `WORKSPACE/music/outro.json`.
- **Music lead-in (owner wish 2026-11-27, not built):** sometimes the outro music should start early and fade in under the last seconds of the final game, so the video flows into the outro instead of cutting to it.
- **Narrating it:** `/narrate/joined/<joined file stem>` (camera + voice, same page as single stories). Renders and joins run on either machine (the PC applies hook edits itself); the owner records narration on the PC. After `--apply-edits` on the PC, run `story-push <stem>` so the repo holds the applied state.
- **After the export (owner 2026-12-02):** `finished-publish <stem>` on the PC archives `narrated.mp4` to the Supabase `finished` bucket (one version per video) and writes `finished/<stem>.json` plus the narration session to the data repo. The owner's rule for stores, asked as "what would a data engineer do": big immutable files in Supabase, small versioned metadata in the data repo, Drive only a cache for the bots. `story-push` now also carries the per-game catalog (digest, Riot summary, highlight list, month pool index) so a future best-of montage can find games and moments without the laptop. Spec: `docs/specs/spec-finished-archive.md`.
- **Outplayed "Alt Tabbed" endings:** the owner tabs out at VICTORY, so the last 1-2 s of a story can show Outplayed's "video capture paused" screen. Trim it with a `trim` request (end) on the last chapter (Xayah, Yunara).
- **Announcer intro (owner 2026-11-30):** the owner's announcer hook (see [[Narration]], Announcer hook) "completely replace[s] the original hook". `story-join ... --intro assets/hook/hook_v2.mp4` (MCP `story_join(intro=...)`) opens on that finished mp4 instead of the montage hook, swiping into game 1 like any piece. The map records the path relative to WORKSPACE and an empty play-mode hook block; `--apply-edits` keeps the intro and ignores hook clip edits (chapter edits still apply). The other machine needs the same file at the same WORKSPACE path before it can re-join.
[[Zeri 8-7-12 (2026-11-23)]] is retired: the owner won't use it.

## Editing the hook on the PC (owner 2026-11-28)
- The owner trims, extends, moves, splits and deletes hook clips on the PC narrate page (`/narrate/joined/<stem>`); nothing renders in the browser. The PC applies it: `story-join --apply-edits <stem>`.
- Delete: "if I delete a clip, just leave an empty space there ... if I extend, push the other clips".
- Extend: "if I extend into the empty space it should enter it ... like an actual rendering software video model". So extend eats empty space first, then pushes.
- Undo and split: "ctrl + z ... ctrl + s for splitting a clip ... so if I split a clip, I can delete one of the splits".
- Empty space is only an editor thing: the join (either machine) puts the clips back to back in track order.
- The PC loop: the laptop runs `story-push <stem>`, the PC runs `story-pull <stem>`, edits the hook, applies and re-joins itself (the first apply renders every game once). Owner: "if it's in a json we can push it somewhere and you can pull it, no?" So only story JSON travels through a private data repo. Since 2026-12-03 ([[Every stage travels]]) the renders travel too: `story-join` pushes its rounds and the joined video to Supabase `videos/` itself, and the other machine runs `video-pull <stem>`.
- A video joined before this feature needs a re-join on the laptop before the page shows the hook lane.

## Editing the chapters on the PC (owner 2026-11-28, built 2026-11-29)
- Owner: "everything should be able to be split, uh trimmed, extended, etc. the beginning and end of the audio / video of the gameplay should NOT go." So every chapter of every game trims, extends, splits and deletes on the CHAPTERS lane, with the hook lane's keys and one shared undo.
- Protected edges: per game the opening's start and the ending's end only move outward and those two chapters can't be deleted; after a split the outer piece keeps the protection. The owner was asked and said "do what enterprises do", so we kept the strict rule; relaxing it to "no delete only" is one flag.
- Footage an extend adds is not in the mp4 yet: the lane hatches it ("renders on apply") and the preview holds the last frame there.
- Takes follow their chapter after a re-join; a take over footage that was removed turns red. After an unrelated re-join, "rebase" keeps the edits that still fit and lists the rest.
- Same loop as the hook: edit on the PC, `story-join --apply-edits <stem>`, `story-push <stem>`. Needs a map joined on this code (v3); an older map shows the chapters read-only.

## Who owns the sounds (owner 2026-12-01)
- `--sfx baked` (default): the story render mixes the ka-ching / death sounds into each chapter and the join adds the whoosh; the narrate page's sfx row is read-only.
- `--sfx narration`: none of them are in the video; the narrate page's SFX lane owns them (see [[Narration]]) and the narration export mixes them in. Each round's `story.json` remembers how it was rendered (`sfx_baked`), so `--apply-edits` re-renders any round that disagrees with the map and nothing is doubled or lost. `story-join --apply-edits <stem> --sfx narration` switches an existing video over, with or without pending edits (no edits file = the map's own picks re-joined as they are). MCP: `story_join(sfx=...)`. The map records it in `options.sfx`; it travels with story-push like the other options.
