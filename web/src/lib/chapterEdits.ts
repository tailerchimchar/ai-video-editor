/*
 * Body chapter edits — pure, no React, no DOM. The TypeScript mirror of
 * `api/src/ai_video_editor/story/chapter_edits.py` (same names in camelCase,
 * same rules, same messages, same rounding); both are tested against
 * `api/tests/fixtures/chapter_edits_golden.json`.
 *
 * Every chapter of a v3 join map is a *piece*; an `EditChapter` with the
 * chapter's id changes it, one with a new id, `split_from` and `rec_split_s`
 * is the right piece of a split. A piece's base window (recording seconds) is
 * its chapter's for the chapter's own piece, else `[rec_split_s, chapter
 * end]`; its window is base ± its offsets; its *cut* window is the part of the
 * chapter the splits gave it.
 *
 * Rules: per game the first chapter's start and the last chapter's end move
 * outward only and those pieces are never dropped (after a split the outer
 * piece keeps it); edges stop NEIGHBOUR_GAP_S before the next kept piece
 * (pieces of one chapter may touch), at the recording, and keep every piece
 * CHAPTER_MIN_S long; a hook pick belongs to the piece of its chapter that
 * holds its start, which cannot be trimmed into it, dropped or split inside it.
 *
 * The functions take a `ChapterMap` (the join map JSON, or `mapFromViews`
 * of what the page has) and an edits file (`HookEditsFile`). Below the
 * mirror: the lane helpers (`bodyLayout`, `seekBody`, `chapterChanges`).
 */

import type {
  ChapterPiece,
  ChaptersGame,
  ChaptersView,
  EditChapter,
  HookEvent,
  HookEditsFile,
  HookView,
} from "@/types/narration";
import { newPickId } from "./hookTrack";
import { mmss } from "./time";

export const CHAPTER_MIN_S = 2.0;
export const NEIGHBOUR_GAP_S = 0.5;
/** Two pieces of one chapter may touch. */
export const SIBLING_GAP_S = 0.0;
const EPS = 1e-6;
/** The frame held at the end of a piece's rendered footage. */
const FRAME_S = 1 / 30;

export const NOTE_OPENING = "the opening keeps its start";
export const NOTE_ENDING = "the ending keeps its end";
export const NOTE_HOOK_USES = "a hook clip uses this part";
export const NOTE_HOOK_SPANS = "a hook clip spans this point";
export const NOTE_REMOVE_FROM_HOOK = "remove it from the hook first";
export const NOTE_NO_FOOTAGE = "no more footage";
export const NOTE_READ_ONLY = "re-join on master to edit chapters";
export const NOTE_RENDERS_ON_APPLY = "renders on apply";
export const ERR_TOO_CLOSE = "too close to the edge to split";
export const ERR_OUTSIDE = "the playhead is outside this chapter";

/** Round to the millisecond, half up (Python's `_r3`). */
const r3 = (x: number) => Math.floor(x * 1000 + 0.5) / 1000 + 0;
/** Round to 0.1, half up (Python's `_r1`): the split point. */
const r1 = (x: number) => Math.floor(x * 10 + 0.5) / 10 + 0;

// --- inputs ------------------------------------------------------------------

/** A join map chapter (the fields these rules read; v3 fields optional). */
export interface ChapterMapChapter {
  title: string;
  kind: string;
  video_start_s: number;
  game_start_s: number;
  game_end_s: number;
  kill_times_s?: number[];
  death_times_s?: number[];
  play_id?: string | null;
  hook_rec_start_s?: number | null;
  hook_rec_end_s?: number | null;
  id?: string | null;
  rec_start_s?: number | null;
  rec_end_s?: number | null;
  video_end_s?: number | null;
  split_from?: string | null;
}

export interface ChapterMapGame {
  round: string;
  label: string;
  offset_s?: number;
  rec_duration_s?: number | null;
  chapters: ChapterMapChapter[];
}

/** The join map as these rules read it (the map JSON fits it). */
export interface ChapterMap {
  schema_version: number;
  games: ChapterMapGame[];
  hook?: {
    picks: {
      id: string;
      chapter_id: string;
      rec_start_s: number;
      rec_end_s: number;
      start_s?: number;
      end_s?: number;
    }[];
  } | null;
}

/** An edits file as these rules read it (its picks need ids and offsets only). */
export type ChapterEditsFile = Omit<HookEditsFile, "hook" | "schema_version" | "video"> & {
  schema_version?: number;
  video?: string;
  hook: { picks: { id: string; chapter_id: string; start_s: number; end_s: number }[] } & Partial<
    Omit<HookEditsFile["hook"], "picks">
  >;
};

type Chapters = Record<string, EditChapter[]>;
type Keep = "start" | "end";
type Win = [number, number];

