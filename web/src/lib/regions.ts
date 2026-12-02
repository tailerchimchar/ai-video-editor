/*
 * Game-audio regions — pure helpers, no DOM.
 */

import type { GameAudioRegion } from "@/types/narration";

/** Shortest region the timeline creates or keeps, seconds. */
export const MIN_REGION_S = 0.2;

/**
 * Cut regions at the video's end (`durationS`) and drop any left shorter
 * than MIN_REGION_S. A shift-relock or a shorter re-render can leave regions
 * past the end; the API only checks `end > start`. With the duration unknown
 * (0) or nothing to change, the input list is returned as is.
 */
export function clampRegions(regions: GameAudioRegion[], durationS: number): GameAudioRegion[] {
  if (durationS <= 0 || regions.every((g) => g.end_s <= durationS)) return regions;
  return regions
    .map((g) => ({ ...g, end_s: Math.min(g.end_s, durationS) }))
    .filter((g) => g.end_s - g.start_s >= MIN_REGION_S);
}

export const newRegionId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 12);

/**
 * Split region `id` at `atS` into two of the same level, so each half can
 * take its own level. Null when the region is not there or `atS` is within
 * MIN_REGION_S of an edge (a half that short would be dropped). The new
 * half gets `newId()`.
 */
export function splitRegion(
  regions: GameAudioRegion[],
  id: string,
  atS: number,
  newId: () => string = newRegionId,
): GameAudioRegion[] | null {
  const r = regions.find((g) => g.id === id);
  // A hair of float slack: 10 + 0.2 - 10 is just under 0.2.
  const min = MIN_REGION_S - 1e-6;
  if (!r || atS - r.start_s < min || r.end_s - atS < min) return null;
  const out: GameAudioRegion[] = [];
  for (const g of regions) {
    if (g.id !== id) {
      out.push(g);
      continue;
    }
    out.push({ ...g, end_s: atS }, { ...g, id: newId(), start_s: atS });
  }
  return out;
}

/** Flip one region's mute; its level is kept for the unmute. */
export function toggleMute(regions: GameAudioRegion[], id: string): GameAudioRegion[] {
  return regions.map((g) => (g.id === id ? { ...g, muted: !g.muted } : g));
}
