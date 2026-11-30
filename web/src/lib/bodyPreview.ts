/*
 * Playing the body with chapter edits that are not rendered yet — pure, no
 * React, no DOM. `bodyLayout` (lib/chapterEdits.ts) places every kept
 * chapter piece on the lane (D20 ripple); here the lane becomes a list of
 * segments the player walks through:
 *
 * - `play`: mp4 footage played straight (lane second t → mp4 `vs + t − ls`);
 *   the parts of a chapter the edits trimmed away are simply not in any
 *   segment, so walking from one segment to the next skips them;
 * - `hold`: footage an extend adds, which is not in the mp4 yet ("renders on
 *   apply", D39): the player shows one frame of the piece, muted, for the
 *   segment's length.
 *
 * Lane seconds here are "body" seconds: the mp4's own seconds with the
 * chapter ripple, before the hook's shift (the timeline adds that).
 */

import type { EditChapter } from "@/types/narration";
import type { BodyLayout } from "./chapterEdits";

/** The frame held at the end of a piece's rendered footage (as `seekBody`). */
const FRAME_S = 1 / 30;
const EPS = 1e-6;
/** Two segments whose mp4 seconds meet this close play on without a seek. */
const JOIN_S = 1e-3;
/** The video may run this far past where it was expected before we call it a jump. */
const DRIFT_S = 0.75;

export type Segment =
  | { kind: "play"; ls: number; le: number; vs: number }
  | { kind: "hold"; ls: number; le: number; frame: number };

/** The lane as segments, in lane order, covering [0, totalS] without gaps. */
export function bodySegments(lay: BodyLayout): Segment[] {
  const out: Segment[] = [];
  const play = (ls: number, le: number, vs: number) => {
    if (le - ls > EPS) out.push({ kind: "play", ls, le, vs });
  };
  const hold = (ls: number, le: number, frame: number) => {
    if (le - ls > EPS) out.push({ kind: "hold", ls, le, frame });
  };
  let t = 0;
  let shift = 0;
  for (const g of lay.games) {
    play(t, g.vs, t - shift); // before the game: the mp4 slid by the games before
    t = Math.max(t, g.vs);
    for (const span of g.pieces) {
      const p = span.piece;
      // a card: it sits right before this piece's chapter in the mp4
      if (span.vs > t + EPS) play(t, span.vs, p.rendered_video_start_s - (span.vs - t));
      const rs = p.rendered_rec_start_s;
      const re = p.rendered_rec_end_s;
      const v0 = p.rendered_video_start_s;
      const a = p.rec_start_s;
      const b = p.rec_end_s;
      const from = Math.min(Math.max(a, rs), b);
      const to = Math.max(Math.min(b, re), from);
      hold(span.vs, span.vs + (from - a), v0);
      play(span.vs + (from - a), span.vs + (to - a), v0 + (from - rs));
      hold(span.vs + (to - a), span.ve, v0 + (re - rs) - FRAME_S);
      t = span.ve;
    }
    shift = g.shift;
  }
  play(t, lay.totalS, t - shift);
  return out;
}

/** The segment at lane second `t` (the last one includes its end), or -1. */
export function indexAtLane(t: number, segs: Segment[]): number {
  const i = segs.findIndex((s) => t >= s.ls - EPS && t < s.le - EPS);
  if (i >= 0) return i;
  const last = segs.length - 1;
  return last >= 0 && Math.abs(t - segs[last]!.le) < EPS ? last : -1;
}

/** What to show at lane second `t` (agrees with `seekBody`). */
export function seekSegments(
  t: number,
  segs: Segment[],
): { videoS: number | null; hold: boolean; index: number } {
  const index = indexAtLane(t, segs);
  const s = segs[index];
  if (!s) return { videoS: null, hold: false, index };
  if (s.kind === "hold") return { videoS: s.frame, hold: true, index };
  return { videoS: s.vs + (t - s.ls), hold: false, index };
}

const playEnd = (s: Extract<Segment, { kind: "play" }>) => s.vs + (s.le - s.ls);

/**
 * The lane second showing mp4 second `v` (the inverse of the play
 * segments), or null when the edits trimmed that footage away.
 */
export function bodyTimeOf(v: number, segs: Segment[]): number | null {
  const i = playIndexOf(v, segs);
  const s = segs[i];
  return s && s.kind === "play" ? s.ls + (v - s.vs) : null;
}