/** An entry with the `EditChapter` defaults filled in (the file may omit them). */
function full(e: Partial<EditChapter> & { id: string }): EditChapter {
  return {
    id: e.id,
    start_s: e.start_s ?? 0,
    end_s: e.end_s ?? 0,
    dropped: e.dropped ?? false,
    split_from: e.split_from ?? null,
    rec_split_s: e.rec_split_s ?? null,
  };
}

export function editable(jm: ChapterMap): boolean {
  return jm.schema_version >= 3;
}

function requireEditable(jm: ChapterMap) {
  if (!editable(jm)) throw new Error(NOTE_READ_ONLY);
}

const offsetOf = (g: ChapterMapGame) => g.offset_s ?? 0;

function windowOf(g: ChapterMapGame, c: ChapterMapChapter): Win {
  return [
    c.rec_start_s ?? r3(c.game_start_s + offsetOf(g)),
    c.rec_end_s ?? r3(c.game_end_s + offsetOf(g)),
  ];
}

/** `hook_edits.chapter_id_of`: `<round>:<play id>`, else `<round>:<kind>@<rec start>`. */
export function chapterIdOf(g: ChapterMapGame, c: ChapterMapChapter): string {
  return `${g.round}:${c.play_id || `${c.kind}@${r3(c.game_start_s + offsetOf(g)).toFixed(1)}`}`;
}

const cidOf = (g: ChapterMapGame, c: ChapterMapChapter) => c.id || chapterIdOf(g, c);

/** (pick id, chapter id, recording start, recording end) */
type Pick = [string, string, number, number];

/** Base hook window per chapter id: the map's hook picks first, then the chapters'. */
function chapterBases(jm: ChapterMap): Map<string, Win> {
  const out = new Map<string, Win>();
  for (const p of jm.hook?.picks ?? []) {
    if (!out.has(p.chapter_id)) out.set(p.chapter_id, [p.rec_start_s, p.rec_end_s]);
  }
  for (const g of jm.games) {
    for (const c of g.chapters) {
      if (c.hook_rec_start_s == null || c.hook_rec_end_s == null) continue;
      const cid = cidOf(g, c);
      if (!out.has(cid)) out.set(cid, [c.hook_rec_start_s, c.hook_rec_end_s]);
    }
  }
  return out;
}

/** Every hook pick's recording window: base ± its offsets (the file's picks, else the map's). */
function picksOf(jm: ChapterMap, edits: ChapterEditsFile | null): Pick[] {
  const bases = chapterBases(jm);
  const src: [string, string, number, number][] = edits
    ? edits.hook.picks.map((p) => [p.id, p.chapter_id, p.start_s, p.end_s])
    : (jm.hook?.picks ?? []).map((p) => [p.id, p.chapter_id, p.start_s ?? 0, p.end_s ?? 0]);
  const out: Pick[] = [];
  for (const [pid, cid, s, e] of src) {
    const b = bases.get(cid);
    if (b) out.push([pid, cid, b[0] - s, b[1] + e]);
  }
  return out;
}

function rootOf(e: EditChapter, byId: Map<string, EditChapter>, rootIds: Set<string>): string {
  const seen = new Set<string>();
  let cur = e;
  while (cur.split_from !== null && !rootIds.has(cur.split_from)) {
    const next = byId.get(cur.split_from);
    if (seen.has(cur.id) || !next) throw new Error(`unknown split_from: ${cur.split_from}`);
    seen.add(cur.id);
    cur = next;
  }
  if (cur.split_from === null) throw new Error(`unknown split_from: ${e.split_from}`);
  return cur.split_from;
}

const gapOf = (a: ChapterPiece, b: ChapterPiece) =>
  a.parent_id === b.parent_id ? SIBLING_GAP_S : NEIGHBOUR_GAP_S;

/** [lo, hi, lo is the footage, hi is the footage] for piece `i`. */
function limitsAt(
  g: ChapterMapGame,
  ps: ChapterPiece[],
  i: number,
): [number, number, boolean, boolean] {
  const p = ps[i]!;
  let prev: ChapterPiece | undefined;
  for (let k = i - 1; k >= 0; k--) {
    if (!ps[k]!.dropped) {
      prev = ps[k];
      break;
    }
  }
  const nxt = ps.slice(i + 1).find((q) => !q.dropped);
  let lo = 0;
  let loFoot = true;
  if (prev && prev.rec_end_s + gapOf(prev, p) > 0) {
    lo = prev.rec_end_s + gapOf(prev, p);
    loFoot = false;
  }
  const dur = g.rec_duration_s ?? null;
  let hi = dur ?? Infinity;
  let hiFoot = dur !== null;
  if (nxt && nxt.rec_start_s - gapOf(p, nxt) < hi) {
    hi = nxt.rec_start_s - gapOf(p, nxt);
    hiFoot = false;
  }
  return [lo, hi, loFoot, hiFoot];
}

