/*
 * The SFX row — pure, no React. Where the render puts its sound effects, from
 * data the page already has: a ka-ching on every owner kill and a death sting
 * on every owner death (`api/.../story/render.py` `_sfx_entries`, the chapter
 * events), a whoosh on every swipe into a game (`story/join.py`). A new effect
 * (a gong, a "skadoosh") is one more entry in `SFX` plus where its times come
 * from.
 */

import type { BodyLayout } from "./chapterEdits";

/** How each effect is drawn: its short label and colour token. */
export const SFX: Record<string, { label: string; color: string }> = {
  kill: { label: "ka-ching", color: "bg-success" },
  death: { label: "death", color: "bg-danger" },
  whoosh: { label: "whoosh", color: "bg-text-dim" },
};

/** One sound effect on the lane (lane seconds). */
export interface SfxCue {
  at_s: number;
  kind: keyof typeof SFX | string;
}

/**
 * Every effect in lane seconds: chapter events where each piece renders
 * (`lay`, body seconds, plus `offsetS`; events trimmed out of a piece are
 * not played), whooshes at `swipesS` (already lane seconds). Sorted.
 */
export function sfxCues(lay: BodyLayout, offsetS = 0, swipesS: number[] = []): SfxCue[] {
  const out: SfxCue[] = [];
  for (const g of lay.games) {
    for (const span of g.pieces) {
      const p = span.piece;
      for (const ev of p.events) {
        if (!(ev.kind in SFX)) continue;
        const at = ev.rec_s - p.rec_start_s;
        if (at < 0 || at > span.ve - span.vs) continue;
        out.push({ at_s: span.vs + at + offsetS, kind: ev.kind });
      }
    }
  }
  for (const s of swipesS) out.push({ at_s: s, kind: "whoosh" });
  return out.sort((a, b) => a.at_s - b.at_s);
}
