/*
 * SFX lane edits — pure, no React. Every function returns a new, sorted
 * list with `at_s` inside the video. A moved or added cue loses its server
 * pins (`anchor`, `at_game`): the API re-anchors it where it now sits.
 */

import type { SfxCue } from "@/types/narration";

/** What Ctrl+C keeps of a cue: its kind and volume. */
export interface SfxClip {
  kind: string;
  volume: number;
}

export const newCueId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 12);

const clamp = (atS: number, durationS: number) =>
  Math.min(durationS > 0 ? durationS : Infinity, Math.max(0, atS));

const sorted = (cues: SfxCue[]) => [...cues].sort((a, b) => a.at_s - b.at_s);

export function addCue(
  cues: SfxCue[],
  kind: string,
  atS: number,
  volume: number,
  durationS: number,
  newId: () => string = newCueId,
): SfxCue[] {
  const cue: SfxCue = {
    id: newId(),
    kind,
    at_s: clamp(atS, durationS),
    volume,
    muted: false,
    anchor: null,
    at_game: null,
  };
  return sorted([...cues, cue]);
}

export function moveCue(cues: SfxCue[], id: string, atS: number, durationS: number): SfxCue[] {
  return sorted(
    cues.map((c) =>
      c.id === id ? { ...c, at_s: clamp(atS, durationS), anchor: null, at_game: null } : c,
    ),
  );
}

export function removeCue(cues: SfxCue[], id: string): SfxCue[] {
  return cues.filter((c) => c.id !== id);
}

export function patchCue(
  cues: SfxCue[],
  id: string,
  patch: Partial<Pick<SfxCue, "volume" | "muted">>,
): SfxCue[] {
  return cues.map((c) => (c.id === id ? { ...c, ...patch } : c));
}

export function clipOf(cue: SfxCue): SfxClip {
  return { kind: cue.kind, volume: cue.volume };
}

export function pasteCue(
  cues: SfxCue[],
  clip: SfxClip,
  atS: number,
  durationS: number,
  newId: () => string = newCueId,
): SfxCue[] {
  return addCue(cues, clip.kind, atS, clip.volume, durationS, newId);
}