/** Piece id → the windows of the hook picks it holds. */
function hooksOf(ps: ChapterPiece[], picks: Pick[]): Map<string, Win[]> {
  const out = new Map<string, Win[]>(ps.map((p) => [p.id, []]));
  for (const [, cid, s, e] of picks) {
    const cands = ps.filter((p) => p.parent_id === cid);
    if (!cands.length) continue;
    const holding = cands.filter((p) => p.rec_start_s - EPS <= s && s < p.rec_end_s);
    let best = holding[0];
    if (!best) {
      const dist = (p: ChapterPiece) => Math.max(p.rec_start_s - s, s - p.rec_end_s, 0);
      best = cands.reduce((a, b) => (dist(b) < dist(a) ? b : a));
    }
    out.get(best.id)!.push([s, e]);
  }
  return out;
}

function gamePieces(
  jm: ChapterMap,
  gi: number,
  entries: EditChapter[],
  picks: Pick[],
): ChapterPiece[] {
  const g = jm.games[gi]!;
  const off = offsetOf(g);
  const roots = new Map<string, [ChapterMapChapter, number, number]>();
  for (const c of g.chapters) roots.set(cidOf(g, c), [c, ...windowOf(g, c)]);
  const rootIds = new Set(roots.keys());
  const byId = new Map(entries.map((e) => [e.id, e]));
  const parts = new Map<string, [string, number, EditChapter | undefined][]>();
  for (const [cid, [, rs]] of roots) parts.set(cid, [[cid, rs, byId.get(cid)]]);
  for (const e of entries) {
    // a stale file may name pieces the map no longer has: skipped here
    if (rootIds.has(e.id) || e.rec_split_s === null) continue;
    let root: string;
    try {
      root = rootOf(e, byId, rootIds);
    } catch {
      continue;
    }
    const [, rs, re] = roots.get(root)!;
    if (rs < e.rec_split_s && e.rec_split_s < re) parts.get(root)!.push([e.id, e.rec_split_s, e]);
  }
  const first = cidOf(g, g.chapters[0]!);
  const last = cidOf(g, g.chapters[g.chapters.length - 1]!);
  const out: ChapterPiece[] = [];
  for (const [cid, [c, rs, re]] of roots) {
    const sibs = [...parts.get(cid)!].sort((a, b) => a[1] - b[1]);
    const events: HookEvent[] = [
      ...(c.kill_times_s ?? []).map((t) => ({ rec_s: r3(t + off), kind: "kill" })),
      ...(c.death_times_s ?? []).map((t) => ({ rec_s: r3(t + off), kind: "death" })),
    ].sort((a, b) => a.rec_s - b.rec_s);
    sibs.forEach(([pid, baseS, e], n) => {
      const cutE = n + 1 < sibs.length ? sibs[n + 1]![1] : re;
      const startS = e ? e.start_s : 0;
      const endS = e ? e.end_s : 0;
      const dropped = !!e?.dropped;
      let [ws, we] = dropped ? [baseS, cutE] : [baseS - startS, re + endS];
      ws = r3(ws);
      we = r3(we);
      const isRoot = pid === cid;
      const gained: Win[] = [];
      if (!dropped) {
        if (ws < rs - EPS) gained.push([ws, r3(Math.min(we, rs))]);
        if (we > re + EPS) gained.push([r3(Math.max(ws, re)), we]);
      }
      out.push({
        id: pid,
        round: g.round,
        game_index: gi,
        parent_id: cid,
        title: n === 0 ? c.title : `${c.title} · ${n + 1}`,
        kind: c.kind,
        base_rec_start_s: baseS,
        base_rec_end_s: re,
        rec_start_s: ws,
        rec_end_s: we,
        cut_rec_start_s: baseS,
        cut_rec_end_s: cutE,
        start_s: startS,
        end_s: endS,
        dropped,
        split_from: isRoot ? null : (e?.split_from ?? null),
        protect_start: cid === first && n === 0,
        protect_end: cid === last && n === sibs.length - 1,
        limit_lo_rec_s: 0,
        limit_hi_rec_s: null,
        video_start_s: isRoot ? c.video_start_s : null,
        video_end_s: isRoot ? (c.video_end_s ?? null) : null,
        rendered_rec_start_s: rs,
        rendered_rec_end_s: re,
        rendered_video_start_s: c.video_start_s,
        events: events.filter((ev) => ws - EPS <= ev.rec_s && ev.rec_s <= we + EPS),
        pending: !isRoot || dropped || !!startS || !!endS,
        in_hook: false,
        gained,
      });
    });
  }
  out.sort((a, b) => a.rec_start_s - b.rec_start_s || a.cut_rec_start_s - b.cut_rec_start_s);
  const hooks = hooksOf(out, picks);
  out.forEach((p, i) => {
    const [lo, hi] = limitsAt(g, out, i);
    p.limit_lo_rec_s = r3(lo);
    p.limit_hi_rec_s = Number.isFinite(hi) ? r3(hi) : null;
    p.in_hook = hooks.get(p.id)!.length > 0;
  });
  return out;
}

