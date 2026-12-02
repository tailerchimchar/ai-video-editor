/*
 * The timeline's editing keys — pure, no React. One table for the hook and
 * CHAPTERS lanes so both read a key the same way: Ctrl+Z undo, Ctrl+Shift+Z
 * / Ctrl+Y redo, S (or Ctrl+S) split at the playhead, Delete / Backspace delete,
 * Escape deselect, Ctrl+C / Ctrl+V copy and paste (the SFX lane). Never
 * while typing in a field or recording a take.
 */

export type EditKey = "undo" | "redo" | "split" | "delete" | "escape" | "copy" | "paste";

/** The bits of a `KeyboardEvent` the table reads. */
export interface KeyLike {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  target: EventTarget | null;
}

/** The event comes from a text field (or anything editable). */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as { tagName?: string; isContentEditable?: boolean } | null;
  return !!el && (!!el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName ?? ""));
}

/** Ctrl+S never reaches the browser's save dialog, whatever else happens. */
export function blocksBrowser(e: KeyLike): boolean {
  return (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s";
}

/** What the key asks for, or null (typing, recording, or not an editing key). */
export function editKeyOf(e: KeyLike, recording: boolean): EditKey | null {
  if (recording || isTyping(e.target)) return null;
  const ctrl = e.ctrlKey || e.metaKey;
  const key = e.key.toLowerCase();
  if (ctrl && key === "z") return e.shiftKey ? "redo" : "undo";
  if (ctrl && key === "y") return "redo";
  if (ctrl && key === "s") return "split";
  if (ctrl && key === "c") return "copy";
  if (ctrl && key === "v") return "paste";
  if (ctrl) return null;
  if (e.key === "Delete" || e.key === "Backspace") return "delete";
  if (e.key === "Escape") return "escape";
  if (key === "s" && !e.shiftKey) return "split";
  return null;
}
