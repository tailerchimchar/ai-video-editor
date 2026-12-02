/*
 * One undo history for every edit of a video (D32): the hook picks, the
 * body chapters, the game-audio regions and the sfx cues — pure, no React. Each state
 * holds every part; a step changes one part (a discard may change two),
 * and `undo` / `redo` say which parts differ from where the history was,
 * so the page saves only those.
 *
 * The parts load at different times (separate queries): `seed` fills a
 * part into every state recorded before it was known (it did not change
 * in them), so a hook move made before the chapters loaded still undoes
 * exactly.
 */

import { createHistory } from "./history";

export type EditPart = "picks" | "chapters" | "regions" | "sfx";

const PARTS: readonly EditPart[] = ["picks", "chapters", "regions", "sfx"];

/** Every part; a part not loaded yet is undefined. */
export type EditState<P, C, R = unknown, S = unknown> = {
  picks?: P;
  chapters?: C;
  regions?: R;
  sfx?: S;
};

export interface EditStep<P, C, R = unknown, S = unknown> {
  state: EditState<P, C, R, S>;
  /** Only the parts that differ from the state the history left. */
  changed: EditState<P, C, R, S>;
}

export interface EditHistory<P, C, R = unknown, S = unknown> {
  /** The state the page shows now (empty before anything loaded). */
  readonly current: EditState<P, C, R, S>;
  /** A part as first loaded: no step. */
  seed<K extends EditPart>(part: K, value: EditState<P, C, R, S>[K]): void;
  /** A saved change of one part: one step (clears the redo). */
  record<K extends EditPart>(part: K, value: EditState<P, C, R, S>[K]): void;
  /** A saved change of several parts at once (discard all): one step; parts left out keep their value. */
  recordBoth(state: EditState<P, C, R, S>): void;
  undo(): EditStep<P, C, R, S> | null;
  redo(): EditStep<P, C, R, S> | null;
  readonly canUndo: boolean;
  readonly canRedo: boolean;
}

/** Structural equality of plain JSON data (key order ignored). */
export function sameData(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) {
    const bb = b as unknown[];
    return a.length === bb.length && a.every((x, i) => sameData(x, bb[i]));
  }
  const ka = Object.keys(a as object).filter(
    (k) => (a as Record<string, unknown>)[k] !== undefined,
  );
  const kb = Object.keys(b as object).filter(
    (k) => (b as Record<string, unknown>)[k] !== undefined,
  );
  if (ka.length !== kb.length) return false;
  return ka.every((k) =>
    sameData((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]),
  );
}

/** The parts of `to` that differ from `from` (a part unknown in either is never changed). */
export function changedParts<P, C, R, S>(
  from: EditState<P, C, R, S>,
  to: EditState<P, C, R, S>,
): EditState<P, C, R, S> {
  const out: EditState<P, C, R, S> = {};
  for (const part of PARTS) {
    if (to[part] !== undefined && from[part] !== undefined && !sameData(from[part], to[part])) {
      (out as Record<EditPart, unknown>)[part] = to[part];
    }
  }
  return out;
}

export function createEditHistory<P, C, R = unknown, S = unknown>(
  limit = 100,
): EditHistory<P, C, R, S> {
  // The states live here so `seed` can fill a part into the old ones; the
  // plain history only walks indices.
  const states: EditState<P, C, R, S>[] = [];
  const walk = createHistory<number>(limit);
  let index = -1;
  let next = 0;

  const push = (s: EditState<P, C, R, S>) => {
    states[next] = s;
    walk.push(next);
    index = next;
    next += 1;
  };
  const move = (to: number | null): EditStep<P, C, R, S> | null => {
    if (to === null) return null;
    const from = states[index] ?? {};
    index = to;
    const state = states[to] ?? {};
    return { state, changed: changedParts(from, state) };
  };

  return {
    get current() {
      return states[index] ?? {};
    },
    seed(part, value) {
      if (index < 0) {
        push({ [part]: value });
        return;
      }
      for (let i = 0; i < next; i++) {
        const s = states[i];
        if (s && s[part] === undefined) states[i] = { ...s, [part]: value };
      }
    },
    record(part, value) {
      const cur = states[index] ?? {};
      if (index >= 0 && sameData(cur[part], value)) return; // nothing changed: no step
      push({ ...cur, [part]: value });
    },
    recordBoth(state) {
      const cur = states[index] ?? {};
      const merged = { ...cur, ...state };
      if (index >= 0 && sameData(cur, merged)) return;
      push(merged);
    },
    undo: () => move(walk.undo()),
    redo: () => move(walk.redo()),
    get canUndo() {
      return walk.canUndo;
    },
    get canRedo() {
      return walk.canRedo;
    },
  };
}

/** Saves one part; calls `onError` when the server refuses it. */
export type PartSaver<T> = (value: T, onError: () => void) => void;

/**
 * Undo or redo one step and save the parts it changed. When any save is
 * refused the history moves back (once), so it never shows a state the
 * server does not have. Returns false when there was nothing to do.
 */
export function travel<P, C, R, S>(
  history: EditHistory<P, C, R, S>,
  dir: "undo" | "redo",
  save: {
    picks?: PartSaver<P>;
    chapters?: PartSaver<C>;
    regions?: PartSaver<R>;
    sfx?: PartSaver<S>;
  },
): boolean {
  const step = dir === "undo" ? history.undo() : history.redo();
  if (!step) return false;
  let failed = false;
  const back = () => {
    if (failed) return;
    failed = true;
    if (dir === "undo") history.redo();
    else history.undo();
  };
  if (step.changed.picks !== undefined) save.picks?.(step.changed.picks, back);
  if (step.changed.chapters !== undefined) save.chapters?.(step.changed.chapters, back);
  if (step.changed.regions !== undefined) save.regions?.(step.changed.regions, back);
  if (step.changed.sfx !== undefined) save.sfx?.(step.changed.sfx, back);
  return true;
}