function chaptersOf(jm: ChapterMap, edits: ChapterEditsFile | null): Chapters {
  if (!edits || !editable(jm)) return {};
  return Object.fromEntries(
    Object.entries(edits.chapters ?? {}).map(([r, lst]) => [r, lst.map(full)]),
  );
}

function allPieces(jm: ChapterMap, chapters: Chapters, picks: Pick[]) {
  const out: Record<string, ChapterPiece[]> = {};
  jm.games.forEach((g, gi) => {
    out[g.round] = gamePieces(jm, gi, chapters[g.round] ?? [], picks);
  });
  return out;
}

/** Every game's pieces (round → chronological by `rec_start_s`) with the edits applied. */
export function pieces(jm: ChapterMap, edits: ChapterEditsFile | null = null) {
  return allPieces(jm, chaptersOf(jm, edits), picksOf(jm, edits));
}

function gameOf(jm: ChapterMap, round: string): [number, ChapterMapGame] {
  const gi = jm.games.findIndex((g) => g.round === round);
  if (gi < 0) throw new Error(`unknown round: ${round}`);
  return [gi, jm.games[gi]!];
}

function find(ps: ChapterPiece[], pieceId: string): number {
  const i = ps.findIndex((p) => p.id === pieceId);
  if (i < 0) throw new Error(`unknown chapter id: ${pieceId}`);
  return i;
}

/** One game of the edits being worked on (Python's `_Ctx`). */
class Ctx {
  gi: number;
  g: ChapterMapGame;
  entries: EditChapter[];
  ps: ChapterPiece[] = [];
  hooks = new Map<string, Win[]>();

  constructor(
    readonly jm: ChapterMap,
    chapters: Chapters,
    readonly picks: Pick[],
    readonly round: string,
  ) {
    requireEditable(jm);
    [this.gi, this.g] = gameOf(jm, round);
    this.entries = (chapters[round] ?? []).map((e) => full(e));
    this.refresh();
  }

  refresh() {
    this.ps = gamePieces(this.jm, this.gi, this.entries, this.picks);
    this.hooks = hooksOf(this.ps, this.picks);
  }

  entry(pieceId: string): EditChapter {
    let e = this.entries.find((x) => x.id === pieceId);
    if (!e) {
      e = full({ id: pieceId });
      this.entries.push(e);
    }
    return e;
  }

  clamp(i: number, startS: number, endS: number, keep: Keep): [number, number, string[]] {
    const p = this.ps[i]!;
    const notes: string[] = [];
    const note = (n: string) => {
      if (!notes.includes(n)) notes.push(n);
    };
    const bs = p.base_rec_start_s;
    const be = p.base_rec_end_s;
    if (p.protect_start && startS < 0) {
      startS = 0;
      note(NOTE_OPENING);
    }
    if (p.protect_end && endS < 0) {
      endS = 0;
      note(NOTE_ENDING);
    }
    const [lo, hi, loFoot, hiFoot] = limitsAt(this.g, this.ps, i);
    if (bs - startS < lo - EPS) {
      startS = bs - lo;
      if (loFoot) note(NOTE_NO_FOOTAGE);
    }
    if (be + endS > hi + EPS) {
      endS = hi - be;
      if (hiFoot) note(NOTE_NO_FOOTAGE);
    }
    for (const [a, b] of this.hooks.get(p.id)!) {
      const ts = Math.max(a, p.cut_rec_start_s, lo);
      const te = Math.min(b, p.cut_rec_end_s, hi);
      if (ts >= te) continue;
      if (bs - startS > ts + EPS) {
        startS = bs - ts;
        note(NOTE_HOOK_USES);
      }
      if (be + endS < te - EPS) {
        endS = te - be;
        note(NOTE_HOOK_USES);
      }
    }
    if (be + endS - (bs - startS) < CHAPTER_MIN_S - EPS) {
      if (keep === "start") endS = bs - startS + CHAPTER_MIN_S - be;
      else startS = bs - (be + endS - CHAPTER_MIN_S);
    }
    return [r3(startS), r3(endS), notes];
  }

  result<E extends ChapterEditsFile>(edits: E): E & { schema_version: 2; chapters: Chapters } {
    const chapters: Chapters = { ...chaptersOf(this.jm, edits), [this.round]: this.entries };
    return { ...edits, schema_version: 2, chapters: normalised(this.jm, chapters, this.picks) };
  }
}

/** Entries chronological; no-op entries of map chapters and empty rounds left out. */
function normalised(jm: ChapterMap, chapters: Chapters, picks: Pick[]): Chapters {
  const out: Chapters = {};
  jm.games.forEach((g, gi) => {
    const entries = (chapters[g.round] ?? []).map((e) => full(e));
    if (!entries.length) return;
    const roots = new Set(g.chapters.map((c) => cidOf(g, c)));
    const order = new Map(gamePieces(jm, gi, entries, picks).map((p, n) => [p.id, n]));
    const kept = entries.filter((e) => !(roots.has(e.id) && !e.dropped && !e.start_s && !e.end_s));
    const rank = (e: EditChapter) => order.get(e.id) ?? Infinity;
    if (kept.length) out[g.round] = kept.sort((a, b) => rank(a) - rank(b));
  });
  return out;
}