function playIndexOf(v: number, segs: Segment[]): number {
  let i = segs.findIndex((s) => s.kind === "play" && v >= s.vs - EPS && v < playEnd(s) - EPS);
  if (i < 0) {
    const last = segs.length - 1;
    const s = segs[last];
    if (s && s.kind === "play" && Math.abs(v - playEnd(s)) < EPS) i = last;
  }
  return i;
}

/** What the player does next. */
export type PreviewAction =
  | { kind: "none" }
  /** The next segment continues the same footage: only the index moves. */
  | { kind: "enter"; index: number }
  | { kind: "seek"; index: number; videoS: number }
  /** Pause on `videoS` (muted) for `holdS`, then `enter(index + 1)`. */
  | { kind: "hold"; index: number; videoS: number; holdS: number }
  /** Past the last segment. */
  | { kind: "end" };

/**
 * Enter segment `index` (the previous one just ended). `fromVideo` = the
 * mp4 second the previous segment ended at, so footage that runs on needs
 * no seek; `overshoot` = how far the video already played past it.
 */
export function enterSegment(
  segs: Segment[],
  index: number,
  fromVideo?: number,
  overshoot = 0,
): PreviewAction {
  const s = segs[index];
  if (!s) return { kind: "end" };
  if (s.kind === "hold") return { kind: "hold", index, videoS: s.frame, holdS: s.le - s.ls };
  if (fromVideo !== undefined && Math.abs(s.vs - fromVideo) < JOIN_S)
    return { kind: "enter", index };
  return { kind: "seek", index, videoS: s.vs + Math.min(overshoot, s.le - s.ls) };
}

/**
 * Where to be for mp4 second `v` that did not come from us (a native seek,
 * the first frame): its play segment, else the next kept footage after it.
 */
export function locate(v: number, segs: Segment[]): PreviewAction {
  const i = playIndexOf(v, segs);
  if (i >= 0) return { kind: "enter", index: i };
  let best = -1;
  segs.forEach((s, k) => {
    if (s.kind !== "play" || s.vs <= v) return;
    const b = segs[best];
    if (best < 0 || (b && b.kind === "play" && s.vs < b.vs)) best = k;
  });
  const s = segs[best];
  return s && s.kind === "play" ? { kind: "seek", index: best, videoS: s.vs } : { kind: "end" };
}

/**
 * One tick while playing: the video is at mp4 second `v` inside segment
 * `index`. Past the segment's end → enter the next one (seek over trimmed
 * footage, hold over added footage); far off the segment → `locate`.
 */
export function stepAt(segs: Segment[], index: number, v: number): PreviewAction {
  const s = segs[index];
  if (!s || s.kind === "hold") return locate(v, segs);
  const end = playEnd(s);
  if (v < s.vs - DRIFT_S || v > end + DRIFT_S) return locate(v, segs);
  if (v < end - EPS) return { kind: "none" };
  return enterSegment(segs, index + 1, end, v - end);
}

/** The lane seconds of every hold (footage not in the mp4). */
export function holdRanges(segs: Segment[]): { ls: number; le: number }[] {
  return segs.filter((s) => s.kind === "hold").map(({ ls, le }) => ({ ls, le }));
}

/** The chapters part with one piece's offsets set (the rules clamp it afterwards). */
export function withOffsets(
  chapters: Record<string, EditChapter[]>,
  round: string,
  pieceId: string,
  startS: number,
  endS: number,
): Record<string, EditChapter[]> {
  const list = chapters[round] ?? [];
  const hit = list.some((e) => e.id === pieceId);
  const next = hit
    ? list.map((e) => (e.id === pieceId ? { ...e, start_s: startS, end_s: endS } : e))
    : [
        ...list,
        {
          id: pieceId,
          start_s: startS,
          end_s: endS,
          dropped: false,
          split_from: null,
          rec_split_s: null,
        },
      ];
  return { ...chapters, [round]: next };
}

/** A game-start marker this close before its game's first chapter belongs to that game. */
const GAME_MARK_S = 5;

/**
 * The lane second of a marker at mp4 second `v`: a game start moves with
 * its game's start (an opening extended earlier moves it too); anything
 * else follows its footage, and is null when the edits trimmed it away.
 */
export function markerLaneS(
  v: number,
  kind: string,
  lay: BodyLayout,
  segs: Segment[],
): number | null {
  if (kind === "game") {
    for (const g of lay.games) {
      const first = g.pieces[0];
      if (!first) continue;
      const r = first.piece.rendered_video_start_s;
      if (v <= r + EPS && r - v <= GAME_MARK_S) return g.vs - (r - v);
    }
  }
  return segs.length ? bodyTimeOf(v, segs) : v;
}
