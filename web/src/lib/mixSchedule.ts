/*
 * Playback mix scheduling — pure functions that turn takes into a plan
 * the Web Audio layer executes. No DOM, no AudioContext.
 */

import type { GameAudioRegion, SfxCue, Take } from "@/types/narration";
import { effectiveEnd, effectiveStart } from "./takeEdits";

export interface Scheduled {
  takeId: string;
  /** Seconds from now until playback starts (0 if already running). */
  whenS: number;
  /** Where in the take's media to start. */
  offsetS: number;
  durationS: number;
  gain: number;
}

/** Plan every unmuted take that has not finished by `nowS`, soonest first. */
export function scheduleFrom(takes: Take[], nowS: number): Scheduled[] {
  const out: Scheduled[] = [];
  for (const t of takes) {
    if (t.muted) continue;
    const start = effectiveStart(t);
    const end = effectiveEnd(t);
    if (end <= nowS) continue;
    if (start <= nowS) {
      out.push({
        takeId: t.id,
        whenS: 0,
        offsetS: t.media_in_s + (nowS - start),
        durationS: end - nowS,
        gain: t.gain,
      });
    } else {
      out.push({
        takeId: t.id,
        whenS: start - nowS,
        offsetS: t.media_in_s,
        durationS: t.duration_s,
        gain: t.gain,
      });
    }
  }
  return out.sort((a, b) => a.whenS - b.whenS);
}

/** Game-audio gain at `tS`: the region's level scales `gameGain`; a muted region is 0. */
export function regionLevelAt(regions: GameAudioRegion[], gameGain: number, tS: number): number {
  const r = regions.find((g) => g.start_s <= tS && tS < g.end_s);
  if (!r) return gameGain;
  return r.muted ? 0 : gameGain * r.level;
}

/** Is an unmuted take speaking at `tS`? */
export function isVoiceAt(takes: Take[], tS: number): boolean {
  return takes.some((t) => !t.muted && effectiveStart(t) <= tS && tS < effectiveEnd(t));
}

export interface ScheduledSfx {
  cueId: string;
  kind: string;
  /** Seconds from now until the file starts (0 if already running). */
  whenS: number;
  /** Where in the file to start. */
  offsetS: number;
  gain: number;
}

/** What the preview knows about each library sound. */
export interface SfxTiming {
  hitS: number;
  durationS: number;
}

/**
 * Plan every unmuted cue whose sound has not finished by `nowS`: the file
 * starts `hitS` before the cue so the hit lands on it. Soonest first.
 */
export function scheduleSfxFrom(
  cues: Pick<SfxCue, "id" | "kind" | "at_s" | "volume" | "muted">[],
  sounds: Map<string, SfxTiming>,
  nowS: number,
): ScheduledSfx[] {
  const out: ScheduledSfx[] = [];
  for (const c of cues) {
    const sound = sounds.get(c.kind);
    if (c.muted || !sound) continue;
    const start = c.at_s - sound.hitS;
    if (start + sound.durationS <= nowS) continue;
    out.push({
      cueId: c.id,
      kind: c.kind,
      whenS: Math.max(0, start - nowS),
      offsetS: Math.max(0, nowS - start),
      gain: c.volume,
    });
  }
  return out.sort((a, b) => a.whenS - b.whenS);
}