/** [lo, hi] recording seconds the piece's edges may reach (hi = Infinity when unknown). */
export function limits(
  jm: ChapterMap,
  edits: ChapterEditsFile | null,
  round: string,
  pieceId: string,
): [number, number] {
  const ctx = new Ctx(jm, chaptersOf(jm, edits), picksOf(jm, edits), round);
  const [lo, hi] = limitsAt(ctx.g, ctx.ps, find(ctx.ps, pieceId));
  return [r3(lo), Number.isFinite(hi) ? r3(hi) : hi];
}

/**
 * The offsets the piece may have (protected edges, neighbours, footage, hook
 * picks, minimum length; `keep` stays put when too short) and the notes that
 * say why they changed.
 */
export function clampChapter(
  jm: ChapterMap,
  edits: ChapterEditsFile | null,
  round: string,
  pieceId: string,
  startS: number,
  endS: number,
  keep: Keep = "start",
): [number, number, string[]] {
  const ctx = new Ctx(jm, chaptersOf(jm, edits), picksOf(jm, edits), round);
  return ctx.clamp(find(ctx.ps, pieceId), startS, endS, keep);
}

/**
 * Cut the piece at recording second `recT` (snapped to 0.1): it keeps its id
 * and ends there; the right piece gets `newId` (default a fresh 8-hex id) and
 * the old end (and with it any end protection).
 */
export function splitChapter<E extends ChapterEditsFile>(
  jm: ChapterMap,
  edits: E,
  round: string,
  pieceId: string,
  recT: number,
  newId?: string,
) {
  const ctx = new Ctx(jm, chaptersOf(jm, edits), picksOf(jm, edits), round);
  const p = ctx.ps[find(ctx.ps, pieceId)]!;
  if (p.dropped) throw new Error("this chapter is dropped: restore it first");
  const t = r1(recT);
  if (!(p.rec_start_s < t && t < p.rec_end_s)) throw new Error(ERR_OUTSIDE);
  if (t - p.rec_start_s < CHAPTER_MIN_S - EPS || p.rec_end_s - t < CHAPTER_MIN_S - EPS) {
    throw new Error(ERR_TOO_CLOSE);
  }
  if (ctx.hooks.get(p.id)!.some(([a, b]) => a + EPS < t && t < b - EPS)) {
    throw new Error(NOTE_HOOK_SPANS);
  }
  const id = newId || newPickId();
  const taken = new Set(
    Object.values(pieces(jm, edits))
      .flat()
      .map((q) => q.id),
  );
  if (taken.has(id)) throw new Error(`chapter id already used: ${id}`);
  const left = ctx.entry(pieceId);
  const oldEnd = left.end_s;
  left.end_s = r3(t - p.base_rec_end_s);
  ctx.entries.push(full({ id, split_from: pieceId, rec_split_s: t, end_s: oldEnd }));
  return ctx.result(edits);
}

function checkDroppable(p: ChapterPiece, hooks: Map<string, Win[]>) {
  if (p.protect_start) throw new Error(NOTE_OPENING);
  if (p.protect_end) throw new Error(NOTE_ENDING);
  if (hooks.get(p.id)!.length) throw new Error(NOTE_REMOVE_FROM_HOOK);
}

/** Remove the piece from the story (refused for a protected piece and one the hook uses). */
export function dropChapter<E extends ChapterEditsFile>(
  jm: ChapterMap,
  edits: E,
  round: string,
  pieceId: string,
) {
  const ctx = new Ctx(jm, chaptersOf(jm, edits), picksOf(jm, edits), round);
  checkDroppable(ctx.ps[find(ctx.ps, pieceId)]!, ctx.hooks);
  const e = ctx.entry(pieceId);
  e.dropped = true;
  e.start_s = 0;
  e.end_s = 0;
  return ctx.result(edits);
}

/** Bring a dropped piece back at its cut window, clamped to the kept neighbours. */
export function restoreChapter<E extends ChapterEditsFile>(
  jm: ChapterMap,
  edits: E,
  round: string,
  pieceId: string,
) {
  const ctx = new Ctx(jm, chaptersOf(jm, edits), picksOf(jm, edits), round);
  const i = find(ctx.ps, pieceId);
  const p = ctx.ps[i]!;
  if (!p.dropped) throw new Error("this chapter is not dropped");
  const [lo, hi] = limitsAt(ctx.g, ctx.ps, i);
  if (Math.min(hi, p.cut_rec_end_s) - Math.max(lo, p.cut_rec_start_s) < CHAPTER_MIN_S - EPS) {
    throw new Error("no room to restore this chapter: shorten a neighbour first");
  }
  const e = ctx.entry(pieceId);
  e.dropped = false;
  ctx.refresh();
  const [s, en] = ctx.clamp(
    find(ctx.ps, pieceId),
    p.base_rec_start_s - p.cut_rec_start_s,
    p.cut_rec_end_s - p.base_rec_end_s,
    "start",
  );
  e.start_s = s;
  e.end_s = en;
  return ctx.result(edits);
}

/**
 * Check a whole `chapters` part (rounds, ids, splits, drops) and clamp every
 * piece; the hook picks are the edits file's. Throws naming what is wrong.
 */
export function validateChapters(
  jm: ChapterMap,
  chapters: Chapters,
  edits: ChapterEditsFile | null = null,
): Chapters {
  requireEditable(jm);
  const picks = picksOf(jm, edits);
  const rounds = new Map(jm.games.map((g) => [g.round, g]));
  const input: Chapters = Object.fromEntries(
    Object.entries(chapters).map(([r, lst]) => [r, lst.map((e) => full(e))]),
  );
  for (const [rnd, entries] of Object.entries(input)) {
    const g = rounds.get(rnd);
    if (!g) throw new Error(`unknown round: ${rnd}`);
    const roots = new Map(g.chapters.map((c) => [cidOf(g, c), windowOf(g, c)]));
    const seen = new Set<string>();
    const byId = new Map(entries.map((e) => [e.id, e]));
    for (const e of entries) {
      if (seen.has(e.id)) throw new Error(`duplicate chapter id: ${e.id}`);
      seen.add(e.id);
      if (roots.has(e.id)) {
        if (e.split_from !== null) {
          throw new Error(`chapter ${e.id} is in the map: it has no split_from`);
        }
        continue;
      }
      if (e.split_from === null) throw new Error(`unknown chapter id: ${e.id}`);
      if (e.rec_split_s === null) throw new Error(`split piece ${e.id} needs rec_split_s`);
      const root = rootOf(e, byId, new Set(roots.keys()));
      const [rs, re] = roots.get(root)!;
      if (!(rs < e.rec_split_s && e.rec_split_s < re)) {
        throw new Error(`split point of ${e.id} is outside ${root}`);
      }
    }
  }
  const out: Chapters = { ...input };
  for (const rnd of Object.keys(input)) {
    const ctx = new Ctx(jm, out, picks, rnd);
    for (const p of ctx.ps) {
      if (p.cut_rec_end_s - p.cut_rec_start_s < CHAPTER_MIN_S - EPS) throw new Error(ERR_TOO_CLOSE);
      if (p.dropped) checkDroppable(p, ctx.hooks);
    }
    for (const e of ctx.entries) {
      if (e.split_from === null || e.rec_split_s === null) continue;
      const root = rootOf(
        e,
        new Map(ctx.entries.map((x) => [x.id, x])),
        new Set(ctx.ps.map((q) => q.parent_id)),
      );
      for (const [, cid, a, b] of picks) {
        if (cid === root && a + EPS < e.rec_split_s && e.rec_split_s < b - EPS) {
          throw new Error(NOTE_HOOK_SPANS);
        }
      }
    }
    // the pieces the edits moved yield first, so an extend never trims an
    // untouched neighbour (sort is stable: chronological within each group)
    const moved = (q: ChapterPiece) => (q.start_s || q.end_s ? 0 : 1);
    const movedFirst = [...ctx.ps].sort((a, b) => moved(a) - moved(b));
    for (const pid of movedFirst.map((p) => p.id)) {
      const i = find(ctx.ps, pid);
      const p = ctx.ps[i]!;
      if (p.dropped) continue;
      const [s, en] = ctx.clamp(i, p.start_s, p.end_s, "start");
      if (s !== p.start_s || en !== p.end_s) {
        const e = ctx.entry(pid);
        e.start_s = s;
        e.end_s = en;
        ctx.refresh();
      }
    }
    out[rnd] = ctx.entries;
  }
  return normalised(jm, out, picks);
}

/**
 * What the page shows: every game's pieces with the edits applied. The web
 * cannot hash synchronously, so the map's digest is given (`baseDigest`,
 * the server view's `base_digest`); `stale_edits` compares the file's with it.
 */
export function chaptersView(
  jm: ChapterMap,
  edits: ChapterEditsFile | null,
  baseDigest = "",
): ChaptersView {
  const byRound = pieces(jm, edits);
  const games: ChaptersGame[] = jm.games.map((g) => {
    const ps = byRound[g.round]!;
    return {
      round: g.round,
      label: g.label,
      offset_s: offsetOf(g),
      rec_duration_s: g.rec_duration_s ?? null,
      pieces: ps,
      length_s: r3(
        ps.filter((p) => !p.dropped).reduce((s, p) => s + p.rec_end_s - p.rec_start_s, 0),
      ),
    };
  });
  const changes = new Set(
    games.flatMap((gm) =>
      gm.pieces.filter((p) => p.pending).map((p) => `${gm.round}\n${p.parent_id}`),
    ),
  ).size;
  return {
    games,
    editable: editable(jm),
    note: editable(jm) ? null : NOTE_READ_ONLY,
    dirty: changes > 0,
    stale_edits: !!edits && edits.base_digest !== baseDigest,
    base_digest: baseDigest,
    edits_digest: edits ? edits.base_digest : null,
    change_count: changes,
  };
}

// --- rebuilding the rules from what the page has ------------------------------

/**
 * The join map the view was made from (enough for these rules): each map
 * chapter from its pieces' rendered fields, its kills and deaths from the
 * pieces' events (an event trimmed away everywhere is not known until the
 * server answers), hook windows from the hook view's picks.
 */
export function mapFromViews(
  view: ChaptersView,
  hook?: Pick_<HookView, "picks"> | null,
): ChapterMap {
  const hookBase = new Map<string, Win>();
  for (const p of hook?.picks ?? []) {
    if (!hookBase.has(p.chapter_id))
      hookBase.set(p.chapter_id, [p.base_rec_start_s, p.base_rec_end_s]);
  }
  return {
    schema_version: view.editable ? 3 : 2,
    games: view.games.map((g) => {
      const byParent = new Map<string, ChapterPiece[]>();
      for (const p of g.pieces)
        byParent.set(p.parent_id, [...(byParent.get(p.parent_id) ?? []), p]);
      const chapters: ChapterMapChapter[] = [...byParent.entries()]
        .map(([cid, ps]) => {
          const root = ps.find((p) => p.id === cid) ?? ps[0]!;
          const evs = new Map<string, HookEvent>();
          for (const p of ps) for (const ev of p.events) evs.set(`${ev.kind}@${ev.rec_s}`, ev);
          const times = (kind: string) =>
            [...evs.values()].filter((ev) => ev.kind === kind).map((ev) => ev.rec_s - g.offset_s);
          const hb = hookBase.get(cid);
          return {
            id: cid,
            title: root.title,
            kind: root.kind,
            video_start_s: root.rendered_video_start_s,
            video_end_s: root.video_end_s,
            game_start_s: root.rendered_rec_start_s - g.offset_s,
            game_end_s: root.rendered_rec_end_s - g.offset_s,
            rec_start_s: root.rendered_rec_start_s,
            rec_end_s: root.rendered_rec_end_s,
            kill_times_s: times("kill"),
            death_times_s: times("death"),
            hook_rec_start_s: hb?.[0] ?? null,
            hook_rec_end_s: hb?.[1] ?? null,
          };
        })
        .sort((a, b) => a.rec_start_s - b.rec_start_s);
      return {
        round: g.round,
        label: g.label,
        offset_s: g.offset_s,
        rec_duration_s: g.rec_duration_s,
        chapters,
      };
    }),
  };
}

type Pick_<T, K extends keyof T> = { [P in K]: T[P] };

/** The edits file's `chapters` the view shows (its pending pieces, chronological). */
export function editsOfView(view: ChaptersView): Chapters {
  const out: Chapters = {};
  for (const g of view.games) {
    const entries = g.pieces
      .filter((p) => p.pending)
      .map((p) => {
        const isRoot = p.id === p.parent_id;
        return full({
          id: p.id,
          start_s: p.dropped ? 0 : p.start_s,
          end_s: p.dropped ? 0 : p.end_s,
          dropped: p.dropped,
          split_from: isRoot ? null : p.split_from,
          rec_split_s: isRoot ? null : p.base_rec_start_s,
        });
      });
    if (entries.length) out[g.round] = entries;
  }
  return out;
}

// --- the lane -----------------------------------------------------------------

/** One kept piece on the lane (seconds of the video as it will render). */
export interface BodySpan {
  piece: ChapterPiece;
  vs: number;
  ve: number;
  /** Footage not in the mp4 ("renders on apply"). */
  hatched: { vs: number; ve: number }[];
}

export interface BodyGame {
  round: string;
  vs: number;
  ve: number;
  /** How far everything after this game slides (net change of it and the games before). */
  shift: number;
  pieces: BodySpan[];
}

export interface BodyLayout {
  games: BodyGame[];
  totalS: number;
}

/** Where the parent chapter's footage ends in the mp4. */
function renderedEnd(p: ChapterPiece, siblings: ChapterPiece[]): number {
  const root = siblings.find((q) => q.id === q.parent_id) ?? p;
  return (
    root.video_end_s ??
    root.rendered_video_start_s + (root.rendered_rec_end_s - root.rendered_rec_start_s)
  );
}

/**
 * The ripple (D20): each game's map chapters in rendered order, the cards
 * between them as rendered, each chapter's kept pieces back to back with
 * their lengths as they will render; every game after an edited one slides
 * by the net change. `durationS` = the rendered mp4's length (else the last
 * game's end is the total).
 */
export function bodyLayout(view: ChaptersView, durationS?: number): BodyLayout {
  let shift = 0;
  const games: BodyGame[] = [];
  for (const g of view.games) {
    const byParent = new Map<string, ChapterPiece[]>();
    for (const p of g.pieces) byParent.set(p.parent_id, [...(byParent.get(p.parent_id) ?? []), p]);
    const parents = [...byParent.values()].sort(
      (a, b) => a[0]!.rendered_video_start_s - b[0]!.rendered_video_start_s,
    );
    if (!parents.length) continue;
    const renderedVs = parents[0]![0]!.rendered_video_start_s;
    const vs = renderedVs + shift;
    let t = vs;
    let prevEnd: number | null = null;
    const spans: BodySpan[] = [];
    for (const ps of parents) {
      const start = ps[0]!.rendered_video_start_s;
      if (prevEnd !== null) t += start - prevEnd; // the card before this chapter
      prevEnd = renderedEnd(ps[0]!, ps);
      for (const p of ps) {
        if (p.dropped) continue;
        const pvs = t;
        const ve = pvs + (p.rec_end_s - p.rec_start_s);
        spans.push({
          piece: p,
          vs: pvs,
          ve,
          hatched: p.gained.map(([a, b]) => ({
            vs: pvs + (a - p.rec_start_s),
            ve: pvs + (b - p.rec_start_s),
          })),
        });
        t = ve;
      }
    }
    shift = r3(t - prevEnd!);
    games.push({ round: g.round, vs, ve: t, shift, pieces: spans });
  }
  const lastVe = games.length ? games[games.length - 1]!.ve : 0;
  return { games, totalS: durationS !== undefined ? durationS + shift : lastVe };
}

/**
 * The mp4 second to show at lane second `t`: inside a piece → its footage
 * (trimmed-away footage is never on the lane); inside a hatched range →
 * `hold` the piece's nearest rendered frame (the first one before it, the
 * last one after it); outside the games → the mp4 slid by the shift there.
 */
export function seekBody(t: number, lay: BodyLayout): { videoS: number | null; hold: boolean } {
  if (t < 0 || t > lay.totalS + EPS) return { videoS: null, hold: false };
  let shift = 0;
  for (const g of lay.games) {
    if (t < g.vs) break;
    if (t < g.ve) {
      const span = g.pieces.find((s) => t >= s.vs && t < s.ve);
      if (!span) {
        // a card: it sits right before the next piece's chapter in the mp4
        const next = g.pieces.find((s) => s.vs >= t);
        if (next) return { videoS: next.piece.rendered_video_start_s - (next.vs - t), hold: false };
        return { videoS: t - shift, hold: false };
      }
      const p = span.piece;
      const rec = p.rec_start_s + (t - span.vs);
      const gained = p.gained.some(([a, b]) => rec >= a - EPS && rec < b - EPS);
      const lo = p.rendered_rec_start_s;
      const hi = p.rendered_rec_end_s - (gained ? FRAME_S : 0);
      const at = Math.min(Math.max(rec, lo), hi);
      return { videoS: p.rendered_video_start_s + (at - lo), hold: gained };
    }
    shift = g.shift;
  }
  return { videoS: t - shift, hold: false };
}

/** One line of the chapter changes list. */
export interface ChapterChange {
  round: string;
  id: string;
  title: string;
  text: string;
}

/** "2 s", "3.5 s", "1.25 s". */
const secs = (x: number) => `${+Math.abs(x).toFixed(3)} s`;

/**
 * What differs from the rendered map, one line per piece, in the owner's
 * words: "starts 2 s earlier · ends 3.5 s sooner", "dropped", "split at 4:12"
 * (game clock). A piece is compared with its cut window, so the left piece of
 * a split does not read as trimmed.
 */
export function chapterChanges(view: ChaptersView): ChapterChange[] {
  const out: ChapterChange[] = [];
  for (const g of view.games) {
    for (const p of g.pieces) {
      if (!p.pending) continue;
      const parts: string[] = [];
      if (p.dropped) parts.push("dropped");
      else {
        if (p.id !== p.parent_id) parts.push(`split at ${mmss(p.cut_rec_start_s - g.offset_s)}`);
        const earlier = r3(p.cut_rec_start_s - p.rec_start_s);
        const later = r3(p.rec_end_s - p.cut_rec_end_s);
        if (earlier) parts.push(`starts ${secs(earlier)} ${earlier > 0 ? "earlier" : "later"}`);
        if (later) parts.push(`ends ${secs(later)} ${later > 0 ? "later" : "sooner"}`);
      }
      if (parts.length)
        out.push({ round: g.round, id: p.id, title: p.title, text: parts.join(" · ") });
    }
  }
  return out;
}
